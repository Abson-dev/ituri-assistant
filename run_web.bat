@echo off
REM Ituri surveillance assistant: opens the chat in your browser. It answers only with ANTHROPIC_API_KEY set (or another
REM provider, see README.md); the fixed example and the help pages work without it.
REM Everyone signs in with an account. The first time, this file asks you to create yours (administrator);
REM add the others with: python manage_users.py add someone@example.org --name "First Last"
REM Without the synthetic export of the pipeline (data\synthetic), it writes and uses the invented demo export (data\demo).
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title Assistant de surveillance Ituri
if "%PY%"=="" set "PY=python"
"%PY%" -c "import fastapi, uvicorn, anthropic" 2>nul
if errorlevel 1 (
    echo The web app needs its packages: %PY% -m pip install -r requirements.txt
    pause
    exit /b 1
)
if "%ITURI_DONNEES%"=="" if not exist "data\synthetic\catalogue.json" if not exist "accord.local.json" (
    if not exist "data\demo\catalogue.json" "%PY%" demo\creer_demo.py
    set "ITURI_DONNEES=%~dp0data\demo"
)
"%PY%" manage_users.py first-admin
if errorlevel 1 (
    echo The first account could not be created.
    pause
    exit /b 1
)
start "" "http://127.0.0.1:8030"
"%PY%" web\app.py
pause
