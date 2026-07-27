@echo off
echo ===================================================
echo Jarvis Flow Standalone EXE Builder
echo ===================================================
echo.

:: Check if PyInstaller is installed, if not install it
python -m pip show pyinstaller >nul 2>&1
if %errorlevel% neq 0 (
    echo PyInstaller is not installed. Installing it now...
    python -m pip install pyinstaller
    if %errorlevel% neq 0 (
        echo Failed to install PyInstaller. Please make sure Python is in your PATH.
        pause
        exit /b 1
    )
)

echo.
echo Building Standalone Executable (this may take a few minutes)...
echo.

:: Build the executable
:: --noconsole hides the command prompt window when the GUI is running.
:: We bundle the config, jarviss sound effects, gui, and core directories.
pyinstaller --noconsole --name="JarvisFlow" ^
    --add-data "config;config" ^
    --add-data "jarviss sound effects;jarviss sound effects" ^
    --add-data "gui;gui" ^
    --add-data "core;core" ^
    main.py

if %errorlevel% neq 0 (
    echo.
    echo Build FAILED! Please check the output logs above.
    pause
    exit /b 1
)

echo.
echo ===================================================
echo Build Successful!
echo ===================================================
echo The standalone app is located at: dist\JarvisFlow\
echo You can run it by opening: dist\JarvisFlow\JarvisFlow.exe
echo.
echo To distribute it, zip the entire 'dist\JarvisFlow' directory.
echo.
echo ===================================================
echo How to add this to your GitHub repository:
echo 1. Go to your GitHub page: https://github.com/Khalil-Alturk/jarvis-flow
echo 2. Click on "Releases" on the right sidebar.
echo 3. Click "Draft a new release".
echo 4. Name your version (e.g., v1.0.0) and write a title/description.
echo 5. Drag and drop the zipped 'dist\JarvisFlow.zip' into the "Attach binaries" box.
echo 6. Click "Publish release".
echo ===================================================
pause
