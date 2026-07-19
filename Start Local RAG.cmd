@echo off
title Local RAG Technical Knowledge Assistant
cd /d "%~dp0"

echo Starting Local RAG Technical Knowledge Assistant...
echo.

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1"

if errorlevel 1 (
    echo.
    echo The application could not start. Read the message above for details.
    echo.
    pause
)
