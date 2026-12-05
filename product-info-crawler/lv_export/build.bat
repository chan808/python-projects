@echo off
setlocal
cd /d "%~dp0.."
set "PATH=%USERPROFILE%\.local\bin;%PATH%"
where uv >nul 2>&1
if errorlevel 1 (
    echo Building from source requires uv. For normal use, open the distributed LV-Excel.exe.
    exit /b 1
)
set "builder=build\lv-export-env\Scripts\python.exe"
if not exist "%builder%" (
    uv venv --cache-dir build\lv-uv-cache --python 3.11 build\lv-export-env
    if errorlevel 1 exit /b 1
)
uv pip install --cache-dir build\lv-uv-cache --python "%builder%" -r lv_export\requirements.txt
if errorlevel 1 exit /b 1
"%builder%" -m PyInstaller --noconfirm --onefile --windowed --name LV-Excel --paths . --specpath build --workpath build\pyinstaller --distpath dist lv_export\app.py
exit /b %errorlevel%
