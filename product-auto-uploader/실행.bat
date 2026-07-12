@echo off
setlocal
cd /d "%~dp0"
title Product Auto Uploader

REM uv installs here; make it findable even right after a fresh install.
set "PATH=%USERPROFILE%\.local\bin;%PATH%"

where uv >nul 2>&1
if errorlevel 1 (
    echo [setup] Installing uv package manager...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    where uv >nul 2>&1
    if errorlevel 1 (
        echo [ERROR] uv install failed. Check your internet connection and retry.
        pause
        exit /b 1
    )
)

echo [update] Fetching latest version...
pushd "%~dp0.."
git pull origin main
popd

echo [setup] Syncing packages...
uv sync
if errorlevel 1 (
    echo [ERROR] uv sync failed.
    pause
    exit /b 1
)

echo [setup] Ensuring Chromium browser...
uv run playwright install chromium

uv run python -m app.main
if errorlevel 1 (
    echo.
    echo Program exited with an error.
    pause
)
endlocal
