@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" task_notify.py completed
) else (
  py -3.11 task_notify.py completed
)
