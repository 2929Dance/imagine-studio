@echo off
rem Open the control panel to restart services safely.
call "%~dp0start.bat" -Restart %*
