@echo off
setlocal
cd /d "%~dp0"
rem Compatibility alias: current source always opens the React interface.
call "%~dp0Start-HeroUI.cmd"
endlocal
