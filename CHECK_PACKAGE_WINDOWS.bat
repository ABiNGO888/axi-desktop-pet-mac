@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" check_package.py --runtime --report
) else (
  where py >nul 2>nul
  if errorlevel 1 (
    python check_package.py --report
  ) else (
    py -3 check_package.py --report
  )
)
pause
