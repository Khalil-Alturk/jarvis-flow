"""
Smart Jarvis - Windows shortcuts and startup configuration
----------------------------------------------------------
    python installer/setup_windows.py                  Desktop and Start Menu shortcuts
    python installer/setup_windows.py --startup        ...and start Smart Jarvis when you sign in
    python installer/setup_windows.py --no-startup     remove the sign-in entry
    python installer/setup_windows.py --no-desktop --no-startmenu

Targets the built executable (dist\\SmartJarvis\\SmartJarvis.exe) when it exists,
otherwise runs the source tree with pythonw.exe main.py. Sign-in startup uses the
per-user Run key HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run, value name
"SmartJarvis". No administrator rights are needed.

Exit code: 0 on success, 1 if a shortcut or the registry update failed.
"""

import argparse
import logging
import os
import sys

APP_NAME = "Smart Jarvis"
SHORTCUT_NAME = "Smart Jarvis.lnk"
DESCRIPTION = "Smart Jarvis voice assistant and dictation"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "SmartJarvis"
# Names used by Jarvis Flow (the previous product). Removed so old entries don't
# keep pointing at executables that no longer exist.
LEGACY_RUN_VALUE = "JarvisFlow"
LEGACY_SHORTCUT = "Jarvis Flow.lnk"

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE_PATH = os.path.join(PROJECT_DIR, "dist", "SmartJarvis", "SmartJarvis.exe")
MAIN_PY = os.path.join(PROJECT_DIR, "main.py")

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger("setup_windows")


def special_folder(name: str, fallback: str) -> str:
    """Asks Windows for a known folder (handles OneDrive-redirected Desktops)."""
    try:
        import win32com.client

        return win32com.client.Dispatch("WScript.Shell").SpecialFolders(name)
    except Exception:
        return fallback


def resolve_target() -> tuple[str, str, str]:
    """Returns (target, arguments, working_dir) for shortcuts. Prefers the built executable."""
    if os.path.isfile(EXE_PATH):
        logger.info(f"Using built executable: {EXE_PATH}")
        return EXE_PATH, "", os.path.dirname(EXE_PATH)
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.isfile(pythonw):
        pythonw = sys.executable
    logger.info(f"No built executable found; using {pythonw} {MAIN_PY}")
    return pythonw, f'"{MAIN_PY}"', PROJECT_DIR


def create_shortcut(lnk_path: str, target: str, arguments: str, working_dir: str) -> bool:
    try:
        import win32com.client

        os.makedirs(os.path.dirname(lnk_path), exist_ok=True)
        shortcut = win32com.client.Dispatch("WScript.Shell").CreateShortcut(lnk_path)
        shortcut.TargetPath = target
        shortcut.Arguments = arguments
        shortcut.WorkingDirectory = working_dir
        shortcut.Description = DESCRIPTION
        shortcut.Save()
        logger.info(f"Created shortcut: {lnk_path}")
        return True
    except Exception as e:
        logger.error(f"Could not create shortcut {lnk_path}: {e}")
        return False


def remove_file(path: str) -> None:
    if os.path.isfile(path):
        try:
            os.remove(path)
            logger.info(f"Removed old shortcut: {path}")
        except OSError as e:
            logger.warning(f"Could not remove {path}: {e}")


def configure_startup(enabled: bool, launch_command: str) -> bool:
    """Adds or removes the sign-in entry. Also removes the old Jarvis Flow entry."""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            try:
                winreg.DeleteValue(key, LEGACY_RUN_VALUE)
                logger.info("Removed the old Jarvis Flow startup entry.")
            except FileNotFoundError:
                pass
            if enabled:
                winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, launch_command)
                logger.info(f"Smart Jarvis will start at sign-in: {launch_command}")
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE)
                    logger.info("Removed Smart Jarvis from startup.")
                except FileNotFoundError:
                    pass
        return True
    except Exception as e:
        logger.error(f"Could not update the Windows startup entry: {e}")
        return False


def setup(startup: bool | None, desktop: bool, start_menu: bool) -> bool:
    """`startup` is True/False to change the sign-in entry, or None to leave it alone."""
    target, arguments, working_dir = resolve_target()
    ok = True
    removed_legacy = False

    if desktop:
        desktop_dir = special_folder("Desktop", os.path.join(os.environ.get("USERPROFILE", ""), "Desktop"))
        legacy = os.path.join(desktop_dir, LEGACY_SHORTCUT)
        if os.path.isfile(legacy):
            remove_file(legacy)
            removed_legacy = True
        ok &= create_shortcut(os.path.join(desktop_dir, SHORTCUT_NAME), target, arguments, working_dir)

    if start_menu:
        programs_dir = special_folder("Programs", os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs"))
        legacy = os.path.join(programs_dir, LEGACY_SHORTCUT)
        if os.path.isfile(legacy):
            remove_file(legacy)
            removed_legacy = True
        ok &= create_shortcut(os.path.join(programs_dir, SHORTCUT_NAME), target, arguments, working_dir)

    if startup is not None:
        launch_command = f'"{target}"' + (f" {arguments}" if arguments else "")
        ok &= configure_startup(startup, launch_command)

    print("\n" + "=" * 60)
    print(f"{APP_NAME} - Windows integration")
    print(f"Launch target : {target} {arguments}".rstrip())
    print(f"Working folder: {working_dir}")
    print(f"Start at sign-in: {'ON' if startup else 'OFF' if startup is False else 'unchanged'}")
    if removed_legacy:
        print("Removed old 'Jarvis Flow' shortcuts.")
    print("=" * 60 + "\n")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description="Create Smart Jarvis shortcuts and configure sign-in startup")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--startup", action="store_true", help="start Smart Jarvis when you sign in to Windows")
    group.add_argument("--no-startup", action="store_true", help="remove the sign-in entry")
    parser.add_argument("--no-desktop", action="store_true", help="skip the Desktop shortcut")
    parser.add_argument("--no-startmenu", action="store_true", help="skip the Start Menu shortcut")
    args = parser.parse_args()

    if sys.platform != "win32":
        logger.error("This script only runs on Windows.")
        return 1
    try:
        import win32com.client  # noqa: F401
    except ImportError:
        logger.error("pywin32 is missing. Run: python -m pip install -r requirements.txt")
        return 1

    startup = True if args.startup else False if args.no_startup else None
    ok = setup(startup, desktop=not args.no_desktop, start_menu=not args.no_startmenu)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
