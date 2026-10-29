"""
Smart Jarvis - Windows executable builder (PyInstaller)
-------------------------------------------------------
    python build_exe.py              one-folder build (recommended): dist\\SmartJarvis\\SmartJarvis.exe
    python build_exe.py --onefile    single-file build: dist\\SmartJarvis.exe
    python build_exe.py --debug      keep a console window for troubleshooting

What goes where:
- Bundled inside the build: sound effects, openWakeWord models, CustomTkinter
  themes, and the Python packages.
- Copied next to the executable: config/ (example and scenario files), plugins/
  and extension/. The app resolves these relative to its own folder at runtime,
  and the browser extension has to be loaded from a real folder.

Secrets are never bundled: config/settings.yaml and config/.env are excluded.
Enter the API key in Settings after the first launch, or place config/.env next
to the executable.

Rebuilding replaces dist\\SmartJarvis, so keep your settings file somewhere else.

Exit code: 0 on success, 1 on failure.
"""

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys

APP_NAME = "SmartJarvis"
PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))

# Config files the app reads or references. settings.yaml and .env are deliberately absent.
CONFIG_FILES = ["scenarios.json", "snippets.json", "settings.yaml.example"]

# Folders the app or the user needs as real folders next to the executable.
SIDE_DIRS = ["plugins", "extension"]

# Data bundled into the build as (source folder, folder name inside the bundle).
# core/sound_fx.py finds these relative to its own module file.
BUNDLED_DIRS = ["jarviss sound effects"]

# Packages that are no longer used by the app. Excluding them keeps the build small and
# stops PyInstaller from following their dependencies by accident.
EXCLUDED_MODULES = [
    "torch", "torchaudio", "torchvision", "tensorflow", "keras",
    "faster_whisper", "ctranslate2", "whisper", "openai",
    "speech_recognition", "pyaudio", "mem0", "gladia",
]

# Whole packages collected with their non-Python data (DLLs, models, themes).
COLLECT_ALL = ["customtkinter", "sounddevice"]
# openWakeWord ships its onnx models (melspectrogram, embedding, silero_vad, hey_jarvis)
# inside the package. Only the data is needed, so this does not pull in its training extras.
COLLECT_DATA = ["openwakeword"]
COLLECT_SUBMODULES = ["comtypes", "google.genai"]

# Modules that are imported dynamically or only from Windows-specific code paths.
HIDDEN_IMPORTS = [
    "pywintypes", "pythoncom", "win32api", "win32event", "winerror", "win32gui", "win32con",
    "win32com.client",
    "pynput.keyboard._win32", "pynput.mouse._win32",
    "scipy.signal",
    "pyperclip", "pyautogui", "yaml", "dotenv", "websockets",
]


def _prepare_uia_bindings() -> bool:
    """
    core/learning.py imports comtypes.gen.UIAutomationClient, which comtypes normally
    generates on first use. Generating it here, at build time, makes the module exist so
    PyInstaller can bundle it. Returns False (and the build continues) if this fails.
    """
    try:
        import comtypes.client

        dll = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "UIAutomationCore.dll")
        comtypes.client.GetModule(dll)
        import comtypes.gen.UIAutomationClient  # noqa: F401
        return True
    except Exception as e:
        print(f"Warning: could not generate UI Automation bindings ({e}).")
        print("         Dictation correction learning may be unavailable in the built app.")
        return False


def build_command(onefile: bool, debug: bool, extra_hidden_imports: list[str]) -> list[str]:
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--name", APP_NAME,
        "--noconfirm",
        "--clean",
        "--onefile" if onefile else "--onedir",
        "--console" if debug else "--windowed",
    ]
    for module in EXCLUDED_MODULES:
        cmd += ["--exclude-module", module]
    for package in COLLECT_ALL:
        cmd += ["--collect-all", package]
    for package in COLLECT_DATA:
        cmd += ["--collect-data", package]
    for package in COLLECT_SUBMODULES:
        cmd += ["--collect-submodules", package]
    for folder in BUNDLED_DIRS:
        # PyInstaller separates source and destination with os.pathsep (';' on Windows).
        cmd += ["--add-data", f"{os.path.join(PROJECT_DIR, folder)}{os.pathsep}{folder}"]
    for module in HIDDEN_IMPORTS + extra_hidden_imports:
        cmd += ["--hidden-import", module]
    cmd.append(os.path.join(PROJECT_DIR, "main.py"))
    return cmd


def copy_runtime_files(app_dir: str) -> None:
    config_dir = os.path.join(app_dir, "config")
    os.makedirs(config_dir, exist_ok=True)
    for name in CONFIG_FILES:
        src = os.path.join(PROJECT_DIR, "config", name)
        if os.path.isfile(src):
            shutil.copy2(src, config_dir)
        else:
            print(f"Warning: {src} not found; skipped.")
    for name in SIDE_DIRS:
        src = os.path.join(PROJECT_DIR, name)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(app_dir, name), dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def build(onefile: bool = False, debug: bool = False) -> str | None:
    print("=" * 65)
    print("SMART JARVIS - WINDOWS EXECUTABLE BUILDER")
    print("=" * 65)

    if importlib.util.find_spec("PyInstaller") is None:
        print("PyInstaller is not installed. Run: python -m pip install -r requirements-dev.txt")
        return None

    uia_ready = _prepare_uia_bindings()
    cmd = build_command(onefile, debug, ["comtypes.gen.UIAutomationClient"] if uia_ready else [])

    print(f"Mode   : {'single file (--onefile)' if onefile else 'folder (--onedir)'}")
    print(f"Window : {'console (--debug)' if debug else 'windowed (no console)'}")
    print("\nRunning PyInstaller (this takes a few minutes)...\n")

    result = subprocess.run(cmd, cwd=PROJECT_DIR)
    if result.returncode != 0:
        print(f"\nBuild failed with exit code {result.returncode}. See the output above.")
        return None

    dist_dir = os.path.join(PROJECT_DIR, "dist")
    if onefile:
        app_dir = dist_dir
        exe_path = os.path.join(dist_dir, f"{APP_NAME}.exe")
    else:
        app_dir = os.path.join(dist_dir, APP_NAME)
        exe_path = os.path.join(app_dir, f"{APP_NAME}.exe")

    copy_runtime_files(app_dir)

    print("\n" + "=" * 65)
    print("BUILD COMPLETE")
    print(f"Executable : {exe_path}")
    print("Enter your Gemini API key in Settings on first launch (it is not bundled).")
    print("=" * 65)
    return exe_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the Smart Jarvis Windows executable")
    parser.add_argument("--onefile", action="store_true", help="build a single .exe instead of a folder")
    parser.add_argument("--debug", action="store_true", help="keep the console window for troubleshooting")
    args = parser.parse_args()
    return 0 if build(onefile=args.onefile, debug=args.debug) else 1


if __name__ == "__main__":
    sys.exit(main())
