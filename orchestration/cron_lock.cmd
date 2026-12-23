@echo off
rem Khoa thuc thi dung chung giua cron 15 phut fallback va event dispatcher (ORCH-01 R02).
rem Vi du:
rem   cron_lock.cmd status
rem   cron_lock.cmd acquire SP-07 exec-cron-sp07-20261223
rem   cron_lock.cmd release SP-07 exec-cron-sp07-20261223
setlocal
set "PYTHON_BIN=C:\Program Files\LibreOffice\program\python.exe"
set "STATE_DIR=C:\Users\longph\.gemini\antigravity\scratch\dq_ew_runner\state"
set "ACTION=%~1"
set "TASK_ID=%~2"
set "EXEC_ID=%~3"
if "%ACTION%"=="" (
  echo Usage: cron_lock.cmd ^<status^|acquire^|release^> [task_id] [execution_id]
  exit /b 2
)
pushd "%~dp0.."
"%PYTHON_BIN%" -W default -m orchestration.event_dispatcher --state-dir "%STATE_DIR%" --lock-action "%ACTION%" --lock-task-id "%TASK_ID%" --lock-execution-id "%EXEC_ID%" --lock-owner-kind cron_fallback
set "RC=%ERRORLEVEL%"
popd
exit /b %RC%
