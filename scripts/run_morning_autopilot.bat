@echo off
setlocal EnableExtensions EnableDelayedExpansion

REM Career Autopilot - Unattended Morning Runner
REM - Once-per-day lockfile: logs\ran_YYYY-MM-DD.flag
REM - Waits up to 60s for internet connectivity after laptop wake
REM - Runs career_cli.py morning (Suggestion-Based Resume Mode: zero Edge PDF overhead)
REM - Cleans any leftover headless msedge.exe processes

set "SCRIPT_DIR=%~dp0"
for %%I in ("%SCRIPT_DIR%..") do set "REPO_ROOT=%%~fI"
cd /d "%REPO_ROOT%"

set "LOGS_DIR=%REPO_ROOT%\logs"
if not exist "%LOGS_DIR%" mkdir "%LOGS_DIR%"

for /f "usebackq delims=" %%D in (`powershell -NoProfile -Command "Get-Date -Format 'yyyy-MM-dd'"`) do set "TODAY_STR=%%D"
if "%TODAY_STR%"=="" set "TODAY_STR=unknown_date"

set "LOCK_FILE=%LOGS_DIR%\ran_%TODAY_STR%.flag"
set "LOG_FILE=%LOGS_DIR%\morning_autopilot.log"

if exist "%LOCK_FILE%" (
    echo [%TODAY_STR% %TIME%] Lockfile exists ^(%LOCK_FILE%^). Already ran today; skipping.>> "%LOG_FILE%"
    exit /b 0
)

echo ============================================================>> "%LOG_FILE%"
echo [%TODAY_STR% %TIME%] Starting Career Autopilot morning run...>> "%LOG_FILE%"

REM Wait up to 60 seconds (12 attempts x 5s) for internet connectivity after wake
set /a NET_OK=0
for /L %%A in (1,1,12) do (
    if !NET_OK! EQU 0 (
        ping -n 1 -w 2000 1.1.1.1 >nul 2>&1
        if !ERRORLEVEL! EQU 0 (
            set /a NET_OK=1
        ) else (
            echo [%TODAY_STR% %TIME%] Waiting for internet ^(attempt %%A/12^)...>> "%LOG_FILE%"
            ping -n 6 127.0.0.1 >nul 2>&1
        )
    )
)

if !NET_OK! EQU 0 (
    echo [%TODAY_STR% %TIME%] ERROR: No internet connectivity after 60s. Aborting without lockfile.>> "%LOG_FILE%"
    exit /b 1
)

if not exist "%REPO_ROOT%\.venv\Scripts\python.exe" (
    echo [%TODAY_STR% %TIME%] ERROR: Virtual environment not found at .venv\Scripts\python.exe>> "%LOG_FILE%"
    exit /b 1
)

call "%REPO_ROOT%\.venv\Scripts\activate.bat"
"%REPO_ROOT%\.venv\Scripts\python.exe" "%REPO_ROOT%\career_cli.py" morning >> "%LOG_FILE%" 2>&1
set "RUN_RC=%ERRORLEVEL%"

REM Clean up any leftover headless msedge.exe processes (preserve normal Edge windows)
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | Where-Object { $_.CommandLine -like '*--headless*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }" >> "%LOG_FILE%" 2>&1

if "%RUN_RC%"=="0" (
    echo %TODAY_STR% %TIME% > "%LOCK_FILE%"
    echo [%TODAY_STR% %TIME%] Morning run succeeded. Lockfile written: %LOCK_FILE%>> "%LOG_FILE%"
) else (
    echo [%TODAY_STR% %TIME%] Morning run failed with exit code %RUN_RC%. Lockfile not written.>> "%LOG_FILE%"
)

exit /b %RUN_RC%
