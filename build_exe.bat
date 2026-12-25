@echo off
rem Builds dist\LiteReco\LiteReco.exe. Run install.bat first.
title LiteReco build
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Pehle install.bat chalao.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m pip install pyinstaller || goto failed
.venv\Scripts\python.exe -m PyInstaller --noconfirm litereco.spec || goto failed
echo.
echo Ban gaya: dist\LiteReco\LiteReco.exe
pause
exit /b 0
:failed
echo.
echo LiteReco.exe nahi bani. Upar ka error dekho.
pause
exit /b 1
