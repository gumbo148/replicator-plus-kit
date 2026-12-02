@echo off
rem One-time setup: printer address, printer access, printer add-on, OrcaSlicer profiles.
title Replicator+ kit setup
call "%~dp0tools\python.cmd" "%~dp0tools\setup_kit.py"
echo.
pause
