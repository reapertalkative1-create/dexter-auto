@echo off
cd /d "%~dp0"
where pythonw >nul 2>&1
if errorlevel 1 (
  echo Can cai Python 3.10+ kem Tcl/Tk.
  pause
  exit /b 1
)
start "" pythonw "%~dp0monitor\agent_gui.py"
