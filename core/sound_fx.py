"""
Smart Jarvis - Sound Effects
----------------------------
This module provides a robust helper to asynchronously play .mp3 files on Windows
using the native mciSendString API without requiring third-party dependencies 
like pygame or external players.
"""

import ctypes
import os
import logging
import threading

logger = logging.getLogger(__name__)

# Cache of the absolute paths to the audio files
_AUDIO_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "jarviss sound effects"))

SOUNDS = {
    "activation": os.path.join(_AUDIO_DIR, "actiavtion .mp3"),
    "deactivation": os.path.join(_AUDIO_DIR, "deactivation.mp3"),
    "failed": os.path.join(_AUDIO_DIR, "failed to generate.mp3"),
}

def play_sound(sound_key: str):
    """
    Plays an MP3 sound file asynchronously.
    
    Parameters:
        sound_key (str): The key mapping to the target .mp3 file 
                         (e.g., 'activation', 'deactivation', 'failed').
    """
    filepath = SOUNDS.get(sound_key)
    if not filepath or not os.path.exists(filepath):
        logger.warning(f"Sound file not found for key: {sound_key} at {filepath}")
        return

    def _play():
        try:
            # We use an alias with the thread ID to avoid collisions if multiple sounds play rapidly
            alias = f"audio_{threading.get_ident()}"
            
            # Ensure any previous instance of this alias is closed
            ctypes.windll.winmm.mciSendStringW(f'close {alias}', None, 0, None)
            
            # Open the file
            open_cmd = f'open "{filepath}" type mpegvideo alias {alias}'
            res_open = ctypes.windll.winmm.mciSendStringW(open_cmd, None, 0, None)
            if res_open != 0:
                logger.error(f"Failed to open sound file: {filepath}")
                return
                
            # Play the file synchronously in this background thread
            ctypes.windll.winmm.mciSendStringW(f'play {alias} wait', None, 0, None)
            
            # Clean up the device handle
            ctypes.windll.winmm.mciSendStringW(f'close {alias}', None, 0, None)
        except Exception as e:
            logger.error(f"Exception playing sound {sound_key}: {e}")

    # Fire and forget in a background thread to prevent blocking the STT/Brain loops
    threading.Thread(target=_play, daemon=True).start()
