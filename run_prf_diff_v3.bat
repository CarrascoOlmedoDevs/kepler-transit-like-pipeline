@echo off
cd /d C:\Users\saka\sakanet
set PYTHONUTF8=1
echo INICIO %date% %time% > prf_diff_v3_log.txt
.venv\Scripts\python.exe -m pip install -q scipy >> prf_diff_v3_log.txt 2>&1
.venv\Scripts\python.exe -u prf_diff_v3.py >> prf_diff_v3_log.txt 2>&1
echo FIN %date% %time% >> prf_diff_v3_log.txt
