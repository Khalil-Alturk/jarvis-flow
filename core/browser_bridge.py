"""
Smart Jarvis - Browser Bridge
-----------------------------
WebSocket server that talks to the Jarvis Connector browser extension.

The desktop side sends request/response messages (``request(op, params)``) and
blocks until the extension answers, so callers learn whether an action worked.

Wire protocol (JSON text frames):
    server -> ext : {"type": "request", "id": "<uuid>", "op": "<op>", "params": {...}}
    ext -> server : {"type": "response", "id": "<uuid>", "ok": true,  "result": ...}
                    {"type": "response", "id": "<uuid>", "ok": false, "error": "..."}
    ext -> server : {"type": "hello", "version": "2.0", "browser": "..."}   (on connect)
    ext -> server : {"type": "ping"}  ->  server answers {"type": "pong"}

Security: binds to 127.0.0.1 only and rejects any handshake whose Origin is not
a browser-extension origin, so web pages cannot connect.
"""

import asyncio
import json
import logging
import threading
import time
import uuid
from typing import Any, Optional

from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.http11 import Response

logger = logging.getLogger(__name__)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 5050
ALLOWED_ORIGIN_PREFIXES = ("chrome-extension://", "moz-extension://")
NOT_CONNECTED_ERROR = (
    "Browser extension is not connected. Install/enable the Jarvis extension in Chrome."
)


