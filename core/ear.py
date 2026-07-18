"""
Smart Jarvis - Ear (Wake Word & Command Listener)
-------------------------------------------------
This module handles continuous audio listening for the wake word ('hey_jarvis')
using OpenWakeWord (ONNX model). Once detected, it records speech from the microphone
using the `speech_recognition` package and passes the command to the Brain.
"""

import logging
import time
import winsound
import speech_recognition as sr
import pyaudio
import numpy as np
from openwakeword.model import Model
from openwakeword.utils import download_models
from core import cursor_fx
from core import sound_fx

logger = logging.getLogger(__name__)

class Ear:
    """
    Ear manages a continuous audio input stream listening for wake words.
    When triggered, it halts wake word evaluation, records a phrase command,
    sends it to the Whisper Engine for transcription, and invokes the Brain's command processor.
    """
    
    def __init__(self, brain, app_state=None, config=None, whisper_engine=None):
        """
        Initializes the Ear listener module, downloads and loads wake word models.
        
        Parameters:
            brain (Brain): System parsing engine to send intents to.
            app_state (AppState): Thread-safe app state manager.
            config (Config): Settings manager.
            whisper_engine (WhisperEngine): Speech-to-Text engine.
        """
        self.brain = brain
        self.app_state = app_state
        self.config = config
        self.whisper_engine = whisper_engine
        
        self.wakeword_model = self.config.wake_word if self.config else "hey_jarvis"
        logger.info(f"Initializing OpenWakeWord with model: {self.wakeword_model}")
        
        # Download models if not present on disk
        logger.info("Downloading ONNX models via openwakeword (this may take a moment on first run)...")
        try:
            download_models(model_names=[self.wakeword_model])
        except Exception as e:
            logger.error(f"Failed to download OpenWakeWord models: {e}")
        
        # Load ONNX models for wake word classification
        try:
            self.oww_model = Model(wakeword_models=[self.wakeword_model], inference_framework="onnx")
        except Exception as e:
            logger.error(f"Failed to load OpenWakeWord model: {e}")
            self.oww_model = None

        # SpeechRecognizer setup
        self.recognizer = sr.Recognizer()
        
        # Audio stream settings (16kHz, mono, 16-bit PCM for OpenWakeWord)
        self.FORMAT = pyaudio.paInt16
        self.CHANNELS = 1
        self.RATE = 16000
        self.CHUNK = 1280
        self.audio = pyaudio.PyAudio()
        
        logger.info("Ear initialized. Ready to listen for wake words.")

    def start_listening(self):
        """
        Runs the infinite listening loop.
        Captures audio chunks, feeds them to the OpenWakeWord classifier,
        and triggers command speech recognition upon a threshold match.
        """
        if not self.oww_model:
            logger.error("Wake word model not loaded. Exiting listen loop.")
            return

        logger.info("Started listening loop...")
        
        # Open continuous PyAudio input stream
        stream = self.audio.open(
            format=self.FORMAT,
            channels=self.CHANNELS,
            rate=self.RATE,
            input=True,
            frames_per_buffer=self.CHUNK
        )
        
        try:
            while True:
                # Respect global GUI pause commands or config toggle
                if (self.app_state and self.app_state.is_paused) or (self.config and not self.config.ear_enabled):
                    if self.app_state:
                        self.app_state.status = "Paused"
                    time.sleep(0.5)
                    continue
                    
                if self.app_state and self.app_state.status == "Idle":
                    self.app_state.status = "Listening for wake word"

                # Read audio block
                data = stream.read(self.CHUNK, exception_on_overflow=False)
                # Convert bytes to numpy 16-bit int array
                audio_data = np.frombuffer(data, dtype=np.int16)
                
                # Predict probability
                prediction = self.oww_model.predict(audio_data)
                max_score = max(prediction.values()) if prediction else 0.0
                
                # Trigger action on positive classification
                if max_score > 0.5:
                    logger.info(f"Wake word detected! Score: {max_score}")
                    
                    # Play activation sound to notify user we are listening
                    sound_fx.play_sound("activation")
                    
                    # Stop continuous stream to use microphone for speech recognition
                    stream.stop_stream()
                    
                    # Run a follow-up conversation loop
                    got_command = True
                    while got_command:
                        got_command = self._listen_and_transcribe()
                        if got_command:
                            # Soft chime denoting follow-up capability
                            sound_fx.play_sound("activation")
                    
                    # Play deactivation sound when exiting conversation mode
                    sound_fx.play_sound("deactivation")
                    logger.info("Conversation ended. Returning to wake word mode.")
                    
                    # Reset model internally to clear past buffers
                    self.oww_model.reset()
                    stream.start_stream()
                    
        except KeyboardInterrupt:
            logger.info("Stopping listening loop.")
        finally:
            stream.stop_stream()
            stream.close()

    def _listen_and_transcribe(self) -> bool:
        """
        Halts wake word listening to record and transcribe user speech.
        
        Returns:
            bool: True if a voice command was successfully parsed, False otherwise.
        """
        logger.info("Listening for command...")
        if self.app_state:
            self.app_state.status = "Listening for command"
            
        try:
            cursor_fx.set_cursor_listening()
            
            # Capture speech from default microphone
            with sr.Microphone() as source:
                self.recognizer.adjust_for_ambient_noise(source, duration=0.5)
                logger.info("Speak now!")
                audio = self.recognizer.listen(source, timeout=5, phrase_time_limit=10)
                
            logger.info("Transcribing audio...")
            cursor_fx.set_cursor_transcribing()
            
            if self.whisper_engine:
                # Convert captured audio bytes to WAV data and transcribe
                wav_data = audio.get_wav_data(convert_rate=16000, convert_width=2)
                text = self.whisper_engine.transcribe_audio_data(wav_data, sample_rate=16000)
            else:
                logger.error("No Whisper Engine available.")
                return False
                
            logger.info(f"Transcribed command: {text}")
            
            # Restore cursor immediately after transcribing before Brain execution
            cursor_fx.restore_cursor()
            
            if text and text.strip():
                # Pass command to Brain thread for execution
                self.brain.process_command(text)
                return True
            return False
            
        except sr.WaitTimeoutError:
            logger.info("No speech detected within timeout limit. Returning to wake mode.")
            return False
        except sr.UnknownValueError:
            logger.warning("Whisper engine was unable to extract text from speech.")
            return False
        except Exception as e:
            logger.error(f"Error during audio command transcription: {e}")
            return False
        finally:
            # Safety fallback to ensure the cursor is always restored on timeouts/errors
            cursor_fx.restore_cursor()
