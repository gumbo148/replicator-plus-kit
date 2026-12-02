@echo off
rem Installs the Replicator+ profiles into OrcaSlicer as normal user presets.
rem Close OrcaSlicer first. Run it again if you move this folder.
call "%~dp0tools\python.cmd" "%~dp0tools\install_orca_profiles.py"
pause
