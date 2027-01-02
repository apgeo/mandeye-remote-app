@echo off
rem Installs or updates a MANDEYE scanner over a network cable. See README.txt
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-on-scanner.ps1" %*
pause
