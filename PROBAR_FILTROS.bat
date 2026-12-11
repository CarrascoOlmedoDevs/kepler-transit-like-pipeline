@echo off
cd /d "%~dp0"
echo Probando los filtros nuevos en KIC 10854555 (planeta real) y KIC 5610665...
".venv\Scripts\python.exe" probar_filtros.py
echo.
pause
