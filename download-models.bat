@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\download-models.ps1" %*
exit /b %errorlevel%
