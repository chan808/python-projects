@echo off
chcp 65001 >nul
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$n=-join([char[]](0xC0C1,0xD488,0x20,0xC815,0xBCF4,0x20,0xC218,0xC9D1)); $W=New-Object -ComObject WScript.Shell; $lnk=Join-Path ([Environment]::GetFolderPath('Desktop')) ($n+'.lnk'); $S=$W.CreateShortcut($lnk); $S.TargetPath='%~dp0'+([char]0xC2E4+[char]0xD589)+'.bat'; $S.WorkingDirectory='%~dp0'; $S.IconLocation=($env:SystemRoot+'\System32\imageres.dll,171'); $S.Description='Product Info Crawler'; $S.Save(); Write-Host ('Shortcut created: '+$lnk)"
echo.
pause
