@echo off
setlocal
cd /d "%~dp0"

if exist "%~dp0.venv\Scripts\pythonw.exe" (
    start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0main.py" %*
    exit /b 0
)

where pyw.exe >nul 2>&1
if %ERRORLEVEL%==0 (
    start "" pyw.exe -3 "%~dp0main.py" %*
    exit /b 0
)

where pythonw.exe >nul 2>&1
if %ERRORLEVEL%==0 (
    start "" pythonw.exe "%~dp0main.py" %*
    exit /b 0
)

echo [OpenGlance] Python 3.10+ not found. Please install Python or create a .venv first.
pause
exit /b 1
