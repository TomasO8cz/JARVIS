@echo off
rem Odstrani ORIONa z PC uplne, vcetne herniho rezimu. Budik zachova.
rem Nanecisto (jen vypise): "Odinstalovat ORION uplne.bat" -Nanecisto
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0odinstalovat-orion-uplne.ps1" %*
