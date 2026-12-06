@echo off
cd /d "%~dp0"
if exist "%~dp0Youtube downloader.exe" (
    start "Youtube downloader" "%~dp0Youtube downloader.exe"
    exit /b 0
)
call "%~dp0.venv\Scripts\activate.bat"
python "%~dp0main.py"
