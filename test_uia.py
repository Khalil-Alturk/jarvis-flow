import time
import sys

try:
    import comtypes.client
    print("comtypes is available")
except ImportError:
    print("comtypes is not available")

try:
    import pywinauto
    print("pywinauto is available")
except ImportError:
    print("pywinauto is not available")
