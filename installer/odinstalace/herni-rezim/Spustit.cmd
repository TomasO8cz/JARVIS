@echo off
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" orion_herni_rezim.py
echo ORION herni rezim bezi na pozadi.
timeout /t 3 >nul
