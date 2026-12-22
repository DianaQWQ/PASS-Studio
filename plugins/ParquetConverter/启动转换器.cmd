@echo off
setlocal
cd /d "%~dp0" || exit /b 1

set "PARQUET_PY_DIR=%LOCALAPPDATA%\Programs\Python\Python312\"
if exist "%PARQUET_PY_DIR%python.exe" goto check
set "PARQUET_PY_DIR="
for /f "delims=" %%I in ('where python.exe 2^>nul') do if not defined PARQUET_PY_DIR set "PARQUET_PY_DIR=%%~dpI"

:check
if not defined PARQUET_PY_DIR goto missing_python
if not exist "%PARQUET_PY_DIR%pythonw.exe" goto missing_python
"%PARQUET_PY_DIR%python.exe" -c "import sys, struct; sys.exit(0 if sys.version_info[:2] == (3, 12) and struct.calcsize('P') == 8 else 1)" >nul 2>&1
if errorlevel 1 goto missing_python
if /i "%~1"=="--check" goto check_app
if not exist "frontend\dist\index.html" goto missing_files
if not exist "runtime\pyarrow" goto missing_files
start "" "%PARQUET_PY_DIR%pythonw.exe" "%~dp0desktop.py"
exit /b %errorlevel%

:check_app
"%PARQUET_PY_DIR%python.exe" "%~dp0desktop.py" --check
exit /b %errorlevel%

:missing_python
echo Python 3.12 x64 with pythonw.exe is required.
goto failed

:missing_files
echo See README.md to build the frontend and install the project-local runtime.

:failed
if /i not "%~1"=="--check" pause
exit /b 1
