@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
 python -I login\launcher.py --install
) else (
 py -3 -I login\launcher.py --install
)
if errorlevel 1 echo Install Python 3.10+ with Tk and Edge or Chrome.
pause
