"""
Smart Jarvis - Mouth (Text-to-Speech Engine)
--------------------------------------------
This module wraps python's `pyttsx3` library to provide local text-to-speech
synthesizing capabilities. To prevent multi-threading COM conflicts, speaking calls
are guarded using a thread lock and initialize COM on demand.
"""

import logging
import pyttsx3
import threading

logger = logging.getLogger(__name__)

class Mouth:
    """
    Mouth manages output voice feedback for Jarvis.
    Synchronizes calls using a threading.Lock to avoid speech overlapping.
    """
    
    def __init__(self):
        """
        Initializes the Mouth TTS instance.
        """
        logger.info("Mouth initialized. Ready to speak.")
        self.lock = threading.Lock()

    def speak(self, text: str):
        """
        Speaks the given text aloud synchronously.
        Initializes the TTS engine per call and wraps in CoInitialize/CoUninitialize
        to ensure compatibility when invoked from secondary background threads.
        
        Parameters:
            text (str): The text message to speak aloud.
        """
        if not text:
            return
            
        logger.info(f"Speaking: {text}")
        with self.lock:
            try:
                import pythoncom
                # Initialize COM for the current thread
                pythoncom.CoInitialize()
                
                # Initialize local pyttsx3 engine
                engine = pyttsx3.init()
                
                # Configure voice characteristics
                engine.setProperty('rate', 180)  # Moderate, natural reading speed
                
                # Synthesize and play audio
                engine.say(text)
                engine.runAndWait()
                
                # Free COM ref immediately
                del engine
            except Exception as e:
                logger.error(f"Text-to-Speech conversion failed: {e}")
            finally:
                try:
                    # Safely release COM
                    pythoncom.CoUninitialize()
                except:
                    pass
