"""
Smart Jarvis - Audio Devices Unit Tests
---------------------------------------
Tests microphone device enumeration and index mapping functions.
"""

import unittest
from core.audio_devices import get_input_devices, get_device_index, DEFAULT_DEVICE_LABEL

class TestAudioDevices(unittest.TestCase):

    def test_get_input_devices(self):
        devices = get_input_devices()
        self.assertIsInstance(devices, list)
        self.assertTrue(len(devices) > 0)
        self.assertEqual(devices[0], DEFAULT_DEVICE_LABEL)

    def test_get_device_index_default(self):
        idx = get_device_index(DEFAULT_DEVICE_LABEL)
        self.assertIsNone(idx)
        idx_empty = get_device_index("")
        self.assertIsNone(idx_empty)

    def test_get_device_index_with_suffix(self):
        idx = get_device_index("Microphone (Realtek Audio) (Device 2)")
        self.assertEqual(idx, 2)

if __name__ == "__main__":
    unittest.main()
