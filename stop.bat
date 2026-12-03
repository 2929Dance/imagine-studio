@echo off
rem Open the control panel to stop services safely.
call "%~dp0start.bat" -Stop %*
