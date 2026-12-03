@echo off
setlocal
cd /d "%~dp0"

if not exist "app.py" (
    echo Не найден app.py. Распакуйте весь ZIP в отдельную папку и запустите батник оттуда.
    pause
    exit /b 1
)
if not exist "schema.sql" (
    echo Не найден schema.sql. Распакуйте весь ZIP, а не только батник.
    pause
    exit /b 1
)
if not exist "style.css" (
    echo Не найден style.css. Распакуйте весь ZIP, а не только батник.
    pause
    exit /b 1
)

if not defined APP_PORT set "APP_PORT=8002"
set "OPEN_ARG=--open"
if defined VEB_NO_OPEN set "OPEN_ARG="
set "SITE_URL=http://127.0.0.1:%APP_PORT%/"

rem If this project is already running, open it instead of starting another copy.
curl.exe --fail --silent --max-time 2 "%SITE_URL%?view=board" 2>nul | findstr /L /C:"board-layout" >nul
if not errorlevel 1 (
    start "" "%SITE_URL%?view=board"
    exit /b 0
)

rem Find a usable Python 3.10+ runtime with the standard sqlite3 module.
set "PYTHON_EXE="
set "CODEX_PYTHON=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if exist "%CODEX_PYTHON%" (
    "%CODEX_PYTHON%" -c "import sqlite3,sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
    if not errorlevel 1 set "PYTHON_EXE=%CODEX_PYTHON%"
)

set "USE_PY_LAUNCHER="
if not defined PYTHON_EXE (
    where py >nul 2>nul
    if not errorlevel 1 (
        py -3 -c "import sqlite3,sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
        if not errorlevel 1 set "USE_PY_LAUNCHER=1"
    )
)

if not defined PYTHON_EXE if not defined USE_PY_LAUNCHER (
    for /f "delims=" %%P in ('where python3 2^>nul') do call :check_python "%%P"
    for /f "delims=" %%P in ('where python 2^>nul') do call :check_python "%%P"
)

if not defined PYTHON_EXE if not defined USE_PY_LAUNCHER (
    echo Не найден Python 3.10 или новее с модулем sqlite3.
    echo Установите Python с https://www.python.org/downloads/windows/
    echo При установке включите добавление Python в PATH, затем снова запустите этот файл.
    pause
    exit /b 1
)

rem Store the database in the current user's writable data folder, not beside the app.
if not defined LOCALAPPDATA set "LOCALAPPDATA=%USERPROFILE%\AppData\Local"
set "DATA_DIR=%LOCALAPPDATA%\VebService"
if not exist "%DATA_DIR%\" mkdir "%DATA_DIR%" 2>nul
if not exist "%DATA_DIR%\" (
    echo Не удалось создать папку для базы данных: "%DATA_DIR%"
    echo Переместите проект в папку пользователя, например на Рабочий стол.
    pause
    exit /b 1
)
set "DATABASE=%DATA_DIR%\recruit.db"

if defined PYTHON_EXE (
    "%PYTHON_EXE%" app.py --showcase --port %APP_PORT% --db "%DATABASE%" %OPEN_ARG%
) else (
    py -3 app.py --showcase --port %APP_PORT% --db "%DATABASE%" %OPEN_ARG%
)

if errorlevel 1 (
    echo.
    echo Сайт не запустился. Проверьте сообщение выше и убедитесь, что порт %APP_PORT% свободен.
    pause
    exit /b 1
)
exit /b 0

:check_python
echo(%~1| findstr /I /C:"\Microsoft\WindowsApps" >nul
if not errorlevel 1 exit /b 0
"%~1" -c "import sqlite3,sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)" >nul 2>nul
if not errorlevel 1 set "PYTHON_EXE=%~1"
exit /b 0
