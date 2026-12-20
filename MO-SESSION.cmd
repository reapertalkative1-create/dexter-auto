@echo off
setlocal
cd /d "%~dp0"
for %%F in ("DEXTER.exe" "..\windows\DEXTER.exe") do (
 if exist "%%~F" (
  start "" "%%~fF"
  exit /b 0
 )
)
call INSTALL-LOGIN.cmd
if errorlevel 1 exit /b 1
start "" "%LOCALAPPDATA%\DexterLogin\venv\Scripts\pythonw.exe" -I "%LOCALAPPDATA%\DexterLogin\launcher.py"
