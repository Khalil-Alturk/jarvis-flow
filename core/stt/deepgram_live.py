"""
Smart Jarvis - Deepgram streaming transcription
-----------------------------------------------
Streams audio to Deepgram's v1 listen websocket (Nova-3) using the
thread-safe sync client from `websockets`. Keyterm prompting is fed from the custom dictionary.

End of audio is signalled with `{"type": "Finalize"}`, which makes Deepgram
flush its buffer and mark the resulting message with `from_finalize: true`;
that is our "transcript complete" signal (much faster than CloseStream).
"""

import json
import logging
import queue
import threading
import time
import urllib.parse

from core.stt.base import StreamingSession

logger = logging.getLogger(__name__)

DEEPGRAM_WS_URL = "wss://api.deepgram.com/v1/listen"
_END = object()


def deepgram_language(language: str | None) -> str:
    """Nova-3 accepts BCP-47 codes; 'multi' enables code-switching auto-detection."""
    return language or "multi"


def build_query(model: str, language: str | None, sample_rate: int, keyterms: list[str], streaming: bool) -> str:
    params = [
        ("model", model or "nova-3"),
        ("language", deepgram_language(language)),
        ("smart_format", "true"),
        ("punctuate", "true"),
    ]
    if streaming:
        params += [
            ("encoding", "linear16"),
            ("sample_rate", str(sample_rate)),
            ("channels", "1"),
            ("interim_results", "true"),
            ("endpointing", "300"),
            ("utterance_end_ms", "1000"),
            ("vad_events", "true"),
        ]
    for term in keyterms[:50]:
        params.append(("keyterm", term))
    return urllib.parse.urlencode(params)


class DeepgramLiveSession(StreamingSession):
    def __init__(self, api_key: str, model: str = "nova-3", language: str | None = None,
                 sample_rate: int = 16000, keyterms: list[str] | None = None):
        super().__init__()
        self.api_key = api_key
        self.model = model
        self.language = language
        self.sample_rate = sample_rate
        self.keyterms = keyterms or []
        self._ws = None
        self._audio: queue.Queue = queue.Queue()
        self._open = threading.Event()
        self._finalized = threading.Event()
        self._closed_evt = threading.Event()
        self._ended = False
        self._closed = False

    def start(self) -> None:
        if not self.api_key:
            self.error = "No Deepgram API key is configured."
            self._closed_evt.set()
            return
        threading.Thread(target=self._run, name="deepgram-ws", daemon=True).start()

    def send_audio(self, pcm: bytes) -> None:
        if pcm and not self._ended and not self._closed:
            self._audio.put(pcm)

    def finish(self, timeout: float = 3.0) -> str:
        if not self._ended:
            self._ended = True
            self._audio.put(_END)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._finalized.is_set() or self._closed_evt.is_set() or self.error:
                break
            time.sleep(0.02)
        else:
            self.timed_out = True
            logger.warning(f"Deepgram: timed out waiting for the final transcript. State: {self.diagnostics()}")
        return self.transcript()

    def close(self) -> None:
        self._closed = True
        self._audio.put(_END)
        ws = self._ws
        if ws is not None:
            try:
                ws.send(json.dumps({"type": "CloseStream"}))
            except Exception:
                pass
            try:
                ws.close()
            except Exception:
                pass

    # -------------------------------------------------------------- internals
    def _run(self):
        from websockets.exceptions import InvalidStatus
        from websockets.sync.client import connect

        url = f"{DEEPGRAM_WS_URL}?{build_query(self.model, self.language, self.sample_rate, self.keyterms, True)}"
        try:
            self._ws = connect(url, additional_headers={"Authorization": f"Token {self.api_key}"},
                               open_timeout=5, ping_interval=None, max_size=2 ** 22)
        except InvalidStatus as exc:
            status = exc.response.status_code
            self.error = "Your Deepgram API key was rejected." if status in (401, 403) else f"Deepgram refused the connection (HTTP {status})."
            logger.error(self.error)
            self._closed_evt.set()
            return
        except Exception as exc:
            self.error = f"Couldn't connect to Deepgram: {exc}"
            logger.error(self.error)
            self._closed_evt.set()
            return

        self._open.set()
        threading.Thread(target=self._send_loop, name="deepgram-send", daemon=True).start()
        try:
            for message in self._ws:
                if isinstance(message, str):
                    self._on_message(message)
        except Exception as exc:
            if not self._closed:
                logger.debug(f"Deepgram connection closed: {exc}")
        finally:
            self._closed_evt.set()

    def _send_loop(self):
        while True:
            item = self._audio.get()
            if item is _END:
                if not self._closed:
                    try:
                        self._ws.send(json.dumps({"type": "Finalize"}))
                    except Exception as e:
                        logger.debug(f"Deepgram finalize failed: {e}")
                return
            try:
                self._ws.send(item)
            except Exception as e:
                logger.error(f"Deepgram send failed: {e}")
                return

    def _on_message(self, message: str):
        try:
            data = json.loads(message)
        except ValueError:
            return
        kind = data.get("type")
        if kind == "Results":
            alt = (data.get("channel", {}).get("alternatives") or [{}])[0]
            text = alt.get("transcript", "")
            if data.get("is_final"):
                self._add_segment(text)
            else:
                self._set_partial(text)
            if data.get("from_finalize"):
                self._finalized.set()
            if data.get("speech_final") and self.transcript():
                self._speech_ended()
        elif kind == "UtteranceEnd":
            if self.transcript():
                self._speech_ended()
        elif kind == "Error" or data.get("err_code"):
            self.error = f"Deepgram error: {data.get('description') or data.get('err_msg') or data}"
