@echo off
chcp 936 >nul
title CasePilot 停止器
cd /d "%~dp0"

echo 正在停止 CasePilot 服务（端口 8600）...
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":8600" ^| findstr "LISTENING"') do taskkill /f /pid %%p >nul 2>&1

curl -s --max-time 2 http://127.0.0.1:8600/api/health >nul 2>&1
if %errorlevel%==0 (
    echo [警告] 服务还在响应，请手动关掉那个最小化的服务窗口。
) else (
    echo [完成] 服务已停止。
)
ping -n 3 127.0.0.1 >nul
