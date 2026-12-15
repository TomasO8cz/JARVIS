@echo off
chcp 65001 >nul
cd /d "%~dp0"
set CFG=configs\config.pc.yaml
if exist configs\config.user.yaml set CFG=configs\config.user.yaml
echo Pretahni sem .exe hry (nebo napis jeji nazev, napr. cs2.exe) a stiskni Enter.
set /p GAME=Hra: 
if "%GAME%"=="" goto :eof
".venv\Scripts\python.exe" modes_setup.py add %GAME% --config %CFG%
echo.
".venv\Scripts\python.exe" modes_setup.py games --config %CFG%
pause
