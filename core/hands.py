"""
Smart Jarvis - Hands (Windows automation)
-----------------------------------------
Low-level OS actions used by the assistant's tools and by dictation:
launching apps, managing windows, media keys, typing/pasting text, hotkeys.

App launching resolves names against a small alias table, then against every
Start Menu shortcut (so any installed app can be opened by name), then
falls back to the shell. Each method returns a short result string or raises
`ActionError` with a message that can be read back to the user.
"""

import difflib
import glob
import logging
import os
import subprocess
import threading
import time
import webbrowser

logger = logging.getLogger(__name__)


class ActionError(Exception):
    """An OS action that could not be completed; the message is user-facing."""


# Spoken name -> shell target. Shortcut search covers everything else.
APP_ALIASES = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "task manager": "taskmgr.exe",
    "command prompt": "cmd.exe",
    "cmd": "cmd.exe",
    "terminal": "wt.exe",
    "windows terminal": "wt.exe",
    "powershell": "powershell.exe",
    "file explorer": "explorer.exe",
    "explorer": "explorer.exe",
    "files": "explorer.exe",
    "settings": "ms-settings:",
    "windows settings": "ms-settings:",
    "clock": "ms-clock:",
    "alarms": "ms-clock:",
    "camera": "microsoft.windows.camera:",
    "store": "ms-windows-store:",
    "microsoft store": "ms-windows-store:",
    "edge": "msedge",
    "microsoft edge": "msedge",
    "chrome": "chrome",
    "google chrome": "chrome",
    "vs code": "code",
    "vscode": "code",
    "visual studio code": "code",
    "spotify": "spotify:",
}

MEDIA_KEYS = {
    "play_pause": 0xB3,
    "next": 0xB0,
    "previous": 0xB1,
    "stop": 0xB2,
    "volume_up": 0xAF,
    "volume_down": 0xAE,
    "mute": 0xAD,
}

VK_NAMES = {
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "windows": 0x5B,
    "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B, "tab": 0x09, "space": 0x20,
    "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "printscreen": 0x2C, "capslock": 0x14,
    **{f"f{i}": 0x6F + i for i in range(1, 13)},
}

_KEYEVENTF_EXTENDEDKEY = 0x0001
_KEYEVENTF_KEYUP = 0x0002


def _key(vk: int, up: bool = False, extended: bool = False):
    import ctypes

    flags = (_KEYEVENTF_KEYUP if up else 0) | (_KEYEVENTF_EXTENDEDKEY if extended else 0)
    ctypes.windll.user32.keybd_event(vk, 0, flags, 0)


def mask_alt():
    """Taps unassigned VK 0xE8 so a pending Alt release doesn't activate menus/keytips."""
    _key(0xE8)
    _key(0xE8, up=True)


