@echo off
rem Runs Python 3 with the given arguments: the "py" launcher if installed, else python on PATH.
where py >nul 2>nul
if not errorlevel 1 goto launcher
where python >nul 2>nul
if not errorlevel 1 goto plain
echo Python 3 was not found. Install it from https://www.python.org/downloads/
echo (tick "Add python.exe to PATH" in the installer), then try again.
exit /b 9009
:launcher
py -3 %*
exit /b %errorlevel%
:plain
python %*
exit /b %errorlevel%
