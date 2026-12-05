@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Product Info Crawler
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
where uv >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Setup is incomplete. Run 설치.bat first.
    pause
    exit /b 1
)
uv sync --locked --managed-python --python 3.11.15
if errorlevel 1 (
    echo [ERROR] uv sync failed.
    pause
    exit /b 1
)
uv run --managed-python --python 3.11.15 streamlit run main.py
pause
endlocal
