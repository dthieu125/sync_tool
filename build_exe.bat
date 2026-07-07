@echo off
setlocal
cd /d "%~dp0"

echo Building RemoteDataSync.exe...

python --version >nul 2>&1
if errorlevel 1 (
    echo Python was not found. Please install Python 3.10+ and try again.
    exit /b 1
)

python -m pip install --upgrade pyinstaller
if errorlevel 1 (
    echo Failed to install or update PyInstaller.
    exit /b 1
)

python -m PyInstaller ^
    --noconfirm ^
    --clean ^
    --onefile ^
    --windowed ^
    --name RemoteDataSync ^
    sync_gui.py

if errorlevel 1 (
    echo Build failed.
    exit /b 1
)

echo.
echo Build complete: dist\RemoteDataSync.exe
endlocal
