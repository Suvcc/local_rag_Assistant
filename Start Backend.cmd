@echo off
title Local RAG Backend
cd /d "%~dp0"

echo Starting the Local RAG backend at http://127.0.0.1:8000 ...
echo Press Ctrl+C to stop it.
echo.

"%~dp0.venv\Scripts\python.exe" -m uvicorn backend.app.main:create_app --factory --host 127.0.0.1 --port 8000

echo.
echo The backend stopped or could not start. Review the message above.
pause
