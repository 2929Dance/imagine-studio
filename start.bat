@echo off
rem Open the local service control panel without keeping a terminal window open.
start "" powershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" %*
