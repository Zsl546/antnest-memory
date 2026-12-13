# --- 蚁巢 PowerShell 源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，使用系统内置命令与 .NET 基础类型。
# 命名格式：函数使用 Verb-Noun；参数和局部变量使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：组织 run_neuro_task.ps1 的 PowerShell 实现
# 主要实现逻辑：按 PowerShell 管道和 AST/文件 API 顺序执行；函数前的说明解释局部输入、输出与副作用。
# 方案优势：参数化 PowerShell 脚本可直接调用系统 API，同时保留类型校验和结构化错误处理；
# 相比外部拼装命令字符串，显式参数和原生命令更容易审计、排错和跨 PowerShell 版本验证。
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("outbox", "maintenance", "scheduler")]
    [string]$Mode
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "config.ps1")
$project = $NB.ProjectRoot
$python = Join-Path $project ".venv\Scripts\python.exe"
$logDir = Join-Path "C:\neuro-brain-service\logs" "scheduled"
$pidDir = Join-Path "C:\neuro-brain-service" "pids"
New-Item -ItemType Directory -Force -Path $logDir, $pidDir | Out-Null

# PowerShell 定义说明：
# 注释版本：2026-12-13-v1
# 目的：计划任务被误触发或人工启动时，确认至少一个 Codex 会话租约仍有效。
# 输入：无；读取 NEURO_SESSION_LEASE_DIR 下的租约 JSON。
# 输出：存在 45 秒内心跳返回 true；目录或租约失效返回 false。
# 副作用：只读租约文件。
# 实现：逐个解析并比较 heartbeat_at，坏文件直接跳过。
# 优势：即使旧计划任务定义意外恢复，也不会在 Codex 未运行时执行 outbox 或维护写库。
function Test-ActiveSessionLease {
    $leaseRoot = $env:NEURO_SESSION_LEASE_DIR
    if ([string]::IsNullOrWhiteSpace($leaseRoot)) {
        $leaseRoot = 'C:\neuro-brain-service\leases'
    }
    if (-not (Test-Path -LiteralPath $leaseRoot)) {
        return $false
    }
    $now = [DateTimeOffset]::UtcNow
    foreach ($file in Get-ChildItem -LiteralPath $leaseRoot -Filter '*.json' -File -ErrorAction SilentlyContinue) {
        try {
            $lease = Get-Content -Raw -LiteralPath $file.FullName | ConvertFrom-Json
            $heartbeat = [DateTimeOffset]::FromUnixTimeSeconds([long]$lease.heartbeat_at)
            if (($now - $heartbeat).TotalSeconds -le 45) {
                return $true
            }
        }
        catch {
            continue
        }
    }
    return $false
}

$env:PYTHONPATH = $project
$env:PYTHONUTF8 = "1"
$env:NEURO_DB_PATH = Join-Path $project "data\memory.db"
$env:NEURO_VAULT_PATH = Join-Path $project "obsidian-vault"
$env:NEURO_LIBRARY_ROOT = Join-Path $project "data\knowledge-base"
$env:NEURO_ENABLE_HINDSIGHT = "1"
$env:NEURO_ENABLE_LORE = "1"
$env:NEURO_ENABLE_MOS = "1"
$env:NEURO_CYCLE_B_ON_OUTPUT = "1"

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：检查条件并返回可通过性（函数 `Test-PidFile`）
# 输入：`Path`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Test-Path`、`Get-Content`、`Get-Process`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、异常捕获与回退、返回结果。
# 优势：把检查条件封装成可复用函数，失败边界清楚；相比把断言写进长脚本，便于单独执行和定位回归。
function Test-PidFile {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) {
        return $false
    }
    try {
        $processId = [int](Get-Content -Raw -LiteralPath $Path)
        return $null -ne (Get-Process -Id $processId -ErrorAction SilentlyContinue)
    }
    catch {
        return $false
    }
}

if (-not (Test-ActiveSessionLease)) {
    $leaseLog = Join-Path $logDir 'lease-guard.log'
    Add-Content -Encoding UTF8 -LiteralPath $leaseLog -Value (
        '[{0}] REFUSED mode={1} reason=no_active_codex_session' -f
        (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Mode)
    exit 0
}

Push-Location $project
try {
    if ($Mode -eq "scheduler") {
        $pidPath = Join-Path $pidDir "scheduler.pid"
        if (Test-PidFile $pidPath) {
            Add-Content -Encoding UTF8 -LiteralPath (Join-Path $logDir "scheduler.log") -Value ("[{0}] scheduler already running" -f (Get-Date -Format "s:yyyy-MM-dd HH:mm:ss"))
            exit 0
        }
        $stdout = Join-Path $logDir "scheduler.stdout.log"
        $stderr = Join-Path $logDir "scheduler.stderr.log"
        $child = Start-Process -FilePath $python -ArgumentList @("-m", "orchestrator.scheduler", "--forever") -WorkingDirectory $project -WindowStyle Hidden -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr
        Set-Content -Encoding ASCII -LiteralPath $pidPath -Value $child.Id
        Add-Content -Encoding UTF8 -LiteralPath (Join-Path $logDir "scheduler.log") -Value ("[{0}] scheduler started pid={1}" -f (Get-Date -Format "s:yyyy-MM-dd HH:mm:ss"), $child.Id)
        exit 0
    }

    $log = Join-Path $logDir ("{0}.log" -f $Mode)
    Add-Content -Encoding UTF8 -LiteralPath $log -Value ("[{0}] start {1}" -f (Get-Date -Format "s:yyyy-MM-dd HH:mm:ss"), $Mode)
    if ($Mode -eq "outbox") {
        & $python -m orchestrator.outbox --once *>> $log
    }
    else {
        & $python -m orchestrator.scheduler --tick *>> $log
    }
    $code = $LASTEXITCODE
    Add-Content -Encoding UTF8 -LiteralPath $log -Value ("[{0}] finish {1} exit={2}" -f (Get-Date -Format "s:yyyy-MM-dd HH:mm:ss"), $Mode, $code)
    exit $code
}
finally {
    Pop-Location
}
