@echo off
setlocal
cd /d "%~dp0"
title Smart Jarvis - Build

echo ===================================================
echo Smart Jarvis - Windows executable build
echo ===================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python was not found on PATH.
    goto :fail
)

python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python 3.10 or newer is required. Found:
    python --version
    goto :fail
)

python -m PyInstaller --version >nul 2>nul
if errorlevel 1 (
    echo [*] PyInstaller is not installed. Installing requirements-dev.txt...
    python -m pip install -r requirements-dev.txt
    if errorlevel 1 (
        echo [ERROR] Installing requirements-dev.txt failed.
        goto :fail
    )
)

echo [*] Building (this takes a few minutes)...
echo.
python build_exe.py %*
if errorlevel 1 (
    echo.
    echo [ERROR] Build failed. Check the output above.
    goto :fail
)

echo.
echo [OK] Build finished. The Executable path is shown above.
echo      For the default folder build, zip the whole dist\SmartJarvis folder to share it.
echo.
pause
endlocal
exit /b 0

:fail
echo.
pause
endlocal
exit /b 1
