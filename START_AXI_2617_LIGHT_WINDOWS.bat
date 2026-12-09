@echo off
chcp 65001 >nul
title AXI V2.6.17 - LOCAL AI + WEB + AGENT
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 goto fallback
py -3.11 -c "import sys; assert sys.version_info[:2]==(3,11)" >nul 2>nul
if errorlevel 1 goto fallback
py -3.11 launch.py --light
goto done
:fallback
python launch.py --light
:done
if errorlevel 1 pause
