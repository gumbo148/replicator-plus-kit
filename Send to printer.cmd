@echo off
rem Drag a .makerbot file onto this to print it on the Replicator+ over the network.
rem Double-click it on its own to see what the printer is doing.
if "%~1"=="" (
  call "%~dp0tools\python.cmd" "%~dp0tools\send_to_printer.py" --status
) else (
  call "%~dp0tools\python.cmd" "%~dp0tools\send_to_printer.py" "%~1"
)
echo.
pause
