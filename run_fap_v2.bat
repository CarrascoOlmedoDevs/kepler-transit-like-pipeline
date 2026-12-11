@echo off
cd /d C:\Users\saka\sakanet
set PYTHONUTF8=1
echo INICIO %date% %time% > fap_v2_log.txt
.venv\Scripts\python.exe -u fap_v2_kic6881353.py >> fap_v2_log.txt 2>&1
echo FIN %date% %time% >> fap_v2_log.txt