class Hands:
    def __init__(self):
        self._shortcuts: dict[str, str] | None = None
        self._shortcuts_lock = threading.Lock()
        threading.Thread(target=self._index_shortcuts, daemon=True).start()

    # ------------------------------------------------------------- apps
    def _index_shortcuts(self) -> dict[str, str]:
        with self._shortcuts_lock:
            if self._shortcuts is not None:
                return self._shortcuts
            roots = [
                os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
                os.path.join(os.environ.get("PROGRAMDATA", r"C:\ProgramData"), r"Microsoft\Windows\Start Menu\Programs"),
                os.path.join(os.path.expanduser("~"), "Desktop"),
            ]
            found = {}
            for root in roots:
                for path in glob.glob(os.path.join(root, "**", "*.lnk"), recursive=True):
                    name = os.path.splitext(os.path.basename(path))[0].lower()
                    if "uninstall" in name or "readme" in name:
                        continue
                    found.setdefault(name, path)
            self._shortcuts = found
            logger.debug(f"Indexed {len(found)} Start Menu shortcuts.")
            return found

    def find_app(self, name: str) -> str | None:
        """Resolves a spoken app name to a launch target (alias, shortcut path or None)."""
        key = name.lower().strip().removesuffix(".exe")
        if key in APP_ALIASES:
            return APP_ALIASES[key]
        shortcuts = self._index_shortcuts()
        if key in shortcuts:
            return shortcuts[key]
        starts = [n for n in shortcuts if n.startswith(key)]
        if starts:
            return shortcuts[min(starts, key=len)]
        contains = [n for n in shortcuts if key in n]
        if contains:
            return shortcuts[min(contains, key=len)]
        close = difflib.get_close_matches(key, list(shortcuts), n=1, cutoff=0.75)
        return shortcuts[close[0]] if close else None

    def open_app(self, name: str) -> str:
        if not name or not name.strip():
            raise ActionError("No application name was given.")
        if self.focus_window(name, quiet=True):
            return f"Switched to {name}."
        target = self.find_app(name)
        if target is None:
            raise ActionError(f"I couldn't find an app called {name}.")
        try:
            if target.endswith(":") or target.endswith(".lnk"):
                os.startfile(target)
            else:
                subprocess.Popen(f'start "" "{target}"', shell=True)
        except OSError as e:
            raise ActionError(f"Windows couldn't start {name}: {e.strerror or e}")
        logger.info(f"Launched '{name}' via {target}")
        return f"Opened {name}."

    def open_url(self, url: str) -> str:
        url = url.strip()
        if not url:
            raise ActionError("No address was given.")
        if "://" not in url:
            url = "https://" + url
        if not url.lower().startswith(("http://", "https://")):
            raise ActionError("Only web addresses can be opened.")
        webbrowser.open(url)
        return f"Opened {url}."

    # ---------------------------------------------------------- windows
    @staticmethod
    def _visible_windows() -> list[tuple[int, str]]:
        import win32gui

        windows = []

        def collect(hwnd, _):
            if win32gui.IsWindowVisible(hwnd):
                title = win32gui.GetWindowText(hwnd).strip()
                if title and title not in ("Program Manager", "Windows Input Experience"):
                    windows.append((hwnd, title))

        win32gui.EnumWindows(collect, None)
        return windows

    def _match_window(self, query: str) -> tuple[int, str] | None:
        query = query.lower().strip()
        windows = self._visible_windows()
        for hwnd, title in windows:  # EnumWindows is in z-order, so the first match is the most recent
            if query in title.lower():
                return hwnd, title
        close = difflib.get_close_matches(query, [t.lower() for _, t in windows], n=1, cutoff=0.6)
        if close:
            return next((h, t) for h, t in windows if t.lower() == close[0])
        return None

    @staticmethod
    def _bring_to_front(hwnd: int):
        import ctypes

        import win32con
        import win32gui

        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        # A synthetic Alt press lifts Windows' foreground-lock for this process; the
        # masked tap (0xE8) stops that Alt from activating the target's menu bar.
        _key(0x12)
        mask_alt()
        _key(0x12, up=True)
        ctypes.windll.user32.SetForegroundWindow(hwnd)

    def focus_window(self, query: str, quiet: bool = False) -> str | None:
        match = self._match_window(query)
        if not match:
            if quiet:
                return None
            raise ActionError(f"No open window matches {query}.")
        self._bring_to_front(match[0])
        return f"Switched to {match[1]}."

    def window_action(self, action: str, query: str = "") -> str:
        import win32con
        import win32gui

        if query:
            match = self._match_window(query)
            if not match:
                raise ActionError(f"No open window matches {query}.")
            hwnd, title = match
        else:
            hwnd = win32gui.GetForegroundWindow()
            title = win32gui.GetWindowText(hwnd) or "the active window"

        action = action.lower()
        if action == "minimize":
            win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
        elif action == "maximize":
            win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
        elif action == "restore":
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        elif action == "close":
            win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
        elif action == "focus":
            self._bring_to_front(hwnd)
        else:
            raise ActionError(f"Unknown window action {action}.")
        done = {"minimize": "Minimized", "maximize": "Maximized", "restore": "Restored",
                "close": "Closed", "focus": "Switched to"}[action]
        return f"{done} {title}."

    def list_windows(self) -> list[str]:
        return [title for _, title in self._visible_windows()][:30]

    # ------------------------------------------------------------ input
    def media_key(self, action: str, times: int = 1) -> str:
        vk = MEDIA_KEYS.get(action)
        if vk is None:
            raise ActionError(f"Unknown media action {action}.")
        for _ in range(max(1, min(int(times), 50))):
            _key(vk, extended=True)
            _key(vk, up=True, extended=True)
        return "Done."

    def press_keys(self, combo: str) -> str:
        """Presses a combination such as 'ctrl+shift+t' or 'alt+f4'."""
        names = [p.strip().lower() for p in combo.replace(" ", "").split("+") if p.strip()]
        codes = []
        for name in names:
            if name in VK_NAMES:
                codes.append(VK_NAMES[name])
            elif len(name) == 1 and name.isalnum():
                codes.append(ord(name.upper()))
            else:
                raise ActionError(f"Unknown key {name}.")
        for vk in codes:
            _key(vk)
        for vk in reversed(codes):
            _key(vk, up=True)
        return f"Pressed {combo}."

    @staticmethod
    def release_modifiers():
        """
        Releases Ctrl/Alt/Shift so a still-held hotkey doesn't combine with injected keys.

        A bare Alt key-up activates the target app's menu bar, so an unassigned
        virtual key (0xE8, the "menu mask" key AutoHotkey uses) is tapped first.
        The Windows key is never touched: a stray Win key-up opens the Start menu
        and steals the paste.
        """
        mask_alt()
        for vk in (0x11, 0xA2, 0xA3, 0x12, 0xA4, 0xA5, 0x10, 0xA0, 0xA1):
            _key(vk, up=True)

    def paste_text(self, text: str, restore_clipboard: bool = True) -> str:
        """Pastes `text` into the focused control, preserving the user's clipboard."""
        import pyperclip

        try:
            previous = pyperclip.paste()
        except Exception:
            previous = None
        pyperclip.copy(text)
        self.release_modifiers()
        time.sleep(0.05)
        _key(0x11)
        _key(0x56)
        _key(0x56, up=True)
        _key(0x11, up=True)

        if restore_clipboard and previous is not None:
            def restore():
                time.sleep(0.6)
                try:
                    if pyperclip.paste() == text:
                        pyperclip.copy(previous)
                except Exception:
                    pass
            threading.Thread(target=restore, daemon=True).start()
        return "Typed the text."

    def click_at(self, x: int, y: int, double: bool = False) -> str:
        import pyautogui

        pyautogui.moveTo(x, y, duration=0.25)
        if double:
            pyautogui.doubleClick()
        else:
            pyautogui.click()
        return f"Clicked at {x}, {y}."
