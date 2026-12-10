@echo off
chcp 936 >nul
title CasePilot 启动器
cd /d "%~dp0"

rem 服务已在跑就直接开浏览器（防止手滑双击两次）
curl -s --max-time 3 http://127.0.0.1:8600/api/health >nul 2>&1
if %errorlevel%==0 (
    echo [信息] CasePilot 已经在运行，直接打开浏览器。
    start "" http://127.0.0.1:8600
    ping -n 3 127.0.0.1 >nul
    exit /b 0
)

echo [1/3] 正在启动 CasePilot 服务（窗口最小化，关掉该窗口=停止服务）...
start "CasePilot服务-关我即停" /min "D:/code work/python/venv/Scripts/python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8600

echo [2/3] 等待服务就绪（约 5-8 秒）...
set /a tries=0
:waitloop
ping -n 2 127.0.0.1 >nul
curl -s --max-time 2 http://127.0.0.1:8600/api/health >nul 2>&1
if %errorlevel%==0 goto ready
set /a tries+=1
if %tries% geq 15 goto failed
goto waitloop

:ready
echo [3/3] 服务就绪，打开浏览器。
start "" http://127.0.0.1:8600
echo.
echo ============================================
echo   CasePilot 已启动  http://127.0.0.1:8600
echo   停止服务：双击「停止CasePilot.bat」
echo   或直接关掉那个最小化的服务窗口
echo ============================================
ping -n 4 127.0.0.1 >nul
exit /b 0

:failed
echo [失败] 服务 15 秒内没起来。请看 server.err.log 排查。
start "" notepad server.err.log
pause
exit /b 1
