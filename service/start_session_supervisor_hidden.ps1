# --- 蚁巢 PowerShell 源码说明 ---
# 注释版本：2026-12-13-v1
# 语言与运行环境：Windows PowerShell 5.1；由 Codex 的 neuro-brain MCP 桥接器按需调用。
# 命名格式：脚本参数与局部变量使用 PascalCase；固定路径从 config.ps1 读取。
# 文件目的：完全隐藏地启动唯一的 Codex 会话监督器，并立即返回其 PID。
# 主要实现逻辑：读取统一配置 → 检查已有监督器 PID → 用固定虚拟环境 Python 启动 supervise →
# 使用 Start-Process 隐藏窗口并重定向标准输出 → 写启动审计日志。
# 方案优势：不必把监督器注册为系统计划任务；Codex 会话出现时才会创建，互斥量再保证全局单实例。
# 安全边界：只启动固定本机脚本，不接受任意命令、不读取记忆正文、不修改数据库。
param()

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "config.ps1")

$python = Join-Path $NB.ProjectRoot ".venv\Scripts\python.exe"
$supervisor = Join-Path $NB.ServiceRoot "session_supervisor.py"
$pidRoot = Join-Path $NB.ServiceRoot "pids"
$logRoot = Join-Path $NB.ServiceRoot "logs"
$pidFile = Join-Path $pidRoot "session_supervisor.pid"
$stdoutPath = Join-Path $logRoot "session_supervisor.stdout.log"
$stderrPath = Join-Path $logRoot "session_supervisor.stderr.log"
$launchLog = Join-Path $logRoot "session_supervisor.launch.log"

if (-not (Test-Path -LiteralPath $python)) {
    throw "Python interpreter not found: $python"
}
if (-not (Test-Path -LiteralPath $supervisor)) {
    throw "Session supervisor not found: $supervisor"
}

New-Item -ItemType Directory -Force -Path $pidRoot, $logRoot | Out-Null

if (Test-Path -LiteralPath $pidFile) {
    $existing = 0
    if ([int]::TryParse((Get-Content -Raw -LiteralPath $pidFile).Trim(), [ref]$existing) -and
        (Get-Process -Id $existing -ErrorAction SilentlyContinue)) {
        Add-Content -LiteralPath $launchLog -Encoding UTF8 `
            -Value ("[{0}] ALREADY_RUNNING_PID={1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $existing)
        Write-Output ("EXISTING_SUPERVISOR_PID={0}" -f $existing)
        exit 0
    }
}

$arguments = '"{0}" --run' -f $supervisor
$process = Start-Process -FilePath $python `
    -ArgumentList $arguments `
    -WorkingDirectory $NB.ServiceRoot `
    -WindowStyle Hidden `
    -RedirectStandardOutput $stdoutPath `
    -RedirectStandardError $stderrPath `
    -PassThru `
    -ErrorAction Stop

$line = "[{0}] LAUNCHED_PID={1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $process.Id
Add-Content -LiteralPath $launchLog -Value $line -Encoding UTF8
Write-Output ("STARTED_SUPERVISOR_PID={0}" -f $process.Id)
