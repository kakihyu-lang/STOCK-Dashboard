@echo off
cd /d "%~dp0"
echo ==== Market Board MORNING update (intraday) (uses Python 3.13) ====
echo.
set /p KRX_ID=Type your KRX ID and press Enter: 
set /p KRX_PW=Type your KRX password and press Enter: 
echo.
echo Collecting data. This can take 1-2 minutes...
py -3.13 -m pip install holidays -q --disable-pip-version-check
py -3.13 collect.py --intraday
echo.
echo Done. Open index.html and press Ctrl+F5 to refresh.
pause
