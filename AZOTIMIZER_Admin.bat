@echo off
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process '%~dp0.venv\Scripts\pythonw.exe' -ArgumentList '\"%~dp0app.py\"' -Verb RunAs"
