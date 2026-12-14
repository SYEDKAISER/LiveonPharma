@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo Python 3 was not found on this laptop.
    echo Please install Python 3 from https://www.python.org/downloads/
    echo Make sure to check "Add python.exe to PATH" during installation.
    pause
    exit /b 1
)

python -c "import pymupdf" >nul 2>nul
if errorlevel 1 (
    echo Installing required PDF library (pymupdf)...
    python -m pip install -r "%~dp0requirements.txt"
    if errorlevel 1 (
        echo Failed to install pymupdf. Please check your internet connection and try again.
        pause
        exit /b 1
    )
)

start "" pythonw "%~dp0Launch_Windows_App.pyw"
