@echo off
chcp 936 >nul
title CasePilot Launcher
cd /d "%~dp0"

rem Stop here and open the browser if the service is already running
curl -s --max-time 3 http://127.0.0.1:8600/api/health >nul 2>&1
if %errorlevel%==0 (
    echo [Info] CasePilot is already running, opening browser...
    start "" http://127.0.0.1:8600
    ping -n 3 127.0.0.1 >nul
    exit /b 0
)

if not exist ".env.local" (
    echo [Error] .env.local not found. Copy .env.example to .env.local and fill in your API key first.
    pause
    exit /b 1
)

echo [1/3] Starting CasePilot service (minimized window; closing it stops the service)...
start "CasePilot-service" /min python -m uvicorn app.main:app --host 127.0.0.1 --port 8600

echo [2/3] Waiting for service ready...
set /a tries=0
:waitloop
ping -n 2 127.0.0.1 >nul
curl -s --max-time 2 http://127.0.0.1:8600/api/health >nul 2>&1
if %errorlevel%==0 goto ready
set /a tries+=1
if %tries% geq 15 goto failed
goto waitloop

:ready
echo [3/3] Ready, opening browser.
start "" http://127.0.0.1:8600
echo.
echo ============================================
echo   CasePilot started  http://127.0.0.1:8600
echo   Stop: run ֹͣCasePilot.bat or close the
echo   minimized service window
echo ============================================
ping -n 4 127.0.0.1 >nul
exit /b 0

:failed
echo [Failed] Service did not start within 15s. Check server.err.log.
start "" notepad server.err.log
pause
exit /b 1
