# Remove the local Neuro-Brain scheduled task (does NOT stop running services).
$ErrorActionPreference = 'Stop'
$configPath = Join-Path $PSScriptRoot 'config.ps1'
if (-not (Test-Path -LiteralPath $configPath)) {
    Write-Host 'config.ps1 不存在，尝试按默认任务名卸载。'
    $NB = @{ TaskName = 'NeuroBrainWatchdog' }
} else {
    . $configPath
}

$t = Get-ScheduledTask -TaskName $NB.TaskName -ErrorAction SilentlyContinue
if ($t) {
    Unregister-ScheduledTask -TaskName $NB.TaskName -Confirm:$false
    Write-Host "REMOVED $($NB.TaskName)"
} else {
    Write-Host "NOT FOUND $($NB.TaskName) (nothing to do)"
}
Write-Host 'NOTE: running service processes are left untouched.'
