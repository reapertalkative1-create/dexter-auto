@echo off
setlocal
cd /d "%~dp0"
if exist "..\BAT-DAU.txt" if exist "..\DEXTER.exe" (
 start "" "%~dp0..\DEXTER.exe"
 exit /b 0
)
for %%F in ("DEXTER.exe" "..\windows\DEXTER.exe") do (
 if exist "%%~F" (
  start "" "%%~fF"
  exit /b 0
 )
)
call INSTALL-LOGIN.cmd
if errorlevel 1 exit /b 1
start "" "%LOCALAPPDATA%\DexterLogin\venv\Scripts\pythonw.exe" -I "%LOCALAPPDATA%\DexterLogin\launcher.py"
