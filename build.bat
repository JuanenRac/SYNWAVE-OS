@echo off
REM SYNWAVE-OS - written by SYNWAVE-DOCS/tools/sync_ci_tools.py
cd /d "%~dp0"
python -m compileall -q tools tests
if errorlevel 1 exit /b 1
