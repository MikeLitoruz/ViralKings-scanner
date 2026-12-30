@echo off
cd /d "%~dp0" || exit /b 1
start "" "%~dp0Viral Scanner.exe" --res-mode=directory
