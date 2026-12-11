@echo off
cd /d C:\Users\saka\sakanet
set PYTHONUTF8=1
echo INICIO %date% %time% > fap_log.txt
.venv\Scripts\python.exe -m pip install -q wotan pandas >> fap_log.txt 2>&1
.venv\Scripts\python.exe -u fap_kic6881353.py >> fap_log.txt 2>&1
echo FIN %date% %time% >> fap_log.txt
