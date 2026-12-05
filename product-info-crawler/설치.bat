@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Product Info Crawler - Setup
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
where uv >nul 2>&1
if errorlevel 1 (
    echo Installing uv package manager...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    where uv >nul 2>&1
    if errorlevel 1 (
        echo [ERROR] uv installation did not complete.
        pause
        exit /b 1
    )
)
uv sync --locked --managed-python --python 3.11.15
if errorlevel 1 (
    echo [ERROR] uv sync failed. Check your internet connection.
    pause
    exit /b 1
)
echo Setup complete. Run 실행.bat to start.
pause
endlocal
