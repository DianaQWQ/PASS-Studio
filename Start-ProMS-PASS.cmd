@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
    py -3 -m app.main
) else (
    where python >nul 2>nul
    if errorlevel 1 (
        echo Python 3 was not found. Install Python 3 with Tkinter.
        pause
        exit /b 1
    )
    python -m app.main
)
if errorlevel 1 (
    echo ProMS PASS could not start. See the error above.
    pause
)
endlocal
