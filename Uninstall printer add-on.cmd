@echo off
rem Switches the printer back to its stock software and removes /home/mbmod from it.
call "%~dp0tools\python.cmd" "%~dp0tools\install_printer_mod.py" --uninstall
echo.
pause
