@echo off
setlocal
cd /d "%~dp0" || exit /b 1

set "PRM_PYTHON_DIR=%LOCALAPPDATA%\Programs\Python\Python312\"
if exist "%PRM_PYTHON_DIR%python.exe" goto check_runtime
set "PRM_PYTHON_DIR="
for /f "delims=" %%I in ('where python.exe 2^>nul') do if not defined PRM_PYTHON_DIR set "PRM_PYTHON_DIR=%%~dpI"

:check_runtime
if not defined PRM_PYTHON_DIR goto missing_python
if not exist "%PRM_PYTHON_DIR%pythonw.exe" goto missing_python
"%PRM_PYTHON_DIR%python.exe" -c "import sys, struct; sys.exit(0 if sys.version_info[:2] == (3, 12) and struct.calcsize('P') == 8 else 1)" >nul 2>&1
if errorlevel 1 goto missing_python
if not exist "%~dp0frontend\dist\index.html" goto missing_frontend

if /i "%~1"=="--check" goto check_app
start "" "%PRM_PYTHON_DIR%pythonw.exe" "%~dp0desktop.py" %*
exit /b %errorlevel%

:check_app
"%PRM_PYTHON_DIR%python.exe" "%~dp0desktop.py" %*
exit /b %errorlevel%

:missing_python
echo Python 3.12 x64 with pythonw.exe is required.
goto failed

:missing_frontend
echo The workbench interface has not been built.
echo Run npm.cmd --prefix frontend run build in this folder.

:failed
if /i not "%~1"=="--check" pause
exit /b 1
