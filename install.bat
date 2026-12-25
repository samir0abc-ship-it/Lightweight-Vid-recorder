@echo off
rem Makes a private Python environment in this folder and installs the libraries.
title LiteReco install
cd /d "%~dp0"
py -3 --version >nul 2>&1 || goto nopython
py -3 -m venv .venv || goto failed
.venv\Scripts\python.exe -m pip install -r requirements.txt || goto failed
echo.
echo LiteReco install ho gaya. Ab start.bat par double click karo.
pause
exit /b 0
:nopython
echo Python nahi mila. python.org se Python 3.12, 3.13 ya 3.14 (64-bit) install karo,
echo phir ye file dobara chalao.
pause
exit /b 1
:failed
echo.
echo Install poora nahi hua. Upar ka error dekho. Python 3.12, 3.13 ya 3.14 (64-bit) chahiye.
pause
exit /b 1
