@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not "%~1"=="" goto usage
if not exist "%~dp0.venv\Scripts\python.exe" goto setup
"%~dp0.venv\Scripts\python.exe" -IB -X utf8 "%~dp0local.py"
set "rc=%errorlevel%"
if not "%rc%"=="0" if not "%rc%"=="3" echo Cleanup exited with code %rc%.
pause
exit /b %rc%

:usage
echo This launcher does not accept arguments.
exit /b 1

:setup
echo Missing local Python environment.
echo From the Exocortex root, run:
echo uv sync --directory tools/windows_disk_cleanup --python 3.11 --locked
pause
exit /b 1
