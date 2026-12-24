@echo off
setlocal
cd /d "%~dp0" || exit /b 1

set "PASS_PY_DIR=%PASS_PYTHON_DIR%"
if defined PASS_PY_DIR if exist "%PASS_PY_DIR%\python.exe" goto check
if exist "%~dp0..\..\..\..\..\runtime\python312\python.exe" set "PASS_PY_DIR=%~dp0..\..\..\..\..\runtime\python312"
if defined PASS_PY_DIR if exist "%PASS_PY_DIR%\python.exe" goto check
set "PASS_PY_DIR=%LOCALAPPDATA%\Programs\Python\Python312"
if exist "%PASS_PY_DIR%\python.exe" goto check
set "PASS_PY_DIR="
for /f "delims=" %%I in ('where python.exe 2^>nul') do if not defined PASS_PY_DIR set "PASS_PY_DIR=%%~dpI"

:check
if not defined PASS_PY_DIR goto missing_python
if not exist "%PASS_PY_DIR%\pythonw.exe" goto missing_python
if /i "%~1"=="--check" goto check_app
if not exist "frontend\dist\index.html" goto missing_files
if not exist "runtime\pyarrow" goto missing_files
start "" "%PASS_PY_DIR%\pythonw.exe" "%~dp0desktop.py"
exit /b %errorlevel%

:check_app
"%PASS_PY_DIR%\python.exe" "%~dp0desktop.py" --check
exit /b %errorlevel%

:missing_python
echo Python 3.12 x64 with pythonw.exe is required.
goto failed

:missing_files
echo See README.md to build the frontend and install the project-local runtime.

:failed
if /i not "%~1"=="--check" pause
exit /b 1
