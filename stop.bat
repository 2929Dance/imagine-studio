@echo off
rem Double-click to stop llama-server, ComfyUI, the backend and the frontend.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" -Stop %*
timeout /t 3 >nul
