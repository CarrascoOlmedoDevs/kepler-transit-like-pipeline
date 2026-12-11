@echo off
cd /d "%~dp0"
echo Reanalisis de KIC 8499940 (con y sin el tramo BKJD 1270-1310)...
".venv\Scripts\python.exe" reanalisis_8499940.py
echo.
echo Resultados en results\reanalisis_8499940
pause
