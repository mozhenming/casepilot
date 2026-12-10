@echo off
chcp 936 >nul
title CasePilot Stopper
cd /d "%~dp0"
echo Stopping CasePilot service (port 8600)...
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":8600" ^| findstr "LISTENING"') do taskkill /f /pid %%p >nul 2>&1
echo Done.
ping -n 3 127.0.0.1 >nul
