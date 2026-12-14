@echo off
rem Installs or updates CFC Clipping Studio for this Windows user. Double-click to run.
title Installing CFC Clipping Studio
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\install.ps1" %*
echo.
pause
