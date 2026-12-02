@echo off
"%~dp0.venv\Scripts\python.exe" -X utf8 "%~dp0browser_dev.py" %*
if errorlevel 1 pause
