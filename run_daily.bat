@echo off
setlocal
set "PY=python"
set "BASE=%~dp0"
set "CFG=%~1"
set "BOOK=%~2"
if "%CFG%"=="" set "CFG=%BASE%config.json"
if "%BOOK%"=="" set "BOOK=demo_completed"
"%PY%" "%BASE%long_workflow.py" --config "%CFG%" daily --book %BOOK% --max-per-run 2
exit /b %ERRORLEVEL%
