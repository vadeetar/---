@echo off
setlocal
cd /d "%~dp0"
if not exist "app.py" (
    echo Extract all files from the ZIP before starting the site.
    pause
    exit /b 1
)
set "APP_PORT=8002"
set "SITE_URL=http://127.0.0.1:%APP_PORT%/"
curl.exe --fail --silent --max-time 2 "%SITE_URL%?view=board" 2>nul | findstr /L /C:"board-layout" >nul
if not errorlevel 1 (
    start "" "%SITE_URL%?view=board"
    exit /b 0
)
set "CODEX_PYTHON=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if exist "%CODEX_PYTHON%" (
    "%CODEX_PYTHON%" app.py --showcase --port %APP_PORT% --open
) else (
    where py >nul 2>nul
    if errorlevel 1 (
        python app.py --showcase --port %APP_PORT% --open
    ) else (
        py -3 app.py --showcase --port %APP_PORT% --open
    )
)
if errorlevel 1 (
    echo Check that Python 3.10 or newer is installed and port %APP_PORT% is free.
    echo If this site is already running, visit http://127.0.0.1:%APP_PORT%/?view=board
    pause
    exit /b 1
)
