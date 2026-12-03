@echo off
rem Stop managed services directly, waiting for active work.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" -Stop -NoBrowser %*
