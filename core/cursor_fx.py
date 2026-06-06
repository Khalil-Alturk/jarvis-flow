"""
Smart Jarvis - Cursor Effects (UI Automation)
---------------------------------------------
This module provides safe wrappers around Windows ctypes APIs to modify the 
system-wide mouse cursor dynamically, offering visual feedback when Jarvis
is listening or processing data.
"""

import ctypes
from ctypes.wintypes import HANDLE, BOOL
import logging
import os

logger = logging.getLogger(__name__)

# Configure Win32 signatures for 64-bit Windows compatibility
try:
    ctypes.windll.user32.LoadCursorW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    ctypes.windll.user32.LoadCursorW.restype = HANDLE

    ctypes.windll.user32.LoadCursorFromFileW.argtypes = [ctypes.c_wchar_p]
    ctypes.windll.user32.LoadCursorFromFileW.restype = HANDLE

    ctypes.windll.user32.CopyIcon.argtypes = [HANDLE]
    ctypes.windll.user32.CopyIcon.restype = HANDLE

    ctypes.windll.user32.SetSystemCursor.argtypes = [HANDLE, ctypes.c_uint]
    ctypes.windll.user32.SetSystemCursor.restype = BOOL

    ctypes.windll.user32.SystemParametersInfoW.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
    ctypes.windll.user32.SystemParametersInfoW.restype = BOOL
except Exception as e:
    logger.warning(f"Failed to set Windows cursor API signatures: {e}")

# Windows User32 Constants
IDC_ARROW = 32512       # Standard arrow
IDC_IBEAM = 32513       # Text insertion cursor (I-beam)
IDC_HAND = 32649        # Hand cursor (links)
IDC_WAIT = 32514        # Hourglass / Full Spinner
IDC_APPSTARTING = 32650 # Standard arrow and small hourglass / Spinner
IDC_NO = 32648          # Slashed circle / Unavailable (used for failure)
SPI_SETCURSORS = 0x0057 # SystemParametersInfo flag to reload system cursors

# Custom cursors directory
CURSORS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "config", "cursors"))

def _get_custom_cursor_path(name: str) -> str or None:
    """
    Checks if a custom .ani or .cur file exists for the given state name.
    
    Parameters:
        name (str): The cursor name (e.g. 'listening', 'transcribing', 'failed').
        
    Returns:
        str or None: Path to the cursor file, or None if not found.
    """
    if not os.path.exists(CURSORS_DIR):
        return None
    for ext in [".ani", ".cur"]:
        path = os.path.join(CURSORS_DIR, f"{name}{ext}")
        if os.path.exists(path):
            return os.path.abspath(path)
    return None

def _set_system_cursor(cursor_id_or_file):
    """
    Safely copies a built-in or custom file cursor and sets it as the system-wide
    default arrow, text I-beam, and hand cursors.
    
    Parameters:
        cursor_id_or_file (int or str): Predefined cursor ID, or absolute file path to .cur/.ani
    """
    try:
        h_cursor = None
        if isinstance(cursor_id_or_file, str):
            # Load custom cursor file (.ani or .cur)
            h_cursor = ctypes.windll.user32.LoadCursorFromFileW(cursor_id_or_file)
            if not h_cursor:
                logger.error(f"Failed to load custom cursor from file: {cursor_id_or_file}")
                return
        else:
            # Load built-in system cursor
            # None denotes loading a predefined system cursor
            h_cursor = ctypes.windll.user32.LoadCursorW(None, cursor_id_or_file)
            if not h_cursor:
                logger.error(f"Failed to load built-in cursor ID: {cursor_id_or_file}")
                return
                
        # Target cursor slots to replace for complete coverage (Arrow, Text Input, Links)
        slots = [IDC_ARROW, IDC_IBEAM, IDC_HAND]
        
        for slot in slots:
            # We MUST create a copy of the cursor for each slot.
            # SetSystemCursor destroys the handle passed to it.
            h_cursor_copy = ctypes.windll.user32.CopyIcon(h_cursor)
            if h_cursor_copy:
                success = ctypes.windll.user32.SetSystemCursor(h_cursor_copy, slot)
                if not success:
                    logger.error(f"SetSystemCursor failed for slot: {slot}")
            else:
                logger.error(f"CopyIcon failed for slot: {slot}")
                
    except Exception as e:
        logger.error(f"Exception while setting system cursor: {e}")

def set_cursor_listening():
    """
    Changes the system cursor (arrow, I-beam, hand) to the listening animation.
    Checks for custom 'listening.ani' or 'listening.cur' first.
    """
    custom_path = _get_custom_cursor_path("listening")
    if custom_path:
        logger.debug(f"Setting system cursor to custom listening file: {custom_path}")
        _set_system_cursor(custom_path)
    else:
        logger.debug("Setting system cursor to: LISTENING (IDC_APPSTARTING)")
        _set_system_cursor(IDC_APPSTARTING)

def set_cursor_transcribing():
    """
    Changes the system cursor (arrow, I-beam, hand) to the transcribing/processing animation.
    Checks for custom 'transcribing.ani'/.cur or 'processing.ani'/.cur first.
    """
    custom_path = _get_custom_cursor_path("transcribing") or _get_custom_cursor_path("processing")
    if custom_path:
        logger.debug(f"Setting system cursor to custom transcribing file: {custom_path}")
        _set_system_cursor(custom_path)
    else:
        logger.debug("Setting system cursor to: TRANSCRIBING (IDC_WAIT)")
        _set_system_cursor(IDC_WAIT)

def set_cursor_failed():
    """
    Changes the system cursor (arrow, I-beam, hand) to the failure animation.
    Checks for custom 'failed.ani'/.cur or 'failure.ani'/.cur first.
    """
    custom_path = _get_custom_cursor_path("failed") or _get_custom_cursor_path("failure")
    if custom_path:
        logger.debug(f"Setting system cursor to custom failed file: {custom_path}")
        _set_system_cursor(custom_path)
    else:
        logger.debug("Setting system cursor to: FAILED (IDC_NO)")
        _set_system_cursor(IDC_NO)

def restore_cursor():
    """
    Forces Windows to safely reload all standard cursors from the registry,
    completely reverting any SetSystemCursor changes.
    """
    try:
        logger.debug("Restoring system cursor to DEFAULT.")
        # SPI_SETCURSORS triggers a system-wide reload of the default cursor scheme
        ctypes.windll.user32.SystemParametersInfoW(SPI_SETCURSORS, 0, None, 0)
    except Exception as e:
        logger.error(f"Exception while restoring system cursor: {e}")
