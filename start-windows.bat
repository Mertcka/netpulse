@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    py -3.12 -m venv .venv
    if errorlevel 1 goto :error
)
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto :error
echo.
echo Open http://127.0.0.1:8000 in your browser.
echo Stop the server with Ctrl+C.
.venv\Scripts\python.exe -m uvicorn netpulse.main:app --host 127.0.0.1 --port 8000
goto :end
:error
echo Setup failed. Please install Python 3.12 and try again.
:end
pause
