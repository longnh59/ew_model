param(
    [int]$Port = 8765,
    [string]$DbDir = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RepoRoot

if (-not $DbDir) {
    $DbDir = Join-Path $RepoRoot "datamind_deploy\.demo_data"
}

$py = (Get-Command python -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1)
if (-not $py -and (Test-Path "C:\Program Files\LibreOffice\program\python.exe")) {
    $py = "C:\Program Files\LibreOffice\program\python.exe"
}
if (-not $py) {
    Write-Error "Không tìm thấy Python 3.11+ trên máy. Vui lòng cài đặt Python trước khi chạy."
    exit 1
}

Write-Host "============================================================"
Write-Host " EW Model SP-18.1 — OpenMetadata-First Operator Workspace"
Write-Host " (Giao diện vận hành chính thức duy nhất; live_lab chỉ dùng nghiên cứu/test)"
Write-Host " URL:    http://127.0.0.1:$Port/"
Write-Host " Health: http://127.0.0.1:$Port/health"
Write-Host " DB Dir: $DbDir (Persistent SQLite)"
Write-Host " Nhấn Ctrl+C để dừng ứng dụng."
Write-Host "============================================================"

& $py "datamind_deploy\om_workspace_server.py" --mode spm05 --host 127.0.0.1 --port $Port --db-dir $DbDir --enable-scheduler