class BrowserBridge:
    """Thread-safe request/response bridge to the browser extension."""

    def __init__(self, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT):
        self.host = host
        self.port = port
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._stop_event: Optional[asyncio.Event] = None
        self._ready = threading.Event()
        self._lock = threading.Lock()  # guards start/stop
        # Mutated only on the loop thread; other threads only read them.
        self._clients: dict[Any, float] = {}  # connection -> last activity timestamp
        self._pending: dict[str, tuple[asyncio.Future, Any]] = {}  # id -> (future, conn)
        self._hello: dict[Any, dict] = {}

    # ------------------------------------------------------------------ public API

    def start(self) -> None:
        """Start the server thread. Idempotent; logs a warning if the port is busy."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._ready.clear()
            self._thread = threading.Thread(
                target=self._thread_main, name="BrowserBridge", daemon=True
            )
            self._thread.start()
        self._ready.wait(timeout=5.0)

    def stop(self) -> None:
        """Stop the server and close all connections."""
        with self._lock:
            thread, loop, stop_event = self._thread, self._loop, self._stop_event
            if thread is None:
                return
            if loop is not None and stop_event is not None and loop.is_running():
                loop.call_soon_threadsafe(stop_event.set)
            thread.join(timeout=5.0)
            self._thread = None

    def is_connected(self) -> bool:
        """True if at least one extension connection is open."""
        return bool(self._clients)

    def request(self, op: str, params: Optional[dict] = None, timeout: float = 8.0) -> dict:
        """
        Send ``op`` to the extension and wait for its reply.

        Returns ``{"ok": bool, "result": any, "error": str | None}``.
        """
        loop = self._loop
        if loop is None or not loop.is_running() or not self._clients:
            return {"ok": False, "result": None, "error": NOT_CONNECTED_ERROR}
        future = asyncio.run_coroutine_threadsafe(
            self._request(op, params or {}, timeout), loop
        )
        try:
            return future.result(timeout=timeout + 2.0)
        except Exception as exc:  # loop shut down, cancelled, etc.
            future.cancel()
            logger.warning("Browser request %r failed: %s", op, exc)
            return {"ok": False, "result": None, "error": f"Browser request failed: {exc}"}

    # --------------------------------------------------------------- server thread

    def _thread_main(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._serve())
        except OSError as exc:
            logger.warning(
                "Browser bridge could not listen on %s:%s (%s). Browser control disabled.",
                self.host, self.port, exc,
            )
        except Exception:
            logger.exception("Browser bridge crashed")
        finally:
            self._ready.set()
            try:
                loop.run_until_complete(loop.shutdown_asyncgens())
            finally:
                loop.close()
                self._loop = None
                self._clients.clear()

    async def _serve(self) -> None:
        self._stop_event = asyncio.Event()
        async with serve(
            self._handler,
            self.host,
            self.port,
            process_request=self._process_request,
            max_size=8 * 1024 * 1024,
        ):
            logger.info("Browser bridge listening on ws://%s:%s", self.host, self.port)
            self._ready.set()
            await self._stop_event.wait()
        logger.info("Browser bridge stopped")

    _warned_legacy = False

    @classmethod
    def _process_request(cls, connection, request):
        """Reject handshakes that do not come from a browser extension."""
        headers = request.headers
        if headers.get("Upgrade", "").lower() != "websocket":
            # Plain HTTP: almost certainly the v1 extension polling /get_action.
            if not cls._warned_legacy:
                cls._warned_legacy = True
                logger.warning("An outdated Jarvis browser extension is polling %s. Reload the new "
                               "'extension' folder in chrome://extensions.", request.path)
            return Response(410, "Gone", Headers([("Content-Type", "text/plain")]),
                            b"This Jarvis extension is outdated. Reload the extension folder.\n")
        origin = headers.get("Origin", "")
        if origin.startswith(ALLOWED_ORIGIN_PREFIXES):
            return None
        logger.warning("Rejected browser bridge connection from origin %r", origin)
        return Response(403, "Forbidden", Headers([("Content-Type", "text/plain")]),
                        b"Forbidden\n")

    async def _handler(self, conn) -> None:
        self._clients[conn] = time.monotonic()
        logger.info("Browser extension connected (%d active)", len(self._clients))
        try:
            async for raw in conn:
                self._clients[conn] = time.monotonic()
                try:
                    msg = json.loads(raw)
                except (TypeError, ValueError):
                    logger.debug("Ignoring non-JSON frame from extension")
                    continue
                if isinstance(msg, dict):
                    await self._on_message(conn, msg)
        except Exception as exc:
            logger.debug("Extension connection ended: %s", exc)
        finally:
            self._clients.pop(conn, None)
            self._hello.pop(conn, None)
            self._fail_pending(conn, "Browser extension disconnected.")
            logger.info("Browser extension disconnected (%d active)", len(self._clients))

    async def _on_message(self, conn, msg: dict) -> None:
        mtype = msg.get("type")
        if mtype == "ping":
            await conn.send(json.dumps({"type": "pong"}))
        elif mtype == "hello":
            self._hello[conn] = msg
            logger.info("Extension hello: version=%s browser=%s",
                        msg.get("version"), msg.get("browser"))
        elif mtype == "response":
            entry = self._pending.pop(msg.get("id"), None)
            if entry is None:
                logger.debug("Response for unknown/expired request %s", msg.get("id"))
                return
            future, _ = entry
            if not future.done():
                if msg.get("ok"):
                    future.set_result({"ok": True, "result": msg.get("result"), "error": None})
                else:
                    future.set_result({"ok": False, "result": msg.get("result"),
                                       "error": msg.get("error") or "Unknown extension error"})

    def _fail_pending(self, conn, error: str) -> None:
        for req_id, (future, owner) in list(self._pending.items()):
            if owner is conn:
                self._pending.pop(req_id, None)
                if not future.done():
                    future.set_result({"ok": False, "result": None, "error": error})

    async def _request(self, op: str, params: dict, timeout: float) -> dict:
        if not self._clients:
            return {"ok": False, "result": None, "error": NOT_CONNECTED_ERROR}
        conn = max(self._clients, key=self._clients.get)  # most recently active
        req_id = uuid.uuid4().hex
        future = asyncio.get_running_loop().create_future()
        self._pending[req_id] = (future, conn)
        try:
            await conn.send(json.dumps(
                {"type": "request", "id": req_id, "op": op, "params": params}
            ))
            return await asyncio.wait_for(future, timeout)
        except asyncio.TimeoutError:
            return {"ok": False, "result": None,
                    "error": f"Browser did not respond to '{op}' within {timeout:g}s."}
        except Exception as exc:
            return {"ok": False, "result": None, "error": f"Failed to send '{op}': {exc}"}
        finally:
            self._pending.pop(req_id, None)
