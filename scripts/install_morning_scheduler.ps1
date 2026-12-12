param(
    [string]$TaskName = "CareerAutopilotMorning8AM",
    [string]$AtTime = "08:00"
)

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$RepoRoot = $PSScriptRoot | Split-Path -Parent
$BatPath = Join-Path $RepoRoot "scripts\run_morning_autopilot.bat"

if (-not (Test-Path $BatPath)) {
    Write-Error "Morning batch script not found at $BatPath"
    exit 1
}

$Action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c `"$BatPath`"" -WorkingDirectory $RepoRoot
$Trigger = New-ScheduledTaskTrigger -Daily -At $AtTime
$Settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 1)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Career Autopilot daily 08:00 morning job radar and Drive sync (catches up on wake)." `
    -Force | Out-Null

if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) {
    Write-Error "Failed to register scheduled task $TaskName"
    exit $LASTEXITCODE
}

Write-Output "Registered scheduled task '$TaskName' -> $BatPath at $AtTime (StartWhenAvailable=True)."
schtasks /Query /TN $TaskName /V /FO LIST
exit $LASTEXITCODE
