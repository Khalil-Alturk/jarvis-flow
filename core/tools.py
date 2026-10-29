"""
Smart Jarvis - Assistant tools
------------------------------
Everything the assistant can *do* is a tool: a name, a description, a JSON
schema for its arguments and a Python handler. The Brain exposes these to
Gemini via native function calling; the fast path, scenarios and plugins call
the same handlers, so there is exactly one implementation of each action.

Handlers return a short string (or JSON-serializable dict) describing what
happened, or raise `ActionError` with a message the model can relay.

Plugins: any `plugins/*.py` defining `register(toolbox)` can add tools with
`toolbox.add(name, description, parameters, handler)`.
"""

import glob
import importlib.util
import logging
import os
import urllib.parse
from dataclasses import dataclass
from typing import Callable

from google.genai import types

from core.hands import ActionError

logger = logging.getLogger(__name__)


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    handler: Callable


def _schema(properties: dict | None = None, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": properties or {}, "required": required or []}


S = {"type": "string"}
I = {"type": "integer"}
B = {"type": "boolean"}


class ToolBox:
    def __init__(self, hands, timers, memory, bridge=None, vision=None, scenarios=None, mouth=None):
        self.hands = hands
        self.timers = timers
        self.memory = memory
        self.bridge = bridge
        self.vision = vision
        self.scenarios = scenarios
        self.mouth = mouth
        self._tools: dict[str, Tool] = {}
        self._register_builtin()

    # ------------------------------------------------------------ registry
    def add(self, name: str, description: str, parameters: dict, handler: Callable):
        self._tools[name] = Tool(name, description, parameters, handler)

    def names(self) -> list[str]:
        return list(self._tools)

    def declarations(self) -> list[types.FunctionDeclaration]:
        return [
            types.FunctionDeclaration(name=t.name, description=t.description, parameters_json_schema=t.parameters)
            for t in self._tools.values()
        ]

    def call(self, name: str, args: dict | None = None) -> dict:
        """Runs a tool and returns {"result": ...} or {"error": "..."} (never raises)."""
        tool = self._tools.get(name)
        if tool is None:
            return {"error": f"Unknown tool {name}."}
        try:
            result = tool.handler(**(args or {}))
            logger.info(f"Tool {name}({args}) -> {str(result)[:200]}")
            return {"result": result if result is not None else "Done."}
        except ActionError as e:
            logger.warning(f"Tool {name} failed: {e}")
            return {"error": str(e)}
        except TypeError as e:
            logger.warning(f"Tool {name} got bad arguments {args}: {e}")
            return {"error": f"Bad arguments for {name}: {e}"}
        except Exception as e:
            logger.exception(f"Tool {name} crashed")
            return {"error": f"{name} failed: {e}"}

    def load_plugins(self, folder: str = "plugins"):
        for path in sorted(glob.glob(os.path.join(folder, "*.py"))):
            if os.path.basename(path).startswith("_"):
                continue
            try:
                spec = importlib.util.spec_from_file_location(f"jarvis_plugin_{os.path.basename(path)[:-3]}", path)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                if hasattr(module, "register"):
                    module.register(self)
                    logger.info(f"Loaded plugin {os.path.basename(path)}")
            except Exception as e:
                logger.error(f"Plugin {path} failed to load: {e}")

    # ------------------------------------------------------------ builtins
    def _register_builtin(self):
        self.add("open_app", "Open a desktop application by name, or switch to it if it is already open.",
                 _schema({"name": {**S, "description": "App name as the user said it, e.g. 'spotify', 'word'."}}, ["name"]),
                 self.hands.open_app)
        self.add("open_website", "Open a web address in the browser.",
                 _schema({"url": {**S, "description": "Full URL or domain, e.g. 'youtube.com'."},
                          "new_tab": {**B, "description": "Open in a new tab (default true)."}}, ["url"]),
                 self._open_website)
        self.add("web_search", "Search the web. Use site='youtube' to search YouTube videos.",
                 _schema({"query": S, "site": {**S, "description": "Optional: 'youtube', 'google' (default), 'maps', 'images'."}}, ["query"]),
                 self._web_search)
        self.add("media_control", "Control media playback and system volume with the keyboard media keys.",
                 _schema({"action": {**S, "enum": ["play_pause", "next", "previous", "stop", "volume_up", "volume_down", "mute"]},
                          "times": {**I, "description": "Repeat count, e.g. volume steps of 2% each (default 1)."}}, ["action"]),
                 self.hands.media_key)
        self.add("window_control", "Minimize, maximize, restore, close or focus a window. Omit 'window' for the active window.",
                 _schema({"action": {**S, "enum": ["minimize", "maximize", "restore", "close", "focus"]},
                          "window": {**S, "description": "Part of the window title or app name."}}, ["action"]),
                 lambda action, window="": self.hands.window_action(action, window))
        self.add("list_windows", "List the titles of open windows.", _schema(), self.hands.list_windows)
        self.add("type_text", "Type text into whatever input currently has keyboard focus.",
                 _schema({"text": S}, ["text"]), self.hands.paste_text)
        self.add("press_keys", "Press a keyboard shortcut, e.g. 'ctrl+s', 'alt+tab', 'win+d', 'enter'.",
                 _schema({"keys": S}, ["keys"]), lambda keys: self.hands.press_keys(keys))
        self.add("set_timer", "Start a countdown timer.",
                 _schema({"seconds": {**I, "description": "Duration in seconds."}, "label": S}, ["seconds"]),
                 self._set_timer)
        self.add("set_alarm", "Set an alarm for a clock time today (or tomorrow if the time has passed).",
                 _schema({"time": {**S, "description": "24-hour time HH:MM, e.g. '07:30' or '15:00'."}, "label": S}, ["time"]),
                 self._set_alarm)
        self.add("cancel_timers", "Cancel timers/alarms whose label contains the query; empty query cancels all.",
                 _schema({"query": S}), lambda query="": self._cancel_timers(query))
        self.add("list_timers", "List active timers and alarms.", _schema(), lambda: self.timers.list() or "No active timers.")
        self.add("remember", "Save a fact about the user for future conversations.",
                 _schema({"fact": {**S, "description": "A self-contained statement, e.g. 'The user's dog is named Max.'"}}, ["fact"]),
                 lambda fact: "Saved." if self.memory.remember(fact) else "I already knew that.")
        self.add("forget", "Delete saved facts that contain the given words.",
                 _schema({"query": S}, ["query"]),
                 lambda query: f"Forgot {len(r)} fact(s)." if (r := self.memory.forget(query)) else "Nothing matched.")

        if self.vision is not None:
            self.add("look_at_screen", "Take a screenshot and answer a question about what is visible on the screen.",
                     _schema({"question": S}, ["question"]), self.vision.look)
            self.add("click_on_screen", "Find a visible button/icon/link on screen by description and click it. "
                                        "Use only when no other tool can do the job.",
                     _schema({"target": {**S, "description": "What to click, e.g. 'the blue Send button'."},
                              "double_click": B}, ["target"]),
                     self._click_on_screen)

        if self.bridge is not None:
            self.add("browser_get_page", "Get the current browser tab's URL, title, visible text and numbered interactive elements. "
                                         "Call this before clicking or typing in the browser.",
                     _schema(), lambda: self._browser("get_page"))
            self.add("browser_click", "Click an element in the current browser tab by its ref from browser_get_page.",
                     _schema({"ref": I}, ["ref"]), lambda ref: self._browser("click", ref=ref))
            self.add("browser_type", "Type into an element in the current browser tab (ref from browser_get_page; omit ref for the focused element).",
                     _schema({"ref": I, "text": S, "submit": {**B, "description": "Press Enter afterwards."}}, ["text"]),
                     lambda text, ref=None, submit=False: self._browser("type", **({"ref": ref} if ref is not None else {}), text=text, submit=submit))
            self.add("browser_scroll", "Scroll the current browser tab.",
                     _schema({"direction": {**S, "enum": ["up", "down", "top", "bottom"]}}, ["direction"]),
                     lambda direction: self._browser("scroll", direction=direction))
            self.add("browser_read", "Read the main text of the current browser tab.", _schema(),
                     lambda: self._browser("read_text"))
            self.add("browser_tabs", "List, switch to, or close browser tabs, or go back/forward/reload.",
                     _schema({"action": {**S, "enum": ["list", "switch", "close", "back", "forward", "reload"]},
                              "query": {**S, "description": "For 'switch': part of the tab title or URL."}}, ["action"]),
                     self._browser_tabs)

        if self.scenarios is not None:
            self.add("run_scenario", "Run one of the user's saved automation scenarios by name.",
                     _schema({"name": S}, ["name"]), self._run_scenario)

    # ------------------------------------------------------------ handlers
    def _open_website(self, url: str, new_tab: bool = True):
        if self.bridge is not None and self.bridge.is_connected():
            res = self.bridge.request("open_tab" if new_tab else "navigate", {"url": url})
            if res.get("ok"):
                return f"Opened {url}."
        return self.hands.open_url(url)

    def _web_search(self, query: str, site: str = ""):
        q = urllib.parse.quote_plus(query)
        site = (site or "").lower()
        if "youtube" in site:
            url = f"https://www.youtube.com/results?search_query={q}"
        elif "map" in site:
            url = f"https://www.google.com/maps/search/{q}"
        elif "image" in site:
            url = f"https://www.google.com/search?tbm=isch&q={q}"
        else:
            url = f"https://www.google.com/search?q={q}"
        self._open_website(url)
        return f"Searched for {query}."

    def _set_timer(self, seconds: int, label: str = ""):
        item = self.timers.start_timer(float(seconds), label)
        return f"Timer set: {item.describe()}."

    def _set_alarm(self, time: str, label: str = ""):
        try:
            hour, minute = (int(p) for p in time.strip().split(":")[:2])
            if not (0 <= hour < 24 and 0 <= minute < 60):
                raise ValueError
        except ValueError:
            raise ActionError(f"'{time}' is not a valid 24-hour time.")
        item = self.timers.set_alarm(hour, minute, label)
        return f"{item.describe()}."

    def _cancel_timers(self, query: str):
        cancelled = self.timers.cancel(query)
        return f"Cancelled: {', '.join(cancelled)}." if cancelled else "No matching timers."

    def _click_on_screen(self, target: str, double_click: bool = False):
        point = self.vision.locate(target)
        if point is None:
            raise ActionError(f"I couldn't see {target} on the screen.")
        return self.hands.click_at(point[0], point[1], double=double_click)

    def _browser(self, op: str, **params):
        res = self.bridge.request(op, params)
        if not res.get("ok"):
            raise ActionError(res.get("error") or f"Browser action {op} failed.")
        return res.get("result")

    def _browser_tabs(self, action: str, query: str = ""):
        ops = {"list": ("list_tabs", {}), "switch": ("switch_tab", {"query": query}), "close": ("close_tab", {}),
               "back": ("go_back", {}), "forward": ("go_forward", {}), "reload": ("reload", {})}
        if action not in ops:
            raise ActionError(f"Unknown tab action {action}.")
        op, params = ops[action]
        return self._browser(op, **params)

    def _run_scenario(self, name: str):
        scenario = self.scenarios.find(name)
        if scenario is None:
            raise ActionError(f"There's no scenario called {name}.")
        results = self.scenarios.execute(scenario, self)
        failed = [r for r in results if r["status"] != "success"]
        return f"Ran {scenario['name']}." + (f" {len(failed)} step(s) failed." if failed else "")
