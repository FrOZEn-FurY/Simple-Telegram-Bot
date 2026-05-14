@echo off
setlocal enabledelayedexpansion

REM ============================================================
REM Telegram Referral VPN Bot - Windows Server Launcher
REM ============================================================
REM Put this file in the root project folder, next to:
REM   bot.py
REM   create_tables.py
REM   requirements.txt
REM   .env
REM   admin_panel\manage.py
REM
REM Then double-click this file, or run it from CMD:
REM   run_everything.bat
REM ============================================================

cd /d "%~dp0"

echo.
echo ============================================================
echo   Telegram Referral VPN Bot - Startup
echo ============================================================
echo.

REM ------------------------------------------------------------
REM 1. Check Python
REM ------------------------------------------------------------
where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python was not found in PATH.
    echo Please install Python 3.11+ and enable "Add Python to PATH".
    pause
    exit /b 1
)

python --version

REM ------------------------------------------------------------
REM 2. Check required files
REM ------------------------------------------------------------
if not exist "requirements.txt" (
    echo [ERROR] requirements.txt was not found.
    echo Make sure this file is inside the project root folder.
    pause
    exit /b 1
)

if not exist "bot.py" (
    echo [ERROR] bot.py was not found.
    echo Make sure this file is inside the project root folder.
    pause
    exit /b 1
)

if not exist "create_tables.py" (
    echo [ERROR] create_tables.py was not found.
    echo Make sure this file is inside the project root folder.
    pause
    exit /b 1
)

if not exist "admin_panel\manage.py" (
    echo [ERROR] admin_panel\manage.py was not found.
    echo Make sure the Django admin_panel folder exists.
    pause
    exit /b 1
)

if not exist ".env" (
    echo [WARNING] .env was not found.
    echo Creating .env from .env.example if available...
    if exist ".env.example" (
        copy ".env.example" ".env" >nul
        echo [ACTION REQUIRED] Edit .env and set BOT_TOKEN before using the bot.
        notepad ".env"
        pause
    ) else (
        echo [ERROR] .env.example was also not found.
        echo Please create a .env file with BOT_TOKEN and DATABASE_PATH.
        pause
        exit /b 1
    )
)

REM ------------------------------------------------------------
REM 3. Create virtual environment if missing
REM ------------------------------------------------------------
if not exist ".venv\Scripts\python.exe" (
    echo.
    echo [SETUP] Creating Python virtual environment...
    python -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
)

set "PYTHON=%CD%\.venv\Scripts\python.exe"
set "PIP=%CD%\.venv\Scripts\pip.exe"

REM ------------------------------------------------------------
REM 4. Install / update dependencies
REM ------------------------------------------------------------
echo.
echo [SETUP] Installing dependencies...

"%PIP%" install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install requirements.
    pause
    exit /b 1
)

REM ------------------------------------------------------------
REM 5. Create / update bot database tables
REM ------------------------------------------------------------
echo.
echo [DATABASE] Creating or updating bot tables...
"%PYTHON%" create_tables.py
if errorlevel 1 (
    echo [ERROR] Failed to create/update bot database tables.
    pause
    exit /b 1
)

REM ------------------------------------------------------------
REM 6. Run Django migrations for admin/auth/session tables
REM ------------------------------------------------------------
echo.
echo [DATABASE] Running Django migrations...
cd /d "%~dp0admin_panel"
"%PYTHON%" manage.py migrate
if errorlevel 1 (
    echo [ERROR] Django migrations failed.
    pause
    exit /b 1
)
cd /d "%~dp0"

REM ------------------------------------------------------------
REM 7. Optional: create Django superuser
REM ------------------------------------------------------------
echo.
echo If this is the first time running the admin panel, create an admin user.
echo You can skip this if you already created one.
choice /C YN /M "Create Django admin superuser now?"
if errorlevel 2 goto SKIP_SUPERUSER
if errorlevel 1 (
    cd /d "%~dp0admin_panel"
    "%PYTHON%" manage.py createsuperuser
    cd /d "%~dp0"
)
:SKIP_SUPERUSER

REM ------------------------------------------------------------
REM 8. Start bot and Django admin panel
REM ------------------------------------------------------------
echo.
echo [START] Starting Telegram bot in a new window...
start "Telegram Referral VPN Bot" cmd /k "cd /d "%~dp0" && "%PYTHON%" bot.py"

REM Give the bot process a moment before starting admin panel
timeout /t 2 /nobreak >nul

echo [START] Starting Django admin panel in a new window...
start "Django Admin Panel" cmd /k "cd /d "%~dp0admin_panel" && "%PYTHON%" manage.py runserver 0.0.0.0:8000"

echo.
echo ============================================================
echo   Everything started.
echo ============================================================
echo.
echo Telegram bot: running in its own window.
echo Django admin: http://127.0.0.1:8000/admin/
echo.
echo To stop everything, close the two opened command windows.
echo.
pause
exit /b 0
