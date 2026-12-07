@echo off
setlocal
where pythonw >nul 2>&1
if errorlevel 1 (
  echo Python bulunamadi. Winget ile otomatik kuruluyor...
  winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
  if errorlevel 1 (
    echo Lutfen python.org uzerinden Python kurup tekrar calistirin.
    pause
    exit /b 1
  )
)
start "" pythonw "%~dp0universal_kiosk_windows.py"
