@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [Loi] Chua tim thay moi truong ao .venv!
    pause
    exit /b 1
)
".venv\Scripts\python.exe" src\main.py
