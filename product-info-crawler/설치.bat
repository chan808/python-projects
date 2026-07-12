@echo off
setlocal
cd /d "%~dp0"
title Product Info Crawler - Setup
set "PATH=%USERPROFILE%\.local\bin;%PATH%"

where uv >nul 2>&1
if errorlevel 1 (
    echo [1/2] Installing uv package manager...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    set "PATH=%USERPROFILE%\.local\bin;%PATH%"
)

echo [2/2] Installing packages... may take a few minutes.
uv sync
if errorlevel 1 (
    echo [ERROR] uv sync failed. Check your internet connection.
    pause
    exit /b 1
)

echo.
echo Setup complete. Run the Korean-named launcher .bat to start,
echo or the desktop-shortcut .bat to create a desktop icon.
echo.
pause
endlocal
