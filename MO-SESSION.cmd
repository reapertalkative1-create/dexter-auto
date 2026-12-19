@echo off
setlocal
cd /d "%~dp0"
if exist "DexterLogin.exe" (
 if not exist "%LOCALAPPDATA%\DexterLogin\DexterLogin.exe" goto install
 fc /b "DexterLogin.exe" "%LOCALAPPDATA%\DexterLogin\DexterLogin.exe" >nul
 if errorlevel 1 goto install
 reg query "HKCU\Software\Classes\dexter-login\shell\open\command" /ve | findstr /i "DexterLogin.exe" >nul
 if not errorlevel 1 goto open
)
:install
call INSTALL-LOGIN.cmd
if errorlevel 1 goto fail
:open
if exist "DexterLogin.exe" (
 start "" "DexterLogin.exe"
) else (
 start "" "%LOCALAPPDATA%\DexterLogin\venv\Scripts\pythonw.exe" -I "%LOCALAPPDATA%\DexterLogin\launcher.py"
)
exit /b
:fail
echo Close any previous DEXTER Backend and retry.
pause
exit /b 1
