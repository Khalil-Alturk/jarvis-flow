@echo off
setlocal
cd /d "%~dp0"
title Smart Jarvis - Setup

echo ===================================================================
echo                   SMART JARVIS - SETUP (WINDOWS)
echo ===================================================================
echo.

:: ---- Python -----------------------------------------------------------
where python >nul 2>nul
if errorlevel 1 goto no_python

python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if errorlevel 1 goto old_python

echo [*] Python found:
python --version
echo.

:: ---- Step 1: dependencies ----------------------------------------------
echo [*] Step 1/4: Installing dependencies from requirements.txt
python -m pip install --upgrade pip
if errorlevel 1 echo [WARN] Could not upgrade pip. Continuing with the installed version.
python -m pip install -r requirements.txt
if errorlevel 1 goto pip_failed
echo [OK] Dependencies installed.
echo.

:: ---- Step 2: optional executable ----------------------------------------
echo [*] Step 2/4: Standalone executable
echo     [1] Build dist\SmartJarvis\SmartJarvis.exe (recommended for everyday use)
echo     [2] Skip and run with Python instead
set "build_choice="
set /p "build_choice=Select 1 or 2 (default 2): "
if "%build_choice%"=="1" call :build_exe
echo.

:: ---- Step 3: shortcuts and sign-in startup -------------------------------
echo [*] Step 3/4: Desktop and Start Menu shortcuts
set "startup_choice="
set /p "startup_choice=Start Smart Jarvis when you sign in to Windows? (Y/N, default N): "
set "startup_arg=--no-startup"
if /i "%startup_choice%"=="Y" set "startup_arg=--startup"
python installer\setup_windows.py %startup_arg%
if errorlevel 1 echo [WARN] Shortcut or startup setup reported a problem. See the messages above.
echo.

:: ---- Step 4: health check ----------------------------------------------
echo [*] Step 4/4: Health check
echo     Checks your Gemini API key, the models, the microphone and the browser extension.
set "diag_choice="
set /p "diag_choice=Run the diagnostics now? (Y/N, default Y): "
if /i not "%diag_choice%"=="N" call :diagnose
echo.

echo ===================================================================
echo  Setup finished.
echo  Next: add your Gemini API key in Settings (or config\.env as GEMINI_API_KEY=...).
echo  Browser control: in Chrome open chrome://extensions, turn on Developer mode,
echo  click Load unpacked and choose the "extension" folder in this project.
echo ===================================================================
echo.
set "run_now="
set /p "run_now=Launch Smart Jarvis now? (Y/N, default Y): "
if /i not "%run_now%"=="N" call :launch

echo.
pause
endlocal
exit /b 0


:: ---- Helpers -------------------------------------------------------------

:build_exe
echo [*] Building the executable. This takes a few minutes...
python -m pip install "pyinstaller>=6.0"
if errorlevel 1 (
    echo [WARN] Could not install PyInstaller. Skipping the build; Python will be used instead.
    goto :eof
)
python build_exe.py
if errorlevel 1 echo [WARN] The build failed. Python will be used instead. Check the messages above.
goto :eof

:diagnose
python main.py --diagnose
if errorlevel 1 echo [WARN] Some required checks failed. Fix them, then run: python main.py --diagnose
goto :eof

:launch
if exist "dist\SmartJarvis\SmartJarvis.exe" (
    start "" "dist\SmartJarvis\SmartJarvis.exe"
) else (
    start "" pythonw main.py
)
goto :eof

:no_python
echo [ERROR] Python was not found on PATH.
echo Install Python 3.10 or newer from https://www.python.org/downloads/
echo and tick "Add python.exe to PATH" during installation.
goto fail

:old_python
echo [ERROR] Python 3.10 or newer is required. Found:
python --version
goto fail

:pip_failed
echo [ERROR] Installing requirements.txt failed. Check your internet connection and the messages above.
goto fail

:fail
echo.
pause
endlocal
exit /b 1
