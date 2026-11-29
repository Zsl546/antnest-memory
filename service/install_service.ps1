# --- 蚁巢 PowerShell 源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，使用系统内置命令与 .NET 基础类型。
# 命名格式：函数使用 Verb-Noun；参数和局部变量使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，使用系统内置命令与 .NET 基础类型。
# 主要实现逻辑：按 PowerShell 管道和 AST/文件 API 顺序执行；函数前的说明解释局部输入、输出与副作用。
# 方案优势：参数化 PowerShell 脚本可直接调用系统 API，同时保留类型校验和结构化错误处理；
# 相比外部拼装命令字符串，显式参数和原生命令更容易审计、排错和跨 PowerShell 版本验证。
$ErrorActionPreference = 'Stop'
$configPath = Join-Path $PSScriptRoot 'config.ps1'
if (-not (Test-Path -LiteralPath $configPath)) {
    throw "缺少 service\\config.ps1；请先运行仓库根目录的 Install-AntNest.cmd。"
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
