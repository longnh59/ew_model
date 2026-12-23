<#
.SYNOPSIS
    Khởi động Self-hosted Runner cục bộ trong môi trường biến cách ly fail-closed (ORCH-01 R02).
.DESCRIPTION
    - F06: Chặn chạy với quyền Administrator/SYSTEM, lọc sạch biến môi trường production/secret,
      và kiểm tra worktree mã dispatcher hoàn toàn sạch (cùng commit đã ghim nếu cấu hình).
    - Không dùng worktree có thay đổi chưa được xác minh.
    - Khi khởi động lại sau mất mạng hoặc crash, chạy 1 lượt catch-up quét sự kiện tồn đọng
      (an toàn nhờ event_id ledger và execution lock dùng chung với cron 15 phút).
#>
param(
    [string]$RunnerRoot = "C:\Users\longph\.gemini\antigravity\scratch\dq_ew_runner",
    [string]$ControlRepo = "C:\Users\longph\.gemini\antigravity\scratch\dq_ew_control",
    [string]$DispatcherRoot = "C:\Users\longph\.gemini\antigravity\scratch\dq_ew_runner\dispatcher_clean",
    [string]$ExpectedDispatcherCommit = "",
    [string]$PolicyFile = "C:\Users\longph\.gemini\config\sidecars\ew-model-github-task-watcher\approvals.json",
    [string]$PythonBin = "C:\Program Files\LibreOffice\program\python.exe",
    [switch]$CatchUpDryRun
)

$ErrorActionPreference = "Stop"

# F06: Chặn chạy với quyền quản trị viên (fail closed)
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if ($principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw "F06 FAIL-CLOSED: Từ chối khởi chạy runner bằng quyền Administrator."
}

# F06: Xác minh mã dispatcher tồn tại, sạch và khớp commit đã ghim
if (-not (Test-Path $DispatcherRoot)) {
    throw "F06 FAIL-CLOSED: Thư mục mã dispatcher sạch chưa tồn tại: $DispatcherRoot"
}
$dirty = & git -C $DispatcherRoot status --porcelain --untracked-files=all
if ($LASTEXITCODE -ne 0 -or -not [string]::IsNullOrWhiteSpace(($dirty -join ""))) {
    throw "F06 FAIL-CLOSED: Không được chạy mã dispatcher từ worktree có thay đổi chưa được xác minh ($DispatcherRoot)."
}
if (-not [string]::IsNullOrWhiteSpace($ExpectedDispatcherCommit)) {
    $actualHead = (& git -C $DispatcherRoot rev-parse --verify HEAD).Trim()
    if ($actualHead -ne $ExpectedDispatcherCommit.Trim()) {
        throw "F06 FAIL-CLOSED: HEAD dispatcher ($actualHead) không khớp commit đã ghim ($ExpectedDispatcherCommit)."
    }
}

# Lọc sạch biến môi trường production và secret (Req 12 & F06)
$scrubPrefixes = @(
    "PROD_", "PRODUCTION_", "DATABASE_URL", "PGPASSWORD", "PGHOST", "PGUSER", "PGDATABASE",
    "SMTP_", "WEBHOOK_", "KAFKA_", "AWS_", "AZURE_", "GCP_", "GOOGLE_APPLICATION_CREDENTIALS",
    "OPENAI_", "ANTHROPIC_", "LLM_", "OM_JWT", "OPENMETADATA_", "GH_RUNNER_REG_TOKEN",
    "GITHUB_TOKEN", "GH_TOKEN", "RUNNER_TOKEN"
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

$agyDir = Join-Path $env:LOCALAPPDATA "agy\bin"
if ((Test-Path (Join-Path $agyDir "agy.exe")) -and ($env:PATH -notlike "*$agyDir*")) {
    $env:PATH = "$agyDir;$env:PATH"
}

$stateDir = Join-Path $RunnerRoot "state"
New-Item -ItemType Directory -Force -Path $stateDir | Out-Null

# Bước phục hồi sau runner restart: quét sự kiện bị lỡ trong lúc runner ngoại tuyến
Write-Host "[ORCH-01] Chạy lượt catch-up sau khởi động (fail-closed isolation)..."
$catchUpArgs = @(
    "-W", "default",
    "-m", "orchestration.event_dispatcher",
    "--require-isolated",
    "--dispatcher-root", $DispatcherRoot,
    "--control-repo", $ControlRepo,
    "--state-dir", $stateDir,
    "--policy-file", $PolicyFile
)
if (-not [string]::IsNullOrWhiteSpace($ExpectedDispatcherCommit)) {
    $catchUpArgs += @("--expected-dispatcher-commit", $ExpectedDispatcherCommit)
}
if ($CatchUpDryRun) {
    $catchUpArgs += "--dry-run"
}
Push-Location $DispatcherRoot
try {
    & $PythonBin @catchUpArgs
    if ($LASTEXITCODE -eq 4) {
        throw "F06 FAIL-CLOSED: Vi phạm điều kiện cách ly hoặc worktree dispatcher bẩn."
    }
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "[ORCH-01] Lượt catch-up trả mã $LASTEXITCODE (ví dụ mất mạng); cron 15 phút vẫn là fallback dùng chung khóa."
    }
} finally {
    Pop-Location
}

$runnerDir = Join-Path $RunnerRoot "runner"
$runCmd = Join-Path $runnerDir "run.cmd"
if (-not (Test-Path (Join-Path $runnerDir ".runner"))) {
    throw "Runner chưa được đăng ký (.runner chưa tồn tại). Hãy chạy register_runner.ps1 với GH_RUNNER_REG_TOKEN trên terminal cục bộ."
}

Write-Host "[ORCH-01] Khởi động GitHub Actions Self-hosted Runner trong môi trường cách ly..."
Push-Location $runnerDir
try {
    & $runCmd
} finally {
    Pop-Location
}
