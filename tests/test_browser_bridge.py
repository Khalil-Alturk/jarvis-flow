"""Tests for core.browser_bridge using a fake extension client."""

import json
import socket
import threading
import time

import pytest
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect

from core.browser_bridge import BrowserBridge, NOT_CONNECTED_ERROR


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FakeExtension:
    """Sync websocket client that answers requests via handler(op, params)."""

    def __init__(self, port, handler):
        self.ws = connect(f"ws://127.0.0.1:{port}", origin="chrome-extension://abc")
        self.handler = handler
        self.seen = []
        self.ws.send(json.dumps({"type": "hello", "version": "2.0", "browser": "test"}))
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        try:
            for raw in self.ws:
                msg = json.loads(raw)
                if msg["type"] != "request":
                    self.seen.append(msg)
                    continue
                reply = self.handler(msg["op"], msg["params"])
                if reply is None:
                    continue  # simulate no answer
                self.ws.send(json.dumps({"type": "response", "id": msg["id"], **reply}))
        except Exception:
            pass

    def close(self):
        self.ws.close()


def _wait_connected(bridge, expected=True, tries=150):
    for _ in range(tries):
        if bridge.is_connected() == expected:
            return
        time.sleep(0.02)
    raise AssertionError(f"is_connected never became {expected}")


@pytest.fixture
def bridge():
    b = BrowserBridge(port=_free_port())
    b.start()
    yield b
    b.stop()


def test_not_connected(bridge):
    assert not bridge.is_connected()
    res = bridge.request("get_page")
    assert res["ok"] is False
    assert res["error"] == NOT_CONNECTED_ERROR


def test_round_trip_ok_and_error(bridge):
    def handler(op, params):
        if op == "click":
            return {"ok": True, "result": {"clicked": params["ref"]}}
        return {"ok": False, "error": "boom"}

    ext = FakeExtension(bridge.port, handler)
    try:
        _wait_connected(bridge)
        res = bridge.request("click", {"ref": 3})
        assert res == {"ok": True, "result": {"clicked": 3}, "error": None}
        res = bridge.request("nope")
        assert res["ok"] is False and res["error"] == "boom"
    finally:
        ext.close()


def test_timeout(bridge):
    ext = FakeExtension(bridge.port, lambda op, params: None)
    try:
        _wait_connected(bridge)
        res = bridge.request("get_page", timeout=0.3)
        assert res["ok"] is False
        assert "did not respond" in res["error"]
    finally:
        ext.close()


def test_ping_pong(bridge):
    ext = FakeExtension(bridge.port, lambda op, params: {"ok": True, "result": None})
    try:
        _wait_connected(bridge)
        ext.ws.send(json.dumps({"type": "ping"}))
        for _ in range(150):
            if any(m.get("type") == "pong" for m in ext.seen):
                break
            time.sleep(0.02)
        assert any(m.get("type") == "pong" for m in ext.seen)
    finally:
        ext.close()


def test_disconnect_and_most_recent_connection(bridge):
    first = FakeExtension(bridge.port, lambda op, p: {"ok": True, "result": "first"})
    _wait_connected(bridge)
    time.sleep(0.1)
    second = FakeExtension(bridge.port, lambda op, p: {"ok": True, "result": "second"})
    time.sleep(0.2)
    second.ws.send(json.dumps({"type": "ping"}))  # make it the most recently active
    time.sleep(0.2)
    try:
        assert bridge.request("x")["result"] == "second"
        second.close()
        time.sleep(0.3)
        assert bridge.request("x")["result"] == "first"
    finally:
        first.close()
    _wait_connected(bridge, expected=False)
    assert bridge.request("x")["error"] == NOT_CONNECTED_ERROR


def test_rejects_foreign_origin(bridge):
    with pytest.raises(InvalidStatus) as exc:
        connect(f"ws://127.0.0.1:{bridge.port}", origin="https://evil.com")
    assert exc.value.response.status_code == 403
    with pytest.raises(InvalidStatus):
        connect(f"ws://127.0.0.1:{bridge.port}")  # no Origin header
    assert not bridge.is_connected()


def test_start_is_idempotent_and_port_in_use():
    port = _free_port()
    b = BrowserBridge(port=port)
    b.start()
    b.start()
    other = BrowserBridge(port=port)
    other.start()  # must not raise
    assert other.request("x")["ok"] is False
    other.stop()
    b.stop()
