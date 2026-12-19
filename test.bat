@echo off
REM SYNWAVE-OS - written by SYNWAVE-DOCS/tools/sync_ci_tools.py
cd /d "%~dp0"
python -m unittest discover -s tests -v
if errorlevel 1 exit /b 1
