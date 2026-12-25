@echo off
setlocal
cd /d "%~dp0"
set PORT=%1
if "%PORT%"=="" set PORT=8765

set PY_EXE=python
where python >nul 2>nul
if errorlevel 1 (
  if exist "C:\Program Files\LibreOffice\program\python.exe" (
    set "PY_EXE=C:\Program Files\LibreOffice\program\python.exe"
  )
)

echo ============================================================
echo  EW Model SP-18.1 - OpenMetadata-First Operator Workspace (Official UI)
echo  URL: http://127.0.0.1:%PORT%/
echo  Health: http://127.0.0.1:%PORT%/health
echo  Nhan Ctrl+C de dung ung dung.
echo ============================================================
"%PY_EXE%" datamind_deploy\om_workspace_server.py --mode spm05 --host 127.0.0.1 --port %PORT% --db-dir datamind_deploy\.demo_data --enable-scheduler
if errorlevel 1 (
  echo.
  echo [LOI] Khong the khoi dong tren cong %PORT%. Neu cong dang ban, hay chay:
  echo   start_operator_demo.bat 8767
  pause
)
