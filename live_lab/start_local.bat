@echo off
title DQ Early Warning - Local Config UI (Port 8765)
cd /d "C:\Users\longph\.gemini\antigravity\scratch\dq_ew\live_lab"
echo Starting DQ Early Warning Local Server at http://127.0.0.1:8765 ...
start "" "http://127.0.0.1:8765"
"C:\Program Files\LibreOffice\program\python.exe" "C:\Users\longph\.gemini\antigravity\scratch\dq_ew\live_lab\web_app.py" --host 127.0.0.1 --port 8765
pause
