@echo off
for %%A in (%*) do (
    if /I "%%~A"=="-Stop" goto terminal
    if /I "%%~A"=="-Restart" goto terminal
    if /I "%%~A"=="-Cancel" goto terminal
    if /I "%%~A"=="-NoBrowser" goto terminal
)
start "" powershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" %*
exit /b
:terminal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" %*
exit /b %errorlevel%
