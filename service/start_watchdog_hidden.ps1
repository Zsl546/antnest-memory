# --- 蚁巢 PowerShell 源码说明 ---
# 注释版本：2026-12-04-v1
# 语言与运行环境：Windows PowerShell 5.1；由 Codex 的 neuro-brain MCP 桥接器按需调用。
# 命名格式：函数和无参数脚本使用 PascalCase/简短动作名；参数、变量使用 PascalCase。
# 文件目的：以完全隐藏的方式启动 watchdog.ps1 -Daemon，并立即返回守护进程 PID。
# 主要实现逻辑：读取统一路径配置 → 校验守护脚本 → 用 Start-Process 创建无窗口进程 →
# 把控制台输出写入独立日志 → 返回 PID 供 codex_bridge.py 审计。
# 设计取舍：Python 直接 Popen PowerShell 在 Windows 分离进程模式下曾出现子进程未成功存活；
# 改由 PowerShell 自身的 Start-Process 负责创建隐藏进程，更符合 Windows 进程模型。
# 安全边界：只启动本机固定路径的 watchdog.ps1，不执行外部参数、不访问网络、不修改数据库。

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'config.ps1')

$powershell = 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe'
$watchdog = Join-Path $NB.ServiceRoot 'watchdog.ps1'
$logRoot = Join-Path $NB.ServiceRoot 'logs'
$stdoutPath = Join-Path $logRoot 'watchdog.console.out.log'
$stderrPath = Join-Path $logRoot 'watchdog.console.err.log'
$launchLog = Join-Path $logRoot 'watchdog.launch.log'

if (-not (Test-Path -LiteralPath $watchdog)) {
    throw "watchdog.ps1 not found: $watchdog"
}

New-Item -ItemType Directory -Path $logRoot -Force | Out-Null

$arguments = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}" -Daemon' -f $watchdog
$process = Start-Process -FilePath $powershell `
    -ArgumentList $arguments `
    -WindowStyle Hidden `
    -RedirectStandardOutput $stdoutPath `
    -RedirectStandardError $stderrPath `
    -PassThru `
    -ErrorAction Stop

$launchLine = '[{0}] LAUNCHED_PID={1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $process.Id
Add-Content -LiteralPath $launchLog -Value $launchLine -Encoding UTF8
Write-Output ("STARTED_WATCHDOG_PID={0}" -f $process.Id)
