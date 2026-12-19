@echo off
cd /d "%~dp0"
if not exist "DexterLogin.exe" if not exist "login\DEXTER-SESSION.html" node scripts\local-manager.mjs
if exist "DexterLogin.exe" (
 start /wait "" "DexterLogin.exe" --install
 exit /b
)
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
"%V%\Scripts\python.exe" -I login\launcher.py --install
if not errorlevel 1 exit /b 0
:fail
echo Check Python 3.10+ with Tk and network.
pause
exit /b 1
