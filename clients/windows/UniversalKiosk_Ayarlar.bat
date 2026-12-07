@echo off
setlocal
where pythonw >nul 2>&1
if errorlevel 1 (
  echo Python kurulu degil. Once UniversalKiosk_Baslat.bat dosyasini calistirin.
  pause
  exit /b 1
)
start "" pythonw "%~dp0universal_kiosk_windows.py" --setup
