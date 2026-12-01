@echo off
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
if not exist .venv (%PY% -m venv .venv || goto :err)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip >nul
pip install -r requirements.txt || goto :err
if not exist .env copy .env.example .env >nul
start "" http://localhost:5001
python ezoptions_robinhood.py
goto :eof
:err
echo Setup failed. Install Python 3.10+ from python.org (check "Add to PATH") and rerun.
pause
