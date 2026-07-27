"""
Smart Jarvis - Brain (Intent Processor & LLM Formatting Engine)
----------------------------------------------------------------
This module acts as the core controller of Smart Jarvis.
1. It processes user commands by running them through an LLM (Gemini, OpenAI, or Ollama)
   to classify intents into structured JSON objects (which are then executed by `Hands`).
2. It handles "Smart Dictation" formatting (Prose vs Developer Mode).
3. It performs visual fallbacks by screenshot analysis if buttons cannot be clicked natively.
4. It monitors manual corrections in the focused control via Windows UI Automation (UIA)
   to automatically build the user's custom dictionary.
"""

import logging
import json
import os
import pyautogui
import threading
from google import genai
from google.genai import types
from core import sound_fx

logger = logging.getLogger(__name__)

class Brain:
    """
    Brain coordinates LLM processing, intent matching, visual click detection,
    and background UI Automation polling for auto-dictionary learning.
    """
    
    def __init__(self, memory, hands, mouth, app_state=None, scenario_manager=None, config=None):
        """
        Initializes the Brain instance, sets up model properties and loaded plugins.
        
        Parameters:
            memory (Memory): System memory layer for persistent contexts.
            hands (Hands): Hands system driving OS keyboard/mouse events.
            mouth (Mouth): Voice output synthesizer.
            app_state (AppState): Global status manager.
            scenario_manager (ScenarioManager): Scripted scenarios coordinator.
            config (Config): System settings manager.
        """
        self.memory = memory
        self.hands = hands
        self.mouth = mouth
        self.app_state = app_state
        self.scenario_manager = scenario_manager
        self.config = config
        
        # Load API keys from config or fallback to system environment variables
        self.api_key = self.config.llm_api_key if self.config and self.config.llm_api_key else os.environ.get("GEMINI_API_KEY")
        if not self.api_key and (not self.config or self.config.llm_provider != "ollama"):
            logger.warning("API Key not found. LLM services may fail to connect.")
            
        self.client = genai.Client(api_key=self.api_key) if self.api_key else None
        self._gemini_client = self.client
        self._gemini_key = self.api_key
        self._openai_client = None
        self._openai_key = None
        
        self.model = "gemini-3.1-flash-lite" 
        self.conversation_history = []
        self.consecutive_failures = 0
        
        logger.info(f"Brain initialized. Ready to parse intents using {self.model}.")

    def process_command(self, text_command: str):
        """
        Takes transcribed text, evaluates custom scenarios, uses the LLM
        to identify intent, and triggers Hands automation.
        
        Parameters:
            text_command (str): Transcribed command speech string.
        """
        logger.info(f"Processing command: {text_command}")
        
        if self.app_state:
            self.app_state.status = "Processing"
            self.app_state.last_command = text_command
            
        # 0. Evaluate scenario macro matches first
        if self.scenario_manager:
            scenario = self.scenario_manager.match(text_command)
            if scenario:
                logger.info(f"Triggering custom scenario: {scenario.get('name')}")
                if self.app_state:
                    self.app_state.last_action = f"Scenario: {scenario.get('name')}"
                results = self.scenario_manager.execute(scenario, self.hands, self.mouth)
                if self.app_state:
                    self.app_state.add_history({
                        "timestamp": __import__('time').time(),
                        "command": text_command,
                        "action": f"Scenario: {scenario.get('name')}",
                        "results": results
                    })
                    self.app_state.status = "Idle"
                return
        
        # 1. Update conversation window
        user_msg = {"role": "user", "parts": [{"text": text_command}]}
        self.conversation_history.append(user_msg)
        
        if len(self.conversation_history) > 10:
            self.conversation_history = self.conversation_history[-10:]
            
        # 2. Get LLM response
        intent = self._generate_intent()
        
        # 3. Retrieve DOM elements context from extension if intent needs browser selectors
        needs_dom = intent.get("action") == "unknown" or (
            intent.get("action") == "browser_extension" and 
            not intent.get("selector") and 
            intent.get("operation") not in ["navigate", "open_tab"]
        )
        if intent and needs_dom:
            logger.info("Action requires DOM. Requesting DOM snapshot for context...")
            from core.server import request_dom_snapshot
            dom = request_dom_snapshot(timeout=5)
            if dom:
                page_url = dom.get("url", "unknown")
                page_title = dom.get("title", "unknown")
                elements = dom.get("elements", [])
                elements_text = json.dumps(elements[:50], indent=1)
                
                dom_context = (
                    f"\n\n[Current page DOM context]\n"
                    f"URL: {page_url}\n"
                    f"Title: {page_title}\n"
                    f"Interactive elements:\n{elements_text}"
                )
                
                # Append DOM string to the conversation block
                self.conversation_history[-1]["parts"][0]["text"] += dom_context
                logger.info(f"Re-prompting with DOM context from: {page_title}")
                
                dom_intent = self._generate_intent()
                if dom_intent:
                    intent = dom_intent

        # 4. Handle intent execution
        if intent:
            model_msg = {"role": "model", "parts": [{"text": json.dumps(intent)}]}
            self.conversation_history.append(model_msg)
            if len(self.conversation_history) > 10:
                self.conversation_history = self.conversation_history[-10:]
                
            # Perform text-to-speech output feedback
            if "response" in intent and intent["response"]:
                self.mouth.speak(intent["response"])
                
            # Trigger OS interactions
            success = self.hands.execute_intent(intent)
            if success:
                self.consecutive_failures = 0
            else:
                self.consecutive_failures += 1

            if not success and intent.get("action") == "open_app":
                # Trigger visual fallback click if application window could not be opened natively
                target = intent.get("target")
                self.mouth.speak(f"I don't have a native command for {target}. Let me look for it on your screen.")
                coords = self.visual_fallback_click(target)
                if coords:
                    screen_h = pyautogui.size()[1]
                    is_taskbar = coords[1] > (screen_h * 0.9)
                    self.hands.click_at(coords[0], coords[1], double_click=not is_taskbar)
                    self.mouth.speak("Found it and clicked.")
                else:
                    self.mouth.speak(f"I couldn't find {target} on your screen.")
            
            if self.app_state:
                self.app_state.last_action = f"{intent.get('action')}: {intent.get('command')}"
                self.app_state.add_history({
                    "timestamp": __import__('time').time(),
                    "command": text_command,
                    "action": f"{intent.get('action')}: {intent.get('command')}",
                    "results": [{"status": "success" if success else "error", "action": str(intent)}]
                })
        else:
            self.consecutive_failures += 1
            logger.warning("Failed to parse intent from command.")
            sound_fx.play_sound("failed")
            
            if self.app_state:
                self.app_state.last_action = "Failed to parse intent"
                self.app_state.add_history({
                    "timestamp": __import__('time').time(),
                    "command": text_command,
                    "action": "Failed to parse intent",
                    "results": [{"status": "error", "action": "None"}]
                })
            if self.conversation_history and self.conversation_history[-1]["role"] == "user":
                self.conversation_history.pop()
                
        if self.app_state:
            self.app_state.status = "Idle"

    def _generate_intent(self) -> dict:
        """
        Dispatches conversation history to the configured LLM provider to extract intents.
        
        Returns:
            dict: Structured command parameters or None.
        """
        provider = self.config.llm_provider if self.config else "gemini"
        model_name = self.config.llm_model if self.config else "gemini-3.1-flash-lite"
        base_system_instruction = self.config.system_prompt if self.config else ""
        
        # --- Dynamically Inject Real-Time System Context (Date, Time, Timers) ---
        from datetime import datetime
        now = datetime.now()
        datetime_str = now.strftime("%A, %B %d, %Y %I:%M:%S %p")
        
        timers_str = "None"
        if hasattr(self, 'hands') and getattr(self.hands, 'timer_manager', None):
            active_t = self.hands.timer_manager.list_timers()
            if active_t:
                timers_str = "; ".join(active_t)
                
        time_context = f"\n\n[Real-Time System Context]\n- Current Date & Time: {datetime_str}\n- Active Timers & Alarms: {timers_str}"
        system_instruction = base_system_instruction + time_context
        
        # --- Automatic Screenshot on Consecutive Failures ---
        screenshot_data = None
        if self.consecutive_failures >= 2:
            logger.info("Consecutive failures detected. Attaching screenshot for visual context.")
            try:
                import pyautogui
                from io import BytesIO
                screenshot = pyautogui.screenshot()
                img_byte_arr = BytesIO()
                screenshot.save(img_byte_arr, format='PNG')
                screenshot_data = img_byte_arr.getvalue()
            except Exception as e:
                logger.error(f"Failed to attach screenshot: {e}")

        try:
            if provider == "gemini":
                api_key = self.config.llm_api_key if self.config and self.config.llm_api_key else os.environ.get("GEMINI_API_KEY")
                if not self._gemini_client or self._gemini_key != api_key:
                    self._gemini_client = genai.Client(api_key=api_key) if api_key else self.client
                    self._gemini_key = api_key
                client = self._gemini_client
                if not client:
                    logger.error("Gemini API Key missing.")
                    return None
                    
                contents = list(self.conversation_history)
                if screenshot_data:
                    last_msg = contents[-1].copy()
                    last_msg["parts"] = list(last_msg["parts"])
                    last_msg["parts"].append({"mime_type": "image/png", "data": screenshot_data})
                    contents[-1] = last_msg

                response = client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        response_mime_type="application/json",
                    ),
                )
                result_text = response.text.strip()
                
            elif provider == "openai":
                import openai
                api_key = self.config.llm_api_key if self.config and self.config.llm_api_key else os.environ.get("OPENAI_API_KEY")
                if not api_key:
                    logger.error("OpenAI API Key missing.")
                    return None
                
                messages = [{"role": "system", "content": system_instruction}]
                for msg in self.conversation_history:
                    role = "assistant" if msg["role"] == "model" else "user"
                    messages.append({"role": role, "content": msg["parts"][0]["text"]})
                    
                if not self._openai_client or self._openai_key != api_key:
                    self._openai_client = openai.OpenAI(api_key=api_key)
                    self._openai_key = api_key
                client = self._openai_client
                response = client.chat.completions.create(
                    model=model_name,
                    messages=messages,
                    response_format={"type": "json_object"}
                )
                result_text = response.choices[0].message.content.strip()
                
            elif provider == "ollama":
                import requests
                messages = [{"role": "system", "content": system_instruction}]
                for msg in self.conversation_history:
                    role = "assistant" if msg["role"] == "model" else "user"
                    messages.append({"role": role, "content": msg["parts"][0]["text"]})
                
                payload = {
                    "model": model_name,
                    "messages": messages,
                    "stream": False,
                    "format": "json"
                }
                response = requests.post("http://localhost:11434/api/chat", json=payload)
                response.raise_for_status()
                result_text = response.json().get("message", {}).get("content", "").strip()
                
            else:
                logger.error(f"Unknown LLM provider: {provider}")
                return None

            # Clean markdown code blocks from response strings
            if result_text.startswith("```json"):
                result_text = result_text[7:]
            elif result_text.startswith("```"):
                result_text = result_text[3:]
            if result_text.endswith("```"):
                result_text = result_text[:-3]
            
            result_text = result_text.strip()
            intent = json.loads(result_text)
            logger.info(f"Parsed Intent: {json.dumps(intent, indent=2)}")
            return intent
            
        except Exception as e:
            logger.error(f"LLM generation failed ({provider}): {e}")
            return None

    def _call_llm(self, prompt: str) -> str:
        """
        Sends a single raw prompt string to the configured LLM and returns the text output.
        
        Parameters:
            prompt (str): Prompt command instructions.
            
        Returns:
            str: Raw textual model response.
        """
        provider = self.config.llm_provider if self.config else "gemini"
        model_name = self.config.llm_model if self.config else "gemini-3.1-flash-lite"
        
        try:
            if provider == "gemini":
                api_key = self.config.llm_api_key if self.config and self.config.llm_api_key else os.environ.get("GEMINI_API_KEY")
                if not self._gemini_client or self._gemini_key != api_key:
                    self._gemini_client = genai.Client(api_key=api_key) if api_key else self.client
                    self._gemini_key = api_key
                client = self._gemini_client
                if not client:
                    raise ValueError("Gemini API Key missing.")
                    
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                )
                return response.text.strip()
                
            elif provider == "openai":
                import openai
                api_key = self.config.llm_api_key if self.config and self.config.llm_api_key else os.environ.get("OPENAI_API_KEY")
                if not api_key:
                    raise ValueError("OpenAI API Key missing.")
                    
                if not self._openai_client or self._openai_key != api_key:
                    self._openai_client = openai.OpenAI(api_key=api_key)
                    self._openai_key = api_key
                client = self._openai_client
                response = client.chat.completions.create(
                    model=model_name,
                    messages=[{"role": "user", "content": prompt}]
                )
                return response.choices[0].message.content.strip()
                
            elif provider == "ollama":
                import requests
                payload = {
                    "model": model_name,
                    "messages": [{"role": "user", "content": prompt}],
                    "stream": False
                }
                response = requests.post("http://localhost:11434/api/chat", json=payload)
                response.raise_for_status()
                return response.json().get("message", {}).get("content", "").strip()
                
            else:
                raise ValueError(f"Unknown LLM provider: {provider}")
                
        except Exception as e:
            logger.error(f"LLM call failed ({provider}): {e}")
            raise e

    def parse_intent(self, user_input: str) -> dict:
        """
        Parses user input using a single LLM call to extract intent parameters.
        Used for basic intent processing.
        
        Parameters:
            user_input (str): Transcribed raw command.
            
        Returns:
            dict: JSON intent dictionary.
        """
        if not user_input.strip():
            return {"action": "none", "parameters": {}}

        prompt = f"""
You are the Brain of an AI Agent named Jarvis Flow.
The user said: "{user_input}"

Extract the intent and return a JSON object with two keys:
1. 'action': A string (e.g., 'search', 'type', 'open_app', 'respond', 'none').
2. 'parameters': A dictionary of extracted parameters (e.g., {{'query': '...', 'app': '...'}}).

If it's just conversational, use action 'respond'.
Output ONLY valid JSON, nothing else.
"""
        
        try:
            response_text = self._call_llm(prompt)
            response_text = response_text.replace('```json', '').replace('```', '').strip()
            result = json.loads(response_text)
            return result
        except Exception as e:
            logger.error(f"Failed to parse intent: {e}")
            return {"action": "none", "parameters": {}}
            
    def apply_custom_dictionary(self, text: str) -> str:
        """
        Programmatically replaces original/typo words in the text
        with their corresponding corrected spelling from the custom dictionary mapping.
        
        Parameters:
            text (str): Formatted dictation text.
            
        Returns:
            str: Modified text with all dictionary replacements applied.
        """
        if not text or not self.config:
            return text
            
        dict_map = self.config.custom_dictionary
        if not dict_map:
            return text
            
        import re
        for orig, repl in dict_map.items():
            if not orig or not repl:
                continue
            # If the original word contains special characters (e.g. @ or .),
            # re.sub with word boundaries \b won't match. In those cases,
            # we do a case-insensitive literal replacement.
            if re.search(r'[^a-zA-Z0-9]', orig):
                pattern = re.compile(re.escape(orig), re.IGNORECASE)
                text = pattern.sub(repl, text)
            else:
                # Precise word-by-word replacement with boundaries
                pattern = re.compile(r'\b' + re.escape(orig) + r'\b', re.IGNORECASE)
                text = pattern.sub(repl, text)
                
        return text

    def format_dictation(self, raw_text: str) -> str:
        """
        Post-processes raw STT text into formatted prose or developers code using the LLM Brain.
        
        Parameters:
            raw_text (str): Transcribed dictation input.
            
        Returns:
            str: Post-processed cleaned string.
        """
        if not raw_text.strip():
            return raw_text
            
        mode = self.config.dictation_mode
        
        if mode == "Prose":
            base_prompt = self.config.dictation_prose_prompt
        elif mode == "Code / Developer":
            base_prompt = self.config.dictation_code_prompt
        elif mode == "Custom":
            base_prompt = self.config.dictation_custom_prompt
        else:
            base_prompt = self.config.dictation_prose_prompt
            
        prompt = base_prompt.replace("{raw_text}", raw_text)
            
        try:
            formatted = self._call_llm(prompt)
            formatted = self.apply_custom_dictionary(formatted)
            return formatted.strip()
        except Exception as e:
            logger.error(f"Failed to format dictation, returning raw: {e}")
            raw_text = self.apply_custom_dictionary(raw_text)
            return raw_text

    def visual_fallback_click(self, target: str):
        """
        Takes a screenshot, sends it to Gemini to locate target application coordinates,
        and translates coordinates to screen pixels for clicking.
        
        Parameters:
            target (str): Name/description of button or icon.
            
        Returns:
            tuple: (x, y) coordinates if located, else None.
        """
        if not self.client:
            return None
            
        import pyautogui
        logger.info(f"Initiating visual fallback click for target: {target}")
        
        try:
            screenshot = pyautogui.screenshot()
        except Exception as e:
            logger.error(f"Failed to take screenshot: {e}")
            return None
            
        prompt = f"""
You are an OS automation agent. The user wants to click on the application or icon: "{target}".
Look at the provided screenshot. If you can see the icon or button for "{target}", return its normalized bounding box [ymin, xmin, ymax, xmax] where values are 0-1000.
Output ONLY valid JSON in this exact format:
{{"found": true, "box": [ymin, xmin, ymax, xmax]}}

If it is not visible anywhere on the screen, output:
{{"found": false, "box": null}}

Do not include markdown formatting or any other text.
"""
        try:
            model_name = self.config.llm_model if self.config else "gemini-3.1-flash-lite"
            response = self.client.models.generate_content(
                model=model_name,
                contents=[prompt, screenshot],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                ),
            )
            
            result_text = response.text.strip()
            if result_text.startswith("```json"):
                result_text = result_text[7:]
            elif result_text.startswith("```"):
                result_text = result_text[3:]
            if result_text.endswith("```"):
                result_text = result_text[:-3]
            
            data = json.loads(result_text.strip())
            logger.info(f"Visual Fallback result: {json.dumps(data)}")
            
            if data.get("found") and data.get("box"):
                box = data["box"]
                screen_w, screen_h = pyautogui.size()
                
                # Retrieve center coordinates (normalized 0-1000 space)
                center_y_norm = (box[0] + box[2]) / 2
                center_x_norm = (box[1] + box[3]) / 2
                
                # Convert normalized values to pixels
                click_x = int(center_x_norm * screen_w / 1000)
                click_y = int(center_y_norm * screen_h / 1000)
                
                return (click_x, click_y)
            return None
        except Exception as e:
            logger.error(f"Visual fallback execution failed: {e}")
            return None

    def start_correction_monitoring(self, pasted_text: str):
        """
        Starts a background thread to monitor user spelling corrections in the focused control.
        Called right after a smart dictation is pasted to the active application.
        
        Parameters:
            pasted_text (str): The exact text string pasted by Jarvis.
        """
        if not self.config or not self.config.auto_dictionary_learning:
            return
            
        logger.info(f"Starting correction monitoring for text: '{pasted_text}'")
        threading.Thread(
            target=self._correction_monitoring_loop,
            args=(pasted_text,),
            daemon=True
        ).start()

    def _correction_monitoring_loop(self, pasted_text: str):
        """
        Background polling thread using Windows UI Automation.
        Polls the focused edit field's text value every 1 second for 15 seconds.
        If focus shifts (detected via CompareElements) or the field is a password box, it terminates.
        
        Parameters:
            pasted_text (str): The initial text pasted into the control.
        """
        import time
        import comtypes
        
        # Initialize COM library for this thread
        try:
            comtypes.CoInitialize()
        except Exception as e:
            logger.error(f"Failed to initialize COM: {e}")
            return
            
        try:
            # Wait for clipboard paste action and text field focus to register
            time.sleep(0.5)
            
            initial_val, initial_el = self._get_focused_element_info()
            if initial_el is None:
                logger.info("No focused edit control for monitoring. Exiting loop.")
                return
                
            if initial_val is None:
                initial_val = ""
                
            # Get initial stable process and window handles for focus verification
            try:
                initial_hwnd = initial_el.CurrentNativeWindowHandle
                initial_pid = initial_el.CurrentProcessId
            except Exception as e:
                logger.warning(f"Could not read native window/process UIA metadata: {e}")
                initial_hwnd = 0
                initial_pid = 0
                
            logger.info(f"Monitoring UIA element. Initial text: '{initial_val}'")
            last_text = initial_val
            
            start_time = time.time()
            # Poll for edits up to 15 seconds
            while time.time() - start_time < 15.0:
                time.sleep(1.0)
                
                current_val, current_el = self._get_focused_element_info()
                if current_el is None:
                    logger.info("UIA monitoring: Lost focused control reference.")
                    break
                    
                if current_val is None:
                    current_val = ""
                    
                # 1. Primary check: Verify window and process focus stability
                try:
                    current_hwnd = current_el.CurrentNativeWindowHandle
                    current_pid = current_el.CurrentProcessId
                    
                    if initial_pid and current_pid != initial_pid:
                        logger.info("UIA monitoring: Process focus changed. Stopping loop.")
                        break
                    if initial_hwnd and current_hwnd != initial_hwnd:
                        logger.info("UIA monitoring: Window focus changed. Stopping loop.")
                        break
                except Exception as e:
                    # Ignore transient retrieval failures during rapid editing
                    logger.debug(f"Transient metadata check ignored: {e}")
                    
                # 2. Secondary check: CompareElements to verify if focus remains in same sub-field
                try:
                    class_name = current_el.CurrentClassName
                    # Scintilla controls and xterm textareas recreate their UIA proxies frequently on text edits.
                    # We rely purely on HWND for them to prevent false-positive focus loss.
                    if class_name and "scintilla" not in class_name.lower() and "xterm" not in class_name.lower():
                        import comtypes.client
                        try:
                            import comtypes.gen.UIAutomationClient as uia_client
                        except Exception:
                            tlb_path = os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "System32", "UIAutomationCore.dll")
                            comtypes.client.GetModule(tlb_path)
                            import comtypes.gen.UIAutomationClient as uia_client
                            
                        uia = comtypes.client.CreateObject(
                            comtypes.GUID("{ff48dba4-60ef-4201-aa87-54103eef594e}"),
                            interface=uia_client.IUIAutomation
                        )
                        is_same = uia.CompareElements(initial_el, current_el)
                        if not is_same:
                            logger.info("UIA monitoring: Focus changed to a different element. Stopping loop.")
                            break
                except Exception as e:
                    # Ignore element comparison COM errors due to transient element states during typings
                    logger.debug(f"CompareElements COM exception (element may be transient): {e}")
                    
                # If text changed, update last_text to capture the user's latest typing state
                if current_val != last_text:
                    logger.debug(f"UIA text updated: '{last_text}' -> '{current_val}'")
                    last_text = current_val
            
            # Monitoring session finished. Evaluate final stable text for corrections.
            if last_text and last_text != initial_val:
                logger.info(f"UIA monitoring session finished. Evaluating final text: '{last_text}' against initial: '{initial_val}'")
                corrections = self._detect_corrections(initial_val, last_text)
                for orig, corr in corrections:
                    if self.memory:
                        # Persist to dictionary settings file
                        success = self.memory.learn_correction(orig, corr)
                        if success:
                            # Play a success chime
                            sound_fx.play_sound("deactivation")
                            
                            # Show Dynamic Island notification with Undo
                            overlay = getattr(self.app_state, 'overlay', None) if self.app_state else None
                            if overlay:
                                def make_undo(o=orig):
                                    def undo():
                                        dict_map = self.config.custom_dictionary
                                        if o in dict_map:
                                            del dict_map[o]
                                            self.config.custom_dictionary = dict_map
                                            self.config.save()
                                            logger.info(f"Undid dictionary correction: '{o}'")
                                    return undo
                                overlay.show_learned(orig, corr, make_undo())
                            
                            if self.app_state:
                                self.app_state.status = f"Learned: {corr}"
                                # Reset UI status text back to Idle after 3 seconds
                                threading.Thread(
                                    target=self._reset_status_after_delay,
                                    args=(3.0,),
                                    daemon=True
                                ).start()
        except Exception as e:
            logger.error(f"Error in UIA correction monitoring loop: {e}")
        finally:
            comtypes.CoUninitialize()

    def _get_focused_element_info(self):
        """
        Uses IUIAutomation to retrieve the focused control.
        Helper to get the current focused UIA element and its text value if it is an edit field.
        """
        import os
        import comtypes.client
        
        try:
            import comtypes.gen.UIAutomationClient as uia_client
        except Exception:
            try:
                tlb_path = os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "System32", "UIAutomationCore.dll")
                comtypes.client.GetModule(tlb_path)
                import comtypes.gen.UIAutomationClient as uia_client
            except Exception as e:
                logger.error(f"Failed to load UIAutomationClient: {e}")
                return None, None
                
        try:
            # Instantiate the CUIAutomation COM object
            uia = comtypes.client.CreateObject(
                comtypes.GUID("{ff48dba4-60ef-4201-aa87-54103eef594e}"),
                interface=uia_client.IUIAutomation
            )
            element = uia.GetFocusedElement()
            if not element:
                logger.info("UIA: GetFocusedElement returned None.")
                return None, None
                
            control_type = element.CurrentControlType
            class_name = element.CurrentClassName
            name = element.CurrentName
            logger.info(f"UIA: Focused Element - Name='{name}', Class='{class_name}', ControlType={control_type}")
            
            # Only proceed if it is Edit (50004), Document (50030), or Pane (50033)
            if control_type not in (uia_client.UIA_EditControlTypeId, uia_client.UIA_DocumentControlTypeId, uia_client.UIA_PaneControlTypeId):
                logger.info(f"UIA: Element control type {control_type} is not Edit/Document/Pane. Skipping.")
                return None, None
                
            # Ignore password inputs
            if element.CurrentIsPassword:
                logger.debug("Focused element is a password field. Skipping.")
                return None, None
                
            # 1. Attempt reading value via ValuePattern
            try:
                pattern = element.GetCurrentPattern(uia_client.UIA_ValuePatternId)
                if pattern:
                    val_pattern = pattern.QueryInterface(uia_client.IUIAutomationValuePattern)
                    val = val_pattern.CurrentValue
                    if val is not None:
                        return val, element
            except Exception:
                pass
                
            # 2. Attempt reading value via TextPattern (common in browsers/VSCode)
            try:
                pattern = element.GetCurrentPattern(uia_client.UIA_TextPatternId)
                if pattern:
                    text_pattern = pattern.QueryInterface(uia_client.IUIAutomationTextPattern)
                    document_range = text_pattern.DocumentRange
                    txt = document_range.GetText(-1)
                    if txt is not None:
                        return txt, element
            except Exception:
                pass
                
            # 3. Fallback for custom controls like Scintilla (Notepad++) where text is exposed via the Name attribute
            try:
                if class_name and ("scintilla" in class_name.lower() or class_name == "Scintilla"):
                    name_val = element.CurrentName
                    if name_val is not None:
                        return name_val, element
            except Exception:
                pass
                
            return None, None
        except Exception as e:
            logger.debug(f"UIA element retrieval failed: {e}")
            return None, None

    def _detect_corrections(self, pasted_text: str, current_text: str):
        """
        Aligns words using SequenceMatcher to find single-word corrections.
        Ignores punctuation modifications, deletions, and sentence rewrites.
        
        Parameters:
            pasted_text (str): Original text injected.
            current_text (str): Current text retrieved from control.
            
        Returns:
            list: List of tuples representing (original_word, corrected_word).
        """
        import difflib
        import string
        
        p_words = pasted_text.split()
        c_words = current_text.split()
        
        # Clean boundary punctuation
        def clean_word(w):
            return w.strip(string.punctuation)
            
        p_words_clean = [clean_word(w) for w in p_words]
        c_words_clean = [clean_word(w) for w in c_words]
        
        matcher = difflib.SequenceMatcher(None, p_words_clean, c_words_clean)
        corrections = []
        
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            # Only track exact 1-to-1 replacements
            if tag == 'replace':
                if (i2 - i1 == 1) and (j2 - j1 == 1):
                    orig = p_words_clean[i1]
                    corr = c_words_clean[j1]
                    
                    # Ensure correction is valid, different, and not empty
                    if orig and corr and orig != corr:
                        corrections.append((orig, corr))
                        
        return corrections

    def _reset_status_after_delay(self, delay: float):
        """
        Resets GUI status back to Idle after a specific timeout.
        
        Parameters:
            delay (float): Wait duration in seconds.
        """
        import time
        time.sleep(delay)
        if self.app_state and self.app_state.status.startswith("Learned:"):
            self.app_state.status = "Idle"
