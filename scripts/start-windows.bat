@echo off
cd /d "%~dp0\.."
if not exist .venv\Scripts\python.exe (echo Run setup-windows.ps1 first & pause & exit /b 1)
.venv\Scripts\python.exe run.py
if errorlevel 1 pause
