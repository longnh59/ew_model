<#
.SYNOPSIS
    Đăng ký Self-hosted Runner cho longnh59/ew_model với cấu hình cách ly (ORCH-01).
.DESCRIPTION
    Chủ sở hữu repository lấy Registration Token ngắn hạn (hết hạn sau 1 giờ) tại:
    https://github.com/longnh59/ew_model/settings/actions/runners/new
    rồi truyền qua biến môi trường GH_RUNNER_REG_TOKEN (không lưu token ra đĩa/Git).
#>
param(
    [string]$RunnerRoot = "C:\Users\longph\.gemini\antigravity\scratch\dq_ew_runner",
    [string]$RepoUrl = "https://github.com/longnh59/ew_model",
    [string]$RunnerName = "ew-model-orch-local-win",
    [string]$Labels = "ew-model-orch,isolated"
)

$ErrorActionPreference = "Stop"

if ($RepoUrl -ne "https://github.com/longnh59/ew_model") {
    throw "Chỉ cho phép đăng ký cho repository https://github.com/longnh59/ew_model"
}

$token = $env:GH_RUNNER_REG_TOKEN
if ([string]::IsNullOrWhiteSpace($token)) {
    throw "Thiếu biến môi trường GH_RUNNER_REG_TOKEN. Hãy đặt tạm thời trong phiên PowerShell rồi chạy lại."
}

$runnerDir = Join-Path $RunnerRoot "runner"
$workDir = Join-Path $RunnerRoot "work"
$configCmd = Join-Path $runnerDir "config.cmd"
if (-not (Test-Path $configCmd)) {
    throw "Không tìm thấy $configCmd. Hãy chạy setup_isolated_runner.ps1 trước."
}

Push-Location $runnerDir
try {
    & $configCmd `
        --url $RepoUrl `
        --token $token `
        --name $RunnerName `
        --labels $Labels `
        --work $workDir `
        --unattended `
        --replace
    if ($LASTEXITCODE -ne 0) {
        throw "Đăng ký runner thất bại (exit=$LASTEXITCODE)"
    }
    Write-Host "Đăng ký self-hosted runner thành công với nhãn: self-hosted,windows,$Labels"
} finally {
    # Xóa token khỏi phiên hiện tại ngay sau khi đăng ký
    Remove-Item Env:\GH_RUNNER_REG_TOKEN -ErrorAction SilentlyContinue
    Pop-Location
}
