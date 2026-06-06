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
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({"scenarios": self.scenarios}, f, indent=2)
        except Exception as e:
            logger.error(f"Failed to save scenarios file: {e}")

    def match(self, text: str) -> dict | None:
        """
        Matches a spoken text command against scenario triggers.
        
        Parameters:
            text (str): The transcribed command string.
            
        Returns:
            dict: The matching scenario dictionary if a trigger matches, otherwise None.
        """
        text = text.lower()
        for scenario in self.scenarios:
            if not scenario.get("enabled", True):
                continue
            trigger = scenario.get("trigger", "").lower()
            if trigger and trigger in text:
                logger.info(f"Trigger matched scenario: '{trigger}' in command '{text}'")
                return scenario
        return None

    def execute(self, scenario: dict, hands, mouth) -> list[dict]:
        """
        Executes scenario action steps in sequence.
        
        Parameters:
            scenario (dict): Scenario definition containing name and lists of steps.
            hands (Hands): OS Automation driver.
            mouth (Mouth): Voice synthesizer helper.
            
        Returns:
            list: List of execution step result logs.
        """
        logger.info(f"Executing scenario: {scenario.get('name')}")
        results = []
        
        steps = scenario.get("steps", [])
        for i, step in enumerate(steps):
            step_type = step.get("type")
            logger.info(f"Executing step {i+1}/{len(steps)}: {step_type}")
            
            try:
                # ROUTE STEP TYPE DEFINITIONS
                
                # 1. Text-To-Speech Output
                if step_type == "speak":
                    text = step.get("text", "")
                    mouth.speak(text)
                    results.append({"status": "success", "action": f"Speak: {text}"})
                
                # 2. Time delay sleep
                elif step_type == "wait":
                    seconds = float(step.get("seconds", 1.0))
                    time.sleep(seconds)
                    results.append({"status": "success", "action": f"Wait {seconds}s"})
                
                # 3. Native App execution
                elif step_type == "open_app":
                    target = step.get("target", "")
                    intent = {"action": "open_app", "target": target, "command": "open"}
                    success = hands.execute_intent(intent)
                    status = "success" if success else "error"
                    results.append({"status": status, "action": f"Open App: {target}"})
                    
                # 4. Chrome helper URL navigation
                elif step_type in ["navigate", "open_tab"]:
                    url = step.get("url", "")
                    intent = {
                        "action": "browser_extension", 
                        "operation": step_type, 
                        "value": url
                    }
                    success = hands.execute_intent(intent)
                    status = "success" if success else "error"
                    results.append({"status": status, "action": f"{step_type}: {url}"})
                    
                # 5. Chrome text input typing
                elif step_type == "type":
                    text = step.get("text", "")
                    selector = step.get("selector", "")
                    intent = {
                        "action": "browser_extension", 
                        "operation": "type", 
                        "selector": selector,
                        "value": text
                    }
                    success = hands.execute_intent(intent)
                    status = "success" if success else "error"
                    results.append({"status": status, "action": f"Type '{text}' into {selector}"})
                    
                # 6. Chrome element clicking
                elif step_type == "click":
                    selector = step.get("selector", "")
                    intent = {
                        "action": "browser_extension", 
                        "operation": "click", 
                        "selector": selector
                    }
                    success = hands.execute_intent(intent)
                    status = "success" if success else "error"
                    results.append({"status": status, "action": f"Click {selector}"})
                    
                # 7. Native media keys
                elif step_type == "media_control":
                    command = step.get("command", "")
                    intent = {"action": "media_control", "command": command}
                    success = hands.execute_intent(intent)
                    status = "success" if success else "error"
                    results.append({"status": status, "action": f"Media: {command}"})
                
                else:
                    logger.warning(f"Unknown scenario step type encountered: {step_type}")
                    results.append({"status": "error", "action": f"Unknown type: {step_type}"})
                    
            except Exception as e:
                logger.error(f"Error executing step {step}: {e}")
                results.append({"status": "error", "action": f"Error in {step_type}: {e}"})
                
        return results
