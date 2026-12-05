@echo off
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0download-models.ps1" %*
exit /b %errorlevel%
