"""
Smart Jarvis - Audio Devices Utility
-------------------------------------
Enumerates available hardware microphone input devices on Windows.
Prefers the MME host API so each physical microphone appears once
(Windows lists every device under several host APIs).
"""

import logging
import sounddevice as sd

logger = logging.getLogger(__name__)

DEFAULT_DEVICE_LABEL = "Default (System Standard)"

# Ignore patterns for non-microphone virtual/driver endpoints
IGNORE_PREFIXES = (
    "Microsoft Sound Mapper",
    "Primary Sound Capture",
    "PC Speaker",
    "Stereo Mix",
    "Input ()",
    "Input (",
    "@",
)

def _clean_device_name(name: str) -> str:
    """
    Strips raw driver codes and cleans up hardware microphone labels.
    """
    clean = name.strip()
    if clean.startswith("@"):
        return ""
    clean = clean.replace("(2- ", "(").replace("  ", " ")
    return clean

def get_input_devices() -> list[str]:
    """
    Returns a clean, deduplicated list of human-readable microphone input device labels.
    Prefers MME host API for 100% PyAudio and SoundDevice cross-compatibility.
    """
    devices = [DEFAULT_DEVICE_LABEL]
    try:
        raw_devices = sd.query_devices()
        host_apis = sd.query_hostapis()
        
        # Find MME host API (Host API 0) or DirectSound for universal PyAudio compatibility
        mme_idx = None
        dsound_idx = None
        wasapi_idx = None
        
        for i, api in enumerate(host_apis):
            api_name = api.get("name", "").upper()
            if "MME" in api_name:
                mme_idx = i
            elif "DIRECTSOUND" in api_name:
                dsound_idx = i
            elif "WASAPI" in api_name:
                wasapi_idx = i
                
        preferred_api = mme_idx if mme_idx is not None else (dsound_idx if dsound_idx is not None else wasapi_idx)

        clean_map = {}  # clean_name -> device_index
        
        for idx, dev in enumerate(raw_devices):
            max_in = dev.get("max_input_channels", 0)
            raw_name = dev.get("name", "").strip()
            host_api = dev.get("hostapi")
            
            if max_in <= 0 or not raw_name:
                continue
                
            # Filter virtual mappers and kernel driver endpoints
            if any(raw_name.startswith(p) for p in IGNORE_PREFIXES):
                continue
                
            # Filter host API duplicates (prefer MME for PyAudio/SoundDevice universal support)
            if preferred_api is not None and host_api != preferred_api:
                continue
                
            clean_name = _clean_device_name(raw_name)
            if clean_name and clean_name not in clean_map:
                clean_map[clean_name] = idx

        # Fallback if preferred API filtering returned no results
        if not clean_map:
            for idx, dev in enumerate(raw_devices):
                max_in = dev.get("max_input_channels", 0)
                raw_name = dev.get("name", "").strip()
                if max_in > 0 and raw_name and not any(raw_name.startswith(p) for p in IGNORE_PREFIXES):
                    clean_name = _clean_device_name(raw_name)
                    if clean_name and clean_name not in clean_map:
                        clean_map[clean_name] = idx

        for name, idx in clean_map.items():
            devices.append(f"{name} (Device {idx})")

    except Exception as e:
        logger.error(f"Failed to query audio input devices: {e}")
        
    return devices

def get_device_index(device_label: str) -> int | None:
    """
    Resolves a device label string to an integer sounddevice / PyAudio device index.
    Returns None if default or device not found.
    """
    if not device_label or device_label == DEFAULT_DEVICE_LABEL or "Default" in device_label:
        return None
        
    try:
        if "(Device " in device_label:
            idx_str = device_label.split("(Device ")[-1].rstrip(")")
            if idx_str.isdigit():
                return int(idx_str)
                
        device_list = sd.query_devices()
        target_name = device_label.lower()
        for idx, dev in enumerate(device_list):
            max_in = dev.get("max_input_channels", 0)
            name = dev.get("name", "").strip().lower()
            if max_in > 0 and (name in target_name or target_name in name):
                return idx
    except Exception as e:
        logger.error(f"Error resolving device index for '{device_label}': {e}")
        
    return None
