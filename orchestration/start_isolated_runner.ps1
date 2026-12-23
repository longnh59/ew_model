<#
.SYNOPSIS
    Khởi động Self-hosted Runner cục bộ trong môi trường biến cách ly (ORCH-01).
.DESCRIPTION
    - Lọc sạch biến môi trường production/secret trước khi chạy.
    - Không chạy với quyền Administrator/SYSTEM.
    - Khi khởi động lại sau mất mạng hoặc crash, chạy 1 lượt catch-up quét sự kiện tồn đọng
      (an toàn nhờ event_id ledger và execution lock) trước khi vào vòng lắng nghe GitHub.
#>
param(
    [string]$RunnerRoot = "C:\Users\longph\.gemini\antigravity\scratch\dq_ew_runner",
    [string]$ControlRepo = "C:\Users\longph\.gemini\antigravity\scratch\dq_ew_control",
    [string]$DispatcherRoot = "C:\Users\longph\.gemini\antigravity\scratch\dq_ew_worktrees\ORCH-01",
    [string]$PolicyFile = "C:\Users\longph\.gemini\config\sidecars\ew-model-github-task-watcher\approvals.json",
    [string]$PythonBin = "C:\Program Files\LibreOffice\program\python.exe",
    [switch]$CatchUpDryRun
)

$ErrorActionPreference = "Stop"

# Chặn chạy với quyền quản trị viên để hạn chế bán kính ảnh hưởng (Req 2)
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "Từ chối khởi chạy runner bằng quyền Administrator. Hãy chạy bằng tài khoản người dùng chuẩn."
}

# Lọc sạch biến môi trường production và secret (Req 12)
$scrubPrefixes = @(
    "PROD_", "PRODUCTION_", "DATABASE_URL", "PGPASSWORD", "PGHOST", "PGUSER", "PGDATABASE",
    "SMTP_", "WEBHOOK_", "KAFKA_", "AWS_", "AZURE_", "GCP_", "GOOGLE_APPLICATION_CREDENTIALS",
    "OPENAI_", "ANTHROPIC_", "LLM_", "OM_JWT", "OPENMETADATA_", "GH_RUNNER_REG_TOKEN"
)
Get-ChildItem Env: | ForEach-Object {
    $name = $_.Name.ToUpperInvariant()
    $shouldRemove = $false
    foreach ($p in $scrubPrefixes) {
        if ($name.StartsWith($p)) { $shouldRemove = $true; break }
    }
    if ($name.EndsWith("_SECRET") -or $name.EndsWith("_PASSWORD") -or $name.EndsWith("_API_KEY")) {
        $shouldRemove = $true
    }
    if ($shouldRemove) {
        Remove-Item "Env:\$($_.Name)" -ErrorAction SilentlyContinue
    }
}

$env:EW_ORCH_ISOLATED = "1"
$env:EW_PRODUCTION_ACCESS = "0"

# Bổ sung thư mục agy CLI vào PATH cục bộ nếu đã cài
$agyDir = Join-Path $env:LOCALAPPDATA "agy\bin"
if ((Test-Path (Join-Path $agyDir "agy.exe")) -and ($env:PATH -notlike "*$agyDir*")) {
    $env:PATH = "$agyDir;$env:PATH"
}

$stateDir = Join-Path $RunnerRoot "state"
New-Item -ItemType Directory -Force -Path $stateDir | Out-Null

# Bước phục hồi sau runner restart: quét sự kiện bị lỡ trong lúc runner ngoại tuyến
Write-Host "[ORCH-01] Chạy lượt catch-up sau khởi động..."
$catchUpArgs = @(
    "-W", "default",
    "-m", "orchestration.event_dispatcher",
    "--control-repo", $ControlRepo,
    "--state-dir", $stateDir,
    "--policy-file", $PolicyFile
)
if ($CatchUpDryRun) {
    $catchUpArgs += "--dry-run"
}
Push-Location $DispatcherRoot
try {
    & $PythonBin @catchUpArgs
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "[ORCH-01] Lượt catch-up trả mã $LASTEXITCODE (ví dụ mất mạng); sẽ tiếp tục lắng nghe và cron 15 phút vẫn là fallback."
    }
} finally {
    Pop-Location
}

$runnerDir = Join-Path $RunnerRoot "runner"
$runCmd = Join-Path $runnerDir "run.cmd"
if (-not (Test-Path (Join-Path $runnerDir ".runner"))) {
    throw "Runner chưa được đăng ký (.runner chưa tồn tại). Hãy chạy register_runner.ps1 với GH_RUNNER_REG_TOKEN."
}

Write-Host "[ORCH-01] Khởi động GitHub Actions Self-hosted Runner trong môi trường cách ly..."
Push-Location $runnerDir
try {
    & $runCmd
} finally {
    Pop-Location
}
