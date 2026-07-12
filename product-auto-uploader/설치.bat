@echo off
setlocal
cd /d "%~dp0"
title Product Auto Uploader - Setup
echo ===== Product Auto Uploader Setup =====
echo.
set "PATH=%USERPROFILE%\.local\bin;%PATH%"

where uv >nul 2>&1
if errorlevel 1 (
    echo [1/3] Installing uv package manager...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    set "PATH=%USERPROFILE%\.local\bin;%PATH%"
)

echo [2/3] Installing packages...
uv sync
if errorlevel 1 (
    echo [ERROR] uv sync failed.
    pause
    exit /b 1
)

echo [3/3] Installing Chromium browser (first time only)...
uv run playwright install chromium

echo.
echo Setup complete. Run the Korean-named launcher .bat to start,
echo or the desktop-shortcut .bat to create a desktop icon.
echo.
pause
endlocal
