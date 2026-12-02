@echo off
rem Starts the Replicator+ dashboard and opens it in your browser.
rem Keep this window open while you use the dashboard; close it to stop.
title Replicator+ dashboard
call "%~dp0tools\python.cmd" "%~dp0dashboard\server.py" %*
pause
