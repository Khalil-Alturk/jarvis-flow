"""
Smart Jarvis - entry point
--------------------------
    python main.py              start the assistant with its GUI
    python main.py --diagnose   check API keys, models, microphone and exit
    python main.py --no-gui     run the assistant without the GUI (Ctrl+C to quit)

Logs are written to logs/jarvis.log (rotated), including uncaught errors
from any thread, so problems can be diagnosed after the fact.
"""

import argparse
import logging
import logging.handlers
import os
import sys
import threading


def _prepare_environment() -> str:
    # Windows Startup launches apps with System32 as the working directory.
    app_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
    os.chdir(app_dir)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    try:
        import ctypes

        # Per-monitor DPI awareness: screenshots and mouse clicks use the same physical pixels.
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    from dotenv import load_dotenv

    load_dotenv()
    load_dotenv(os.path.join(app_dir, "config", ".env"))
    return app_dir


def _setup_logging(verbose: bool = False):
    os.makedirs("logs", exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    file_handler = logging.handlers.RotatingFileHandler(os.path.join("logs", "jarvis.log"), maxBytes=2_000_000,
                                                        backupCount=3, encoding="utf-8")
    file_handler.setFormatter(fmt)
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    root.addHandler(file_handler)
    root.addHandler(console)
    for noisy in ("httpx", "httpcore", "websockets", "urllib3", "google_genai", "comtypes", "PIL"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    def log_uncaught(exc_type, exc, tb):
        logging.getLogger("crash").critical("Uncaught exception", exc_info=(exc_type, exc, tb))

    sys.excepthook = log_uncaught
    threading.excepthook = lambda args: log_uncaught(args.exc_type, args.exc_value, args.exc_traceback)


def _single_instance() -> object | None:
    """Returns a mutex handle, or None if another Jarvis is already running."""
    try:
        import win32api
        import win32event
        import winerror

        handle = win32event.CreateMutex(None, False, "SmartJarvisSingleInstance")
        if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
            return None
        return handle
    except Exception:
        return object()  # can't check; allow running


def main() -> int:
    parser = argparse.ArgumentParser(description="Smart Jarvis desktop voice assistant")
    parser.add_argument("--diagnose", action="store_true", help="run health checks and exit")
    parser.add_argument("--no-gui", action="store_true", help="run without the GUI")
    parser.add_argument("--verbose", action="store_true", help="debug logging")
    args = parser.parse_args()

    _prepare_environment()
    _setup_logging(args.verbose)
    log = logging.getLogger("main")

    if args.diagnose:
        from core.diagnostics import main as diagnose

        return diagnose()

    mutex = _single_instance()
    if mutex is None:
        log.error("Smart Jarvis is already running.")
        return 1

    from core.config_loader import Config
    from core.runtime import Jarvis

    config = Config()
    jarvis = Jarvis(config)
    jarvis.start()

    if args.no_gui:
        log.info("Running without GUI. Press Ctrl+C to quit.")
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
        jarvis.shutdown()
        return 0

    from gui.app import App

    app = App(jarvis)

    def on_close():
        jarvis.shutdown()
        app.destroy()

    app.protocol("WM_DELETE_WINDOW", on_close)
    try:
        app.mainloop()
    finally:
        jarvis.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
