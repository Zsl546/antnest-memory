# Install the local Neuro-Brain resident service (no WorkBuddy session dependency).
# Triggers: at logon + every 5 min (restarts daemon if it died). No execution time limit.
$ErrorActionPreference = 'Stop'
$configPath = Join-Path $PSScriptRoot 'config.ps1'
if (-not (Test-Path -LiteralPath $configPath)) {
    throw "缺少 service\\config.ps1；请先运行 installer\\Install-NeuroBrain.cmd。"
}
. $configPath

$ps     = 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe'
$script = Join-Path $NB.ServiceRoot 'watchdog.ps1'
if (-not (Test-Path $script)) { throw "watchdog.ps1 not found: $script" }

$action  = New-ScheduledTaskAction -Execute $ps `
           -Argument ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}" -Daemon' -f $script)
$tLogon  = New-ScheduledTaskTrigger -AtLogOn
$tRepeat = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
           -RepetitionInterval (New-TimeSpan -Minutes 5) `
           -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew `
            -StartWhenAvailable `
            -ExecutionTimeLimit ([TimeSpan]::Zero) `
            -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)

Stop-ScheduledTask -TaskName $NB.TaskName -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $NB.TaskName -Confirm:$false -ErrorAction SilentlyContinue

try {
    Register-ScheduledTask -TaskName $NB.TaskName `
        -Description 'Local Neuro-Brain resident daemon (standalone). Keeps 5 services alive.' `
        -Action $action -Trigger @($tLogon, $tRepeat) -Settings $settings `
        -RunLevel Highest -Force -ErrorAction Stop | Out-Null
    Write-Host "REGISTERED $($NB.TaskName) (Highest)"
} catch {
    Register-ScheduledTask -TaskName $NB.TaskName `
        -Description 'Local Neuro-Brain resident daemon (standalone). Keeps 5 services alive.' `
        -Action $action -Trigger @($tLogon, $tRepeat) -Settings $settings `
        -Force | Out-Null
    Write-Host "REGISTERED $($NB.TaskName) (Limited, Highest unavailable)"
}

Start-ScheduledTask -TaskName $NB.TaskName
Write-Host "STARTED $($NB.TaskName)"
Get-ScheduledTask -TaskName $NB.TaskName | Select-Object TaskName, State | Format-Table -AutoSize
