@echo off
setlocal
title Reset Local RAG Vector Index
cd /d "%~dp0"

echo Local RAG Vector Index Reset
echo.
echo This deletes all Qdrant vectors and clears the shared embedding fingerprint.
echo Your PDFs, knowledge bases, document records, and chat configuration are kept.
echo Existing documents will become Unindexed and will NOT be embedded automatically.
echo.
echo IMPORTANT: Close Start Local RAG, Start Backend, and any notebook using
echo Qdrant before continuing.
echo.

choice /C YN /N /M "Reset the vector index? [Y/N]: "
if errorlevel 2 (
    echo.
    echo Reset cancelled. Nothing was changed.
    echo.
    pause
    exit /b 0
)

if not exist "%~dp0.venv\Scripts\rag-assistant.exe" (
    echo.
    echo The reset command is unavailable because the project virtual environment
    echo was not found. Complete the project setup, then run this file again.
    echo.
    pause
    exit /b 1
)

echo.
echo Resetting the vector index...
echo.

"%~dp0.venv\Scripts\rag-assistant.exe" reset-index
set "RESET_EXIT_CODE=%ERRORLEVEL%"

echo.
if not "%RESET_EXIT_CODE%"=="0" (
    echo Vector index reset failed. Read the message above for details.
    echo Make sure the application and notebooks are stopped.
) else (
    echo Vector index reset completed successfully.
    echo Start the application, upload new documents normally, or use the
    echo Index documents button in an old knowledge base when you need it.
)
echo.
pause
exit /b %RESET_EXIT_CODE%
