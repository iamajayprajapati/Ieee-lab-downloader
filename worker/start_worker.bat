@echo off
:: ============================================================
:: IEEE Lab-to-Drive Paper Downloader — Windows Auto-Start
:: worker/start_worker.bat
::
:: Place this file in the worker/ directory.
:: Register it with Windows Task Scheduler to run at logon.
:: It activates the virtual environment (if present) and
:: re-launches lab_worker.py automatically on any crash.
:: ============================================================

TITLE IEEE Lab-to-Drive Worker

:: Resolve the directory that contains this .bat file
SET "SCRIPT_DIR=%~dp0"

:: Activate virtual environment if one exists alongside this script
IF EXIST "%SCRIPT_DIR%venv\Scripts\activate.bat" (
    CALL "%SCRIPT_DIR%venv\Scripts\activate.bat"
    ECHO [INFO] Virtual environment activated.
) ELSE (
    ECHO [INFO] No venv found — using system Python.
)

:LOOP
ECHO [%DATE% %TIME%] Starting lab_worker.py ...
python "%SCRIPT_DIR%lab_worker.py"

SET EXIT_CODE=%ERRORLEVEL%
ECHO [%DATE% %TIME%] Worker exited with code %EXIT_CODE%. Restarting in 5 seconds...
TIMEOUT /T 5 /NOBREAK >NUL
GOTO LOOP
