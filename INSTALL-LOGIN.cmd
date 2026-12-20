@echo off
cd /d "%~dp0"
set "V=%LOCALAPPDATA%\DexterLogin\venv"
where py >nul 2>nul
if errorlevel 1 (
 python -m venv "%V%"
) else (
 py -3 -m venv "%V%"
)
if errorlevel 1 goto fail
"%V%\Scripts\python.exe" -m pip install -r login\requirements.txt
if errorlevel 1 goto fail
exit /b 0
:fail
echo Check Python 3.10+ and network access.
pause
exit /b 1
