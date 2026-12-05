@echo off
schtasks /delete /tn "MarketBoard_0800" /f
schtasks /delete /tn "MarketBoard_1100" /f
schtasks /delete /tn "MarketBoard_1800" /f
echo Removed. (KRX_ID / KRX_PW remain in Windows environment; delete them in System settings if you want.)
pause
