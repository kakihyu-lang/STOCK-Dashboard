@echo off
cd /d "%~dp0"
echo ==== Market Board auto-update setup (run once) ====
echo.
echo Your KRX ID/password will be saved in your Windows user environment
echo (plain text, this PC only). Do not use a password you use elsewhere.
echo.
set /p KID=KRX ID: 
set /p KPW=KRX password: 
setx KRX_ID "%KID%" >nul
setx KRX_PW "%KPW%" >nul
py -3.13 -m pip install holidays -q --disable-pip-version-check
echo.
schtasks /create /tn "MarketBoard_0800" /tr "\"%~dp0auto_run.bat\" pre" /sc weekly /d MON,TUE,WED,THU,FRI /st 08:00 /f
schtasks /create /tn "MarketBoard_1100" /tr "\"%~dp0auto_run.bat\" am" /sc weekly /d MON,TUE,WED,THU,FRI /st 11:00 /f
schtasks /create /tn "MarketBoard_1800" /tr "\"%~dp0auto_run.bat\" close" /sc weekly /d MON,TUE,WED,THU,FRI /st 18:00 /f
echo.
echo Done. Scheduled: 08:00 / 11:00 / 18:00 on weekdays (PC must be on and logged in).
echo Log: last_run.log   Remove: remove_auto.bat
pause
