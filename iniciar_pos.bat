@echo off
cd /d "%~dp0"
python pos.py
if errorlevel 1 pause