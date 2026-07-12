@echo off
setlocal
cd /d "%~dp0"
title Product Info Crawler

REM uv install location on PATH (findable right after a fresh install)
set "PATH=%USERPROFILE%\.local\bin;%PATH%"

where uv >nul 2>&1
if errorlevel 1 (
    echo [setup] Installing uv package manager...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    set "PATH=%USERPROFILE%\.local\bin;%PATH%"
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

echo [setup] Syncing packages... first run may take a few minutes.
uv sync
if errorlevel 1 (
    echo [ERROR] uv sync failed.
    pause
    exit /b 1
)

echo Launching. A browser window will open automatically.
uv run streamlit run main.py

echo Program exited.
pause
endlocal
