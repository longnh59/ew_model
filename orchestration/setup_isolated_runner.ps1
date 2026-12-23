<#
.SYNOPSIS
    Thiết lập thư mục cách ly cho GitHub Actions Self-hosted Runner cục bộ (ORCH-01).
.DESCRIPTION
    Tải gói actions/runner chính thức, xác minh SHA-256, giải nén vào thư mục cô lập
    ngoài repository Git, tuyệt đối không lưu registration token hay bí mật.
#>
param(
    [string]$RunnerRoot = "C:\Users\longph\.gemini\antigravity\scratch\dq_ew_runner",
    [string]$RunnerVersion = "2.339.1",
    [string]$ExpectedSha256 = "f9db00513c1fd98332b2a58c3a4ddc9598074e90f729f465c71a3057048ec54d"
)

$ErrorActionPreference = "Stop"

$dirs = @(
    $RunnerRoot,
    (Join-Path $RunnerRoot "download"),
    (Join-Path $RunnerRoot "runner"),
    (Join-Path $RunnerRoot "work"),
    (Join-Path $RunnerRoot "state"),
    (Join-Path $RunnerRoot "logs"),
    (Join-Path $RunnerRoot "locks")
)
foreach ($d in $dirs) {
    if (-not (Test-Path $d)) {
        New-Item -ItemType Directory -Force -Path $d | Out-Null
    }
}

$zipName = "actions-runner-win-x64-$RunnerVersion.zip"
$zipPath = Join-Path (Join-Path $RunnerRoot "download") $zipName
$url = "https://github.com/actions/runner/releases/download/v$RunnerVersion/$zipName"

if (-not (Test-Path $zipPath)) {
    Write-Host "Đang tải $url ..."
    & curl.exe -4 -fSL --retry 2 --connect-timeout 20 -o $zipPath $url
    if ($LASTEXITCODE -ne 0) {
        throw "Tải actions/runner thất bại (exit=$LASTEXITCODE)"
    }
}

$actualSha = (Get-FileHash -Path $zipPath -Algorithm SHA256).Hash.ToLower()
if ($actualSha -ne $ExpectedSha256.ToLower()) {
    Remove-Item -Path $zipPath -Force
    throw "Sai lệch SHA-256 cho $zipName (actual=$actualSha, expected=$ExpectedSha256)"
}
Write-Host "Xác minh SHA-256 thành công: $actualSha"

$runnerDir = Join-Path $RunnerRoot "runner"
if (-not (Test-Path (Join-Path $runnerDir "config.cmd"))) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::ExtractToDirectory($zipPath, $runnerDir)
    Write-Host "Đã giải nén runner vào $runnerDir"
} else {
    Write-Host "Runner đã tồn tại tại $runnerDir"
}

$listener = Join-Path $runnerDir "bin\Runner.Listener.exe"
if (Test-Path $listener) {
    $ver = & $listener --version
    Write-Host "Runner.Listener version: $ver"
}
