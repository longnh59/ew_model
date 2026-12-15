param(
    [switch]$Uninstall
)

$py = "C:\Program Files\LibreOffice\program\python.exe"
$script = "C:\Users\longph\.gemini\antigravity\scratch\dq_ew\live_lab\scheduler.py"
$workdir = "C:\Users\longph\.gemini\antigravity\scratch\dq_ew\live_lab"

$taskNames = @("DQ_EW_Daily_Batch_K01_K02", "DQ_EW_Metadata_K03", "DQ_EW_Governance_K04", "DQ_EW_Access_K05")

if ($Uninstall) {
    foreach ($name in $taskNames) {
        Unregister-ScheduledTask -TaskName $name -Confirm:$false -ErrorAction SilentlyContinue
        Write-Host "Removed task: $name"
    }
    exit 0
}

$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable

# 1. K-01/K-02: Nap & thu metric sau batch hang ngay luc 05:00
$a1 = New-ScheduledTaskAction -Execute $py -Argument "`"$script`" --mode daily" -WorkingDirectory $workdir
$t1 = New-ScheduledTaskTrigger -Daily -At 05:00
Register-ScheduledTask -TaskName "DQ_EW_Daily_Batch_K01_K02" -Action $a1 -Trigger $t1 -Settings $settings -Description "DQ Early Warning: ETL 6 tang + thu metric K-01/K-02 hang ngay" -Force | Out-Null

# 2. K-03: Thu metadata & heartbeat dinh ky moi 1 gio
$a2 = New-ScheduledTaskAction -Execute $py -Argument "`"$script`" --mode k03" -WorkingDirectory $workdir
$t2 = New-ScheduledTaskTrigger -Once -At (Get-Date).Date.AddHours(1) -RepetitionInterval (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName "DQ_EW_Metadata_K03" -Action $a2 -Trigger $t2 -Settings $settings -Description "DQ Early Warning: Kiem tra metadata & heartbeat K-03 moi gio" -Force | Out-Null

# 3. K-04: Kiem tra quan tri & Bo quy tac hang ngay luc 06:00
$a3 = New-ScheduledTaskAction -Execute $py -Argument "`"$script`" --mode k04" -WorkingDirectory $workdir
$t3 = New-ScheduledTaskTrigger -Daily -At 06:00
Register-ScheduledTask -TaskName "DQ_EW_Governance_K04" -Action $a3 -Trigger $t3 -Settings $settings -Description "DQ Early Warning: Kiem tra quan tri & Bo quy tac K-04 hang ngay" -Force | Out-Null

# 4. K-05: Thu luu luong truy cap theo gio (MET-28) moi 1 gio
$a4 = New-ScheduledTaskAction -Execute $py -Argument "`"$script`" --mode k05" -WorkingDirectory $workdir
$t4 = New-ScheduledTaskTrigger -Once -At (Get-Date).Date.AddHours(1) -RepetitionInterval (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName "DQ_EW_Access_K05" -Action $a4 -Trigger $t4 -Settings $settings -Description "DQ Early Warning: Thu luu luong truy cap theo gio MET-28 (K-05)" -Force | Out-Null

Get-ScheduledTask -TaskName "DQ_EW_*" | ForEach-Object {
    $info = Get-ScheduledTaskInfo -TaskName $_.TaskName
    [PSCustomObject]@{
        TaskName = $_.TaskName
        State = $_.State
        NextRunTime = $info.NextRunTime
    }
} | Format-Table -AutoSize
