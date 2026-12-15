@echo off
chcp 65001 >nul
cd /d "%~dp0"
".venv\Scripts\python.exe" orion_herni_rezim.py --stop
timeout /t 4 >nul
