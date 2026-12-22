@echo off
setlocal
cd /d "%~dp0"
if not exist "%~dp0frontend\dist\index.html" (
    echo Build the frontend first: cd frontend ^&^& npm install ^&^& npm run build
    pause
    exit /b 1
)
if exist "%~dp0.venv\Scripts\pythonw.exe" (
    start "" "%~dp0.venv\Scripts\pythonw.exe" -m app.desktop
) else (
    python -m app.desktop
    if errorlevel 1 pause
)
endlocal
