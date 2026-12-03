@echo off
rem Double-click to stop everything and start it again in this window.
call "%~dp0stop.bat" %*
call "%~dp0start.bat" %*
