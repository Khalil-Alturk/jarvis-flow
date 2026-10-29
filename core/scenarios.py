"""
Smart Jarvis - Scenarios Manager
--------------------------------
This module implements custom automation macro sequences ("Scenarios") defined
in the `config/scenarios.json` file. It matches spoken command triggers against
scenarios, executes successive step-by-step actions (speak, wait, open app, browser clicks),
and logs execution outcomes.
"""

import json
import logging
import os
import re
import time

logger = logging.getLogger(__name__)

class ScenarioManager:
    """
    ScenarioManager parses scenarios.json on disk, detects command trigger strings,
    and handles sequential automated execution loops.
    """
    
    def __init__(self, path="config/scenarios.json"):
        """
        Initializes the ScenarioManager and loads definitions from disk.
        
        Parameters:
            path (str): File path to scenarios.json database.
        """
        self.path = path
        self.scenarios = []
        self.load()

    def load(self):
        """
        Loads the list of scenarios from the JSON database file.
        """
        try:
            if os.path.exists(self.path):
                with open(self.path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.scenarios = data.get("scenarios", [])
            else:
                self.scenarios = []
        except Exception as e:
            logger.error(f"Failed to load scenarios file: {e}")
            self.scenarios = []

    def save(self):
        """
        Saves the current scenarios list back to the JSON database file.
        """
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({"scenarios": self.scenarios}, f, indent=2)
        except Exception as e:
            logger.error(f"Failed to save scenarios file: {e}")

    def match(self, text: str) -> dict | None:
        """
        Returns the enabled scenario whose trigger phrase appears in `text` as whole
        words (so a "test" trigger doesn't fire on "latest news"). Longest trigger wins.
        """
        spoken = " " + re.sub(r"[^\w\s]", " ", text.lower()) + " "
        spoken = re.sub(r"\s+", " ", spoken)
        best = None
        for scenario in self.scenarios:
            if not scenario.get("enabled", True):
                continue
            trigger = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", scenario.get("trigger", "").lower())).strip()
            if trigger and f" {trigger} " in spoken and (best is None or len(trigger) > len(best[0])):
                best = (trigger, scenario)
        if best:
            logger.info(f"Scenario trigger '{best[0]}' matched '{text}'")
            return best[1]
        return None

    def find(self, name: str) -> dict | None:
        """Finds a scenario by (case-insensitive, partial) name."""
        name = (name or "").lower().strip()
        exact = [s for s in self.scenarios if s.get("name", "").lower() == name]
        if exact:
            return exact[0]
        partial = [s for s in self.scenarios if name and name in s.get("name", "").lower()]
        return partial[0] if partial else None

    def execute(self, scenario: dict, toolbox) -> list[dict]:
        """
        Runs the scenario's steps in order through the shared ToolBox.
        Returns one {"status": "success"|"error", "action": str} per step.
        """
        logger.info(f"Executing scenario: {scenario.get('name')}")
        results = []
        for i, step in enumerate(scenario.get("steps", []), 1):
            kind = step.get("type")
            label, outcome = kind, None
            try:
                if kind == "speak":
                    label = f"Speak: {step.get('text', '')}"
                    if toolbox.mouth:
                        toolbox.mouth.speak(step.get("text", ""))
                elif kind == "wait":
                    seconds = float(step.get("seconds", 1.0))
                    label = f"Wait {seconds}s"
                    time.sleep(seconds)
                elif kind == "open_app":
                    label = f"Open app: {step.get('target', '')}"
                    outcome = toolbox.call("open_app", {"name": step.get("target", "")})
                elif kind in ("navigate", "open_tab"):
                    url = step.get("url", "")
                    label = f"{kind}: {url}"
                    outcome = toolbox.call("open_website", {"url": url, "new_tab": kind == "open_tab"})
                elif kind in ("type", "click"):
                    selector = step.get("selector", "")
                    label = f"{kind} {selector}"
                    if toolbox.bridge is None:
                        outcome = {"error": "Browser bridge unavailable."}
                    else:
                        params = {"selector": selector}
                        if kind == "type":
                            params.update(text=step.get("text", ""), submit=bool(step.get("submit", False)))
                        res = toolbox.bridge.request(kind, params)
                        outcome = {"result": res.get("result")} if res.get("ok") else {"error": res.get("error")}
                elif kind == "media_control":
                    command = step.get("command", "play_pause")
                    legacy = {"pause": "play_pause", "play": "play_pause", "toggle": "play_pause",
                              "volume up": "volume_up", "volume down": "volume_down"}
                    label = f"Media: {command}"
                    outcome = toolbox.call("media_control", {"action": legacy.get(command, command)})
                elif kind == "keys":
                    label = f"Keys: {step.get('keys', '')}"
                    outcome = toolbox.call("press_keys", {"keys": step.get("keys", "")})
                else:
                    outcome = {"error": f"Unknown step type {kind}"}
            except Exception as e:
                outcome = {"error": str(e)}
            ok = outcome is None or "error" not in outcome
            if not ok:
                logger.warning(f"Scenario step {i} ({label}) failed: {outcome.get('error')}")
            results.append({"status": "success" if ok else "error",
                            "action": label if ok else f"{label} - {outcome.get('error')}"})
        return results
