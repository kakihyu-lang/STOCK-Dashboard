@echo off
cd /d "%~dp0"
echo [%date% %time%] start %1 >> last_run.log
if "%1"=="am" (
  py -3.13 collect.py --intraday >> last_run.log 2>&1
) else (
  py -3.13 collect.py >> last_run.log 2>&1
)
echo [%date% %time%] done >> last_run.log
