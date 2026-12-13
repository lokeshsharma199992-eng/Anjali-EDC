@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Please run install.bat first.
  pause
  exit /b 1
)
echo.
echo =====================================================
echo IDA Research EDC - PHONE PREVIEW MODE
echo =====================================================
echo Laptop browser: http://127.0.0.1:8000
echo To find the phone URL, read the active IPv4 address below and append :8000
ipconfig ^| findstr /R /C:"IPv4 Address"
echo.
echo DEMO ONLY: this uses unencrypted HTTP over your local network.
echo Use synthetic data only. Do NOT enter real patient information.
echo Press Ctrl+C to stop the server.
echo =====================================================
start "IDA Research EDC Browser" cmd /c "timeout /t 2 >nul & start http://127.0.0.1:8000"
.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
pause
