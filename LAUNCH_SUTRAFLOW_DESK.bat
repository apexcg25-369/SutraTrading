@echo off
setlocal
title SutraFlow Trading Desk v2.8 (Sovereign BYOK Edition)
cd /d "%~dp0"

echo ============================================================
echo   SUTRAFLOW TRADING DESK v2.8 - SOVEREIGN BYOK EDITION
echo ============================================================
echo.

where python >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python 3.11+ is required. Install from https://www.python.org/downloads/
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/2] First-time setup: creating isolated Python runtime...
    python -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
    echo [2/2] Installing SutraFlow dependencies...
    ".venv\Scripts\pip.exe" install --quiet --upgrade pip
    ".venv\Scripts\pip.exe" install --quiet -r requirements.txt
)

echo Launching SutraFlow Cockpit at http://127.0.0.1:8787/ ...
start "" "http://127.0.0.1:8787/"
".venv\Scripts\python.exe" "engine\tv_webhook_server.py"
pause
