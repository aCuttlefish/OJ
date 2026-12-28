@echo off
setlocal
cd /d "%~dp0"
if /I not "%~1"=="--console" (
  "%SystemRoot%\System32\conhost.exe" "%ComSpec%" /d /c call "%~f0" --console
  exit /b
)
chcp 65001 >nul
set PYTHONUTF8=1
where py.exe >nul 2>nul
if errorlevel 1 (
  python.exe -B -u release\screen.py --test
) else (
  py.exe -3 -B -u release\screen.py --test
)
if errorlevel 1 echo Check the last step. Python 3.9+ required.
pause
