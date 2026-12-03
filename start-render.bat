@echo off
rem Start llama.cpp and ComfyUI only; pass options such as -RenderHost or -Model.
call "%~dp0start.bat" -Mode render %*
