@echo off
setlocal
cd /d "%~dp0"

if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" "%~dp0main.py" %*
    goto :done
)

where py.exe >nul 2>&1
if %ERRORLEVEL%==0 (
    py.exe -3 "%~dp0main.py" %*
    goto :done
)

python.exe "%~dp0main.py" %*

:done
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo [OpenGlance] Exited with error code %ERRORLEVEL%.
    pause
)
