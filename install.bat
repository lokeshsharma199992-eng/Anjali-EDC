@echo off
setlocal
cd /d "%~dp0"
echo ============================================
echo IDA Research EDC - Windows setup
echo ============================================
where py >nul 2>nul
if errorlevel 1 (
  echo Python launcher not found. Install Python 3.11 or newer from https://www.python.org/downloads/ and enable Add Python to PATH.
  pause
  exit /b 1
)
if not exist .venv\Scripts\python.exe py -3 -m venv .venv
if errorlevel 1 goto :fail
.venv\Scripts\python.exe -m pip install --upgrade pip
if errorlevel 1 goto :fail
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto :fail
echo.
echo Setup complete. Run start.bat to open the website.
pause
exit /b 0
:fail
echo Installation failed. Check your internet connection, Python installation and device security policy.
pause
exit /b 1
