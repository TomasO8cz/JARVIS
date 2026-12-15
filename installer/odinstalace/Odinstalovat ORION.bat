@echo off
rem Odinstaluje ORIONa a necha jen jeho herni rezim s hlidanim vykonu PC.
rem Nanecisto (jen vypise, co by udelal): Odinstalovat ORION.bat -Nanecisto
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0odinstalovat-orion.ps1" %*
