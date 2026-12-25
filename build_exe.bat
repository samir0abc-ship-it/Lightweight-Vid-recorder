@echo off
rem Builds dist\HalkaRecorder\HalkaRecorder.exe. Run install.bat first.
cd /d "%~dp0"
.venv\Scripts\python -m pip install pyinstaller || exit /b 1
.venv\Scripts\python -m PyInstaller --noconfirm halka_recorder.spec
pause
