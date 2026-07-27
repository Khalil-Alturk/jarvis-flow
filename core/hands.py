"""
Smart Jarvis - Hands (OS Automation Engine)
-------------------------------------------
This module implements the OS automation operations of Jarvis. It interprets
structured intents from the Brain (LLM) and executes them using Windows APIs,
pywinauto, PyAutoGUI, or WebSocket commands sent to the active Chrome extension.
"""

import logging
import subprocess
import os
import webbrowser
import pywinauto
from pywinauto.keyboard import send_keys

logger = logging.getLogger(__name__)

class Hands:
    """
    Hands drives keyboard simulations, mouse movement, window state controls,
    and coordinates actions with the browser helper bridge.
    """
    
    def __init__(self, timer_manager=None):
        """
        Initializes the Hands automation controller.
        
        Parameters:
            timer_manager (TimerManager): Optional timer manager for background timers/alarms.
        """
        self.timer_manager = timer_manager
        logger.info("Hands initialized. Ready for OS automation.")

    def execute_intent(self, intent: dict) -> bool:
        """
        Interprets a JSON intent dictionary and dispatches it to specific OS automation methods.
        
        Parameters:
            intent (dict): The target actions/parameters (e.g. {'action': 'media_control', 'command': 'pause'}).
            
        Returns:
            bool: True if the operation succeeded/handled natively, False otherwise.
        """
        # Ensure COM is initialized for the current thread for pywinauto's UIA backend
        try:
            import pythoncom
            pythoncom.CoInitialize()
        except Exception:
            pass
            
        logger.info(f"Executing intent: {intent}")
        action = intent.get("action")
        
        # Route actions to the WebSocket Chrome helper extension
        if action == "browser_extension":
            from core.server import send_browser_action
            send_browser_action(intent)
            return True
            
        # Timers and Alarms
        if action in ["timer", "alarm"]:
            return self._handle_timer(intent)
            
        # Native media key commands
        if action == "media_control":
            return self._handle_media_control(intent)
        # Launching desktop/web apps
        elif action == "open_app":
            return self._handle_open_app(intent)
        # Minimize, maximize, close window operations
        elif action == "system_control":
            return self._handle_system_control(intent)
        else:
            logger.warning(f"Unknown intent action: {action}")
            return False

    def _handle_timer(self, intent: dict) -> bool:
        """
        Handles timer and alarm actions by invoking the native Windows Clock application
        (ms-clock:timer or ms-clock:alarm) and tracking background expiry alerts for state awareness.
        """
        action = intent.get("action")
        command = intent.get("command", "start").lower()
        target = intent.get("target", "")
        is_alarm = (action == "alarm" or command == "alarm")
        
        # 1. Launch native Windows Clock / Alarms app protocol
        protocol = "ms-clock:alarm" if is_alarm else "ms-clock:timer"
        try:
            logger.info(f"Opening native Windows Clock app via protocol URI: {protocol}")
            os.system(f"start {protocol}")
        except Exception as win_err:
            logger.warning(f"Failed to launch native Windows Clock app: {win_err}")

        # 2. Track background status in timer_manager so Jarvis stays aware of timers
        if self.timer_manager:
            if command in ["start", "set", "create", "alarm"]:
                try:
                    duration = float(intent.get("duration", 0))
                    if duration > 0:
                        self.timer_manager.start_timer(duration=duration, label=target, is_alarm=is_alarm)
                except Exception as e:
                    logger.error(f"Failed to start background timer tracking: {e}")
            elif command in ["cancel", "stop", "delete"]:
                self.timer_manager.cancel_timer(target)
            elif command in ["list", "show", "check"]:
                self.timer_manager.list_timers()

        return True
            
    def _handle_media_control(self, intent: dict) -> bool:
        """
        Sends system-level media keys (play, pause, next, volume adjustments) using Win32 API.
        
        Parameters:
            intent (dict): Contains the volume/playback command value.
            
        Returns:
            bool: True if command is supported and sent, False otherwise.
        """
        command = intent.get('command', '').lower()
        target = intent.get('target', '').lower()
        logger.info(f"Simulating media control for {target}: {command}")
        
        import ctypes
        KEYEVENTF_EXTENDEDKEY = 0x0001
        KEYEVENTF_KEYUP = 0x0002
        
        # Windows virtual key codes for system media events
        VK_MEDIA_PLAY_PAUSE = 0xB3
        VK_MEDIA_NEXT_TRACK = 0xB0
        VK_MEDIA_PREV_TRACK = 0xB1
        VK_VOLUME_UP = 0xAF
        VK_VOLUME_DOWN = 0xAE
        VK_VOLUME_MUTE = 0xAD
        
        key_map = {
            "pause": VK_MEDIA_PLAY_PAUSE,
            "play": VK_MEDIA_PLAY_PAUSE,
            "toggle": VK_MEDIA_PLAY_PAUSE,
            "next": VK_MEDIA_NEXT_TRACK,
            "previous": VK_MEDIA_PREV_TRACK,
            "volume up": VK_VOLUME_UP,
            "louder": VK_VOLUME_UP,
            "volume down": VK_VOLUME_DOWN,
            "quieter": VK_VOLUME_DOWN,
            "mute": VK_VOLUME_MUTE,
        }
        
        vk = key_map.get(command)
        if vk:
            # Simulate key down and key up via Win32 user32.keybd_event
            ctypes.windll.user32.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY, 0)
            ctypes.windll.user32.keybd_event(vk, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)
            return True
        else:
            logger.warning(f"Unsupported media command: {command}")
            return False

    def _handle_system_control(self, intent: dict) -> bool:
        """
        Controls window states (minimize, maximize, close) using pywinauto Desktop wrappers.
        
        Parameters:
            intent (dict): Target window keyword and state commands.
            
        Returns:
            bool: True if target window is found and command is successfully issued, False otherwise.
        """
        target = intent.get('target', '').lower()
        command = intent.get('command', '').lower()
        
        if not target:
            return False
        
        try:
            from pywinauto import Desktop
            # Retrieve active desktop windows using UIA backend
            windows = Desktop(backend="uia").windows()
            
            for w in windows:
                title = w.window_text().lower()
                if not title:
                    continue
                if target in title:
                    logger.info(f"System control: '{command}' on window '{title}'")
                    if command == "minimize":
                        w.minimize()
                    elif command == "maximize":
                        w.maximize()
                    elif command == "close":
                        w.close()
                    else:
                        logger.warning(f"Unknown system command: {command}")
                        return False
                    return True
            
            logger.warning(f"No window found matching title: {target}")
            return False
        except Exception as e:
            logger.error(f"System control operation failed: {e}")
            return False

    def _focus_active_window(self, target: str) -> bool:
        """
        Searches active windows using pywinauto, bringing the matching one to the front if found.
        
        Parameters:
            target (str): Substring search key matching the window title.
            
        Returns:
            bool: True if window found and focused, False otherwise.
        """
        try:
            from pywinauto import Desktop
            logger.info(f"Checking for active window matching: {target}")
            
            windows = Desktop(backend="uia").windows()
            for w in windows:
                title = w.window_text().lower()
                # Ignore system background layers
                if not title or title in ["program manager", "settings"]:
                    continue
                    
                if target in title:
                    logger.info(f"Found active window: '{title}'. Bringing to foreground.")
                    try:
                        w.set_focus()
                        return True
                    except Exception as focus_err:
                        logger.warning(f"Failed to focus window '{title}': {focus_err}")
            
            logger.info(f"No active window found for: {target}")
            return False
        except Exception as e:
            logger.error(f"Error locating/focusing active windows: {e}")
            return False

    def _handle_open_app(self, intent: dict) -> bool:
        """
        Launches desktop apps or navigates browsers to specific URLs.
        
        Parameters:
            intent (dict): Target application identifier and path commands.
            
        Returns:
            bool: True if launched or navigated successfully, False otherwise.
        """
        target = intent.get('target', '').lower()
        command = intent.get('command', '').lower()
        if not target:
            return False
        
        # 0. Smart URL navigation routing
        if command.startswith('http://') or command.startswith('https://') or '.com' in command or '.org' in command:
            url = command if command.startswith('http') else f'https://{command}'
            
            # If the target browser window is already open, navigate in place via WebSocket
            if self._focus_active_window(target):
                from core.server import send_browser_action
                logger.info(f"Navigating browser via extension socket: {url}")
                send_browser_action({
                    "action": "browser_extension",
                    "command": f"window.location.href = '{url}';"
                })
                return True
            
            # Otherwise, boot up browser program with URL directly
            logger.info(f"Launching browser with URL: {url}")
            import webbrowser
            webbrowser.open(url)
            return True
            
        # 1. Bring window to front if application is already running
        if self._focus_active_window(target):
            return True
            
        # 2. Native execution fallback
        logger.info(f"Opening application natively: {target}")
        if "calc" in target:
            subprocess.Popen("calc.exe")
            return True
        elif "notepad" in target:
            subprocess.Popen("notepad.exe")
            return True
        elif "chrome" in target:
            os.system("start chrome")
            return True
        elif "brave" in target:
            os.system("start brave")
            return True
        elif "edge" in target:
            os.system("start msedge")
            return True
        elif "clock" in target or "timer" in target or "alarm" in target:
            os.system("start ms-clock:")
            return True
        else:
            logger.warning(f"No native launching instructions for app: {target}")
            return False

    def click_at(self, x: int, y: int, double_click: bool = True):
        """
        Moves the mouse cursor to specific coordinates and clicks. Used by Gemini visual fallbacks.
        
        Parameters:
            x (int): Horizontal pixel coordinate.
            y (int): Vertical pixel coordinate.
            double_click (bool): True to simulate double click, False for single click.
        """
        import pyautogui
        logger.info(f"Moving cursor to ({x}, {y}) (Double Click: {double_click})")
        pyautogui.moveTo(x, y, duration=0.5)
        if double_click:
            pyautogui.doubleClick()
        else:
            pyautogui.click()
