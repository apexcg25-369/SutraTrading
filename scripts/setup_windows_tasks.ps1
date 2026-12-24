# SutraFlow v2.9 — Register Windows Task Scheduler Jobs
# Run in PowerShell from the 01_TRADING directory.

param(
    [string]$ProjectDir = (Split-Path -Parent $PSScriptRoot),
    [string]$PythonExe = "python"
)

$ResearchScript = Join-Path $ProjectDir "engine\research_loop.py"
$DigestScript   = Join-Path $ProjectDir "engine\morning_digest.py"

$A1 = New-ScheduledTaskAction -Execute $PythonExe -Argument "`"$ResearchScript`"" -WorkingDirectory $ProjectDir
$T1 = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "02:00AM"
Register-ScheduledTask -TaskName "SutraFlow_Nightly_Research_Loop" -Action $A1 -Trigger $T1 -Force | Out-Null

$A2 = New-ScheduledTaskAction -Execute $PythonExe -Argument "`"$DigestScript`"" -WorkingDirectory $ProjectDir
$T2 = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At "06:00AM"
Register-ScheduledTask -TaskName "SutraFlow_Morning_Digest" -Action $A2 -Trigger $T2 -Force | Out-Null

Write-Host "[OK] Registered SutraFlow_Nightly_Research_Loop (02:00) and SutraFlow_Morning_Digest (06:00)."
