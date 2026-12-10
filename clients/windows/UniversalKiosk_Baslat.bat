@echo off
chcp 65001 >nul
set "DIR=%~dp0"
set "PY_APP=%DIR%UniversalKiosk_Windows.py"
set "PS_APP=%DIR%universal_kiosk_windows.ps1"

if exist "%PY_APP%" goto CHECK_PY
if exist "%PS_APP%" goto RUN_PS
echo [HATA] Once ZIP dosyasini bir klasore cikarin ve cikarilan klasordeki dosyayi calistirin.
pause
exit /b 1

:CHECK_PY
where pyw >nul 2>&1
if not errorlevel 1 goto TRY_PYW

where py >nul 2>&1
if not errorlevel 1 goto TRY_PY

for /d %%D in ("%LocalAppData%\Programs\Python\Python*" "C:\Python*" "%ProgramFiles%\Python*") do (
  if exist "%%~D\pythonw.exe" (
    start "" "%%~D\pythonw.exe" "%PY_APP%"
    exit /b 0
  )
  if exist "%%~D\python.exe" (
    start "" "%%~D\python.exe" "%PY_APP%"
    exit /b 0
  )
)

python -c "import tkinter" >nul 2>&1
if not errorlevel 1 goto RUN_PYTHON_PATH
goto RUN_PS

:TRY_PYW
py -3 -c "import tkinter" >nul 2>&1
if errorlevel 1 goto RUN_PS
start "" pyw -3 "%PY_APP%"
exit /b 0

:TRY_PY
py -3 -c "import tkinter" >nul 2>&1
if errorlevel 1 goto RUN_PS
start "" py -3 "%PY_APP%"
exit /b 0

:RUN_PYTHON_PATH
start "" python "%PY_APP%"
exit /b 0

:RUN_PS
if not exist "%PS_APP%" (
  echo [HATA] Python/tkinter bulunamadi ve yedek PowerShell betigi eksik.
  pause
  exit /b 1
)
start "" powershell.exe -NoProfile -STA -ExecutionPolicy Bypass -WindowStyle Hidden -File "%PS_APP%"
exit /b 0
