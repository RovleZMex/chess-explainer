@echo off
title Chess Explainer
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo First run: setting up...
  python -m venv .venv || goto :fail
)
.venv\Scripts\python -c "import chess" 2>nul || .venv\Scripts\python -m pip install -q -r requirements.txt || goto :fail
.venv\Scripts\python install_engine.py || goto :fail
.venv\Scripts\python -m chessx.server
if errorlevel 1 goto :fail
exit /b 0
:fail
echo.
echo Something went wrong. See the message above.
pause
exit /b 1
