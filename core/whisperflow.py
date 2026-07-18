"""
Smart Jarvis - WhisperFlow (Dictation Engine)
--------------------------------------------
This module implements the continuous keyboard hotkey recorder ("Wispr Flow" clone).
By holding `Ctrl + Alt`, the user starts audio recording.
On key release, recording stops, the file is transcribed,
optionally edited by the LLM Brain, pasted into the active application window,
and UIA correction monitoring is triggered.
"""

import logging
import threading
import queue
import wave
import time
import numpy as np
import soundfile as sf
from datetime import datetime
from core import cursor_fx
from core import sound_fx
from pynput import keyboard
import pyperclip
import pyautogui

logger = logging.getLogger(__name__)

class WhisperFlow:
    """
    WhisperFlow listens to Ctrl+Alt hotkey presses, manages standard sounddevice inputs,
    and runs the post-processing transcription/paste pipeline.
    """
    
    def __init__(self, app_state=None, config=None, whisper_engine=None, brain=None):
        """
        Initializes the WhisperFlow engine and registers the global hotkey keyboard listener.
        
        Parameters:
            app_state (AppState): Global status manager.
            config (Config): Configuration settings loader.
            whisper_engine (WhisperEngine): Speech-to-Text driver.
            brain (Brain): Brain parsing helper.
        """
        self.app_state = app_state
        self.config = config
        self.whisper_engine = whisper_engine
        self.brain = brain
        self.is_recording = False
        self.ctrl_pressed = False
        self.alt_pressed = False
        
        # Audio recording buffers
        self.audio_queue = queue.Queue()
        self.samplerate = 16000

        # Register and start the global pynput keyboard listener thread
        self.listener = keyboard.Listener(on_press=self.on_press, on_release=self.on_release)
        self.listener.start()
        logger.info("WhisperFlow initialized. Hold Ctrl + Alt to dictate.")

    def on_press(self, key):
        """
        Captures key down events globally to track Alt and Ctrl modifications.
        
        Parameters:
            key (Key): The keyboard key pressed.
        """
        if key in (keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
            self.ctrl_pressed = True
        elif key in (keyboard.Key.alt_l, keyboard.Key.alt_r):
            self.alt_pressed = True

        # Start recording if Ctrl+Alt are held down
        if self.ctrl_pressed and self.alt_pressed and not self.is_recording:
            self.start_recording()

    def on_release(self, key):
        """
        Captures key up events to detect hotkey release.
        
        Parameters:
            key (Key): The keyboard key released.
        """
        if key in (keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
            self.ctrl_pressed = False
        elif key in (keyboard.Key.alt_l, keyboard.Key.alt_r):
            self.alt_pressed = False

        # Stop recording if either key in the hotkey combo is released
        if self.is_recording and not (self.ctrl_pressed and self.alt_pressed):
            self.stop_recording()

    def _audio_callback(self, indata, frames, time_info, status):
        """
        PyAudio/sounddevice stream callback function.
        Pushes captured PCM audio data chunks onto queue buffers.
        """
        if status:
            logger.warning(f"Audio status: {status}")
        self.audio_queue.put(indata.copy())

    def _handle_failure(self):
        """
        Plays the failure sound, sets the cursor to the failure cursor,
        waits briefly so the user sees/hears it, and then restores the cursor.
        """
        if self.app_state:
            self.app_state.status = "Failed"
        overlay = getattr(self.app_state, 'overlay', None) if self.app_state else None
        if overlay:
            overlay.show_failed()
        sound_fx.play_sound("failed")
        cursor_fx.set_cursor_failed()
        time.sleep(1.5)
        cursor_fx.restore_cursor()
        if self.app_state:
            self.app_state.status = "Idle"

    def start_recording(self):
        """
        Starts audio capture by opening a sounddevice InputStream.
        """
        try:
            import sounddevice as sd
            self.is_recording = True
            logger.info("WhisperFlow: Recording started...")
            if self.app_state:
                self.app_state.status = "Dictating..."
                
            # Play an activation sound to signal recording start
            sound_fx.play_sound("activation")
            cursor_fx.set_cursor_listening()
            overlay = getattr(self.app_state, 'overlay', None) if self.app_state else None
            if overlay:
                overlay.show_listening()
            
            # Clear old audio chunks
            while not self.audio_queue.empty():
                self.audio_queue.get()
                
            # Start stream
            self.stream = sd.InputStream(samplerate=self.samplerate, channels=1, callback=self._audio_callback)
            self.stream.start()
        except Exception as e:
            logger.error(f"Failed to start audio recording: {e}")
            self.is_recording = False
            threading.Thread(target=self._handle_failure, daemon=True).start()

    def stop_recording(self):
        """
        Halts audio capture, flushes streams, writes WAV files, and spawns
        a transcription pipeline worker thread.
        """
        self.is_recording = False
        logger.info("WhisperFlow: Recording stopped. Processing...")
        if self.app_state:
            self.app_state.status = "Transcribing..."
            
        # Play a deactivation sound
        sound_fx.play_sound("deactivation")
        cursor_fx.set_cursor_transcribing()
        overlay = getattr(self.app_state, 'overlay', None) if self.app_state else None
        if overlay:
            overlay.show_transcribing()
        
        try:
            if hasattr(self, 'stream') and self.stream:
                self.stream.stop()
                self.stream.close()
                
            # Read all audio chunks
            audio_data = []
            while not self.audio_queue.empty():
                audio_data.append(self.audio_queue.get())
                
            if audio_data:
                # Concatenate PCM arrays
                recording = np.concatenate(audio_data, axis=0)
                
                duration = len(recording) / self.samplerate
                if duration < 0.1:
                    logger.info(f"Recording too short ({duration:.2f}s). Ignoring to prevent API errors.")
                    cursor_fx.restore_cursor()
                    if overlay:
                        overlay.show_done()
                    if self.app_state:
                        self.app_state.status = "Idle"
                    return
                
                # Write to temp file
                import tempfile
                temp_file = tempfile.NamedTemporaryFile(suffix=".wav", delete=False).name
                sf.write(temp_file, recording, self.samplerate)
                
                # Transcribe in background thread to avoid locking GUI
                threading.Thread(target=self._transcribe_and_paste, args=(temp_file,)).start()
            else:
                logger.warning("No audio data was recorded.")
                threading.Thread(target=self._handle_failure, daemon=True).start()
                    
        except Exception as e:
            logger.error(f"Failed to process audio recording: {e}")
            threading.Thread(target=self._handle_failure, daemon=True).start()

    def _load_snippets(self) -> dict:
        """
        Loads snippets definitions from settings mapping.
        
        Returns:
            dict: Trigger word keys mapped to expansion strings.
        """
        import json
        import os
        snippets_path = "config/snippets.json"
        if os.path.exists(snippets_path):
            try:
                with open(snippets_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.error(f"Failed to load snippets mapping: {e}")
        return {}

    def _apply_snippets(self, text: str) -> str:
        """
        Replaces dictated text with mapped snippet expansions if exact match found.
        
        Parameters:
            text (str): Raw transcription.
            
        Returns:
            str: Expanded snippet value or original text.
        """
        snippets = self._load_snippets()
        text_lower = text.strip().lower()
        import string
        clean_text = text_lower.rstrip(string.punctuation)
        
        if clean_text in snippets:
            logger.info(f"Snippet matched: '{clean_text}'")
            return snippets[clean_text]
            
        return text

    def _transcribe_and_paste(self, filepath):
        """
        Sends the recording file to the Whisper Engine, performs snippet expansion,
        runs formatting LLM prompt, injects text, and starts correction monitoring.
        
        Parameters:
            filepath (str): Path to temporary audio WAV file.
        """
        success = False
        try:
            if not self.whisper_engine:
                logger.error("Whisper Engine not initialized.")
                return
                
            raw_text = self.whisper_engine.transcribe_file(filepath)
            logger.info(f"WhisperFlow raw transcript: '{raw_text}'")
            
            if not raw_text or not raw_text.strip():
                return

            # Filter out common Whisper model hallucinations on silence
            hallucinations = ["you", "you.", "thank you.", "thank you", "i.", "i", "yeah.", "yeah"]
            if raw_text.strip().lower() in hallucinations:
                logger.info(f"Filtered out likely silence hallucination: '{raw_text}'")
                return

            # 1. Evaluate voice expansions (snippets)
            text = self._apply_snippets(raw_text)
            
            # 2. Run LLM formatting if smart dictation is enabled (and not expanded via snippet)
            if self.config and self.config.smart_dictation_enabled and self.brain:
                if text == raw_text:
                    if self.app_state:
                        self.app_state.status = "Smart Formatting..."
                    logger.info("Applying LLM Smart Formatting...")
                    text = self.brain.format_dictation(text)
                    logger.info(f"WhisperFlow formatted text: '{text}'")
            
            if text:
                if self.app_state:
                    self.app_state.last_command = f"[Dictated]: {text}"
                
                # Copy formatted text to clipboard
                pyperclip.copy(text)
                
                # Simulate OS Paste key stroke
                time.sleep(0.15)
                # Dismiss any active Alt KeyTips menu activated by releasing the Ctrl+Alt hotkey,
                # targeting only Windows 11 Notepad to avoid side-effects on other apps.
                try:
                    import ctypes
                    hwnd = ctypes.windll.user32.GetForegroundWindow()
                    buf_len = 256
                    buf = ctypes.create_unicode_buffer(buf_len)
                    ctypes.windll.user32.GetClassNameW(hwnd, buf, buf_len)
                    if buf.value == "Notepad":
                        logger.info("Win32: Notepad window detected. Dismissing KeyTips menu.")
                        pyautogui.press('esc')
                        time.sleep(0.05)
                except Exception as e:
                    logger.debug(f"Failed to check foreground window class: {e}")
                pyautogui.hotkey('ctrl', 'v')
                
                # Trigger Windows UI Automation correction monitoring
                if self.config and self.config.auto_dictionary_learning and self.brain:
                    self.brain.start_correction_monitoring(text)
                
                success = True
                
        except Exception as e:
            logger.error(f"Failed to transcribe: {e}")
        finally:
            import os
            if os.path.exists(filepath):
                try:
                    os.remove(filepath)
                except:
                    pass
            
            if success:
                cursor_fx.restore_cursor()
                overlay = getattr(self.app_state, 'overlay', None) if self.app_state else None
                if overlay:
                    overlay.show_done()
                if self.app_state:
                    self.app_state.status = "Idle"
            else:
                self._handle_failure()

