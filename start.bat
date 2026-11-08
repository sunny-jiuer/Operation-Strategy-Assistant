@echo off
chcp 65001 >nul 2>&1
cd /d "%~dp0"
python start_app.py
if errorlevel 1 pause
