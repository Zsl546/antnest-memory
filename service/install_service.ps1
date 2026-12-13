# --- 蚁巢 PowerShell 源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，使用系统内置命令与 .NET 基础类型。
# 命名格式：函数使用 Verb-Noun；参数和局部变量使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：登记蚁巢看门狗计划任务，供人工排障调用；系统默认由 Codex MCP 桥接按需启动。
# 主要实现逻辑：按 PowerShell 管道和 AST/文件 API 顺序执行；函数前的说明解释局部输入、输出与副作用。
# 方案优势：参数化 PowerShell 脚本可直接调用系统 API，同时保留类型校验和结构化错误处理；
# 相比外部拼装命令字符串，显式参数和原生命令更容易审计、排错和跨 PowerShell 版本验证。
# On-demand mode: the task definition remains available for manual recovery, but the task
# is disabled so Docker Desktop and the watchdog never start at sign-in or every 5 minutes.
# codex_bridge.py launches start_watchdog_hidden.ps1 when Codex starts the memory MCP.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'config.ps1')

New-Item -ItemType Directory -Force -Path $NB.LeaseRoot | Out-Null

# 统一迁移：旧版本曾注册三个自动写库/启动任务。新架构由 Codex 会话监督器统一调度，
# 因此安装阶段必须删除旧触发器，避免“Codex 已关闭但 scheduler/outbox 仍在运行”。
foreach ($taskName in @('NeuroBrainMaintenance', 'NeuroBrainOutbox', 'NeuroBrainScheduler')) {
    Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "REMOVED AUTO TASK $taskName"
}

$ps     = 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe'
$script = Join-Path $NB.ServiceRoot 'watchdog.ps1'
if (-not (Test-Path $script)) { throw "watchdog.ps1 not found: $script" }

$action  = New-ScheduledTaskAction -Execute $ps `
           -Argument ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}" -Daemon' -f $script)
# Windows 的任务注册 API 不接受空触发器集合。这里保留一个定义用于兼容注册，
# 注册后立即禁用整个任务，因此登录事件不会真正启动它，也不会恢复每 5 分钟巡检。
$tLogon = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew `
            -StartWhenAvailable `
            -ExecutionTimeLimit ([TimeSpan]::Zero) `
            -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)

Stop-ScheduledTask -TaskName $NB.TaskName -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $NB.TaskName -Confirm:$false -ErrorAction SilentlyContinue

try {
    Register-ScheduledTask -TaskName $NB.TaskName `
        -Description 'Manual recovery task for the on-demand AntNest watchdog. Auto-start is disabled.' `
        -Action $action -Trigger $tLogon -Settings $settings `
        -RunLevel Highest -Force -ErrorAction Stop | Out-Null
    Write-Host "REGISTERED $($NB.TaskName) (Highest, disabled/manual)"
} catch {
    Register-ScheduledTask -TaskName $NB.TaskName `
        -Description 'Manual recovery task for the on-demand AntNest watchdog. Auto-start is disabled.' `
        -Action $action -Trigger $tLogon -Settings $settings `
        -Force | Out-Null
    Write-Host "REGISTERED $($NB.TaskName) (Limited, disabled/manual)"
}

Disable-ScheduledTask -TaskName $NB.TaskName -ErrorAction SilentlyContinue | Out-Null
Write-Host "AUTO-START DISABLED $($NB.TaskName)"
Get-ScheduledTask -TaskName $NB.TaskName | Select-Object TaskName, State | Format-Table -AutoSize
