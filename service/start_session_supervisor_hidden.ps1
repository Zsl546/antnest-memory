# --- 蚁巢 PowerShell 源码说明 ---
# 注释版本：2026-12-13-v1
# 语言与运行环境：Windows PowerShell 5.1；由 Codex 的 neuro-brain MCP 桥接器按需调用。
# 命名格式：脚本参数与局部变量使用 PascalCase；固定路径从 config.ps1 读取。
# 文件目的：完全隐藏且脱离调用方进程作业地启动唯一的 Codex 会话监督器，并立即返回其 PID。
# 主要实现逻辑：读取统一配置 → 检查已有监督器 PID → 通过 Win32_Process.Create 创建固定虚拟环境 Python 进程 →
# 读取返回的 PID 并写启动审计日志。
# 方案优势：Codex MCP 宿主会把桥接进程放入 Windows 作业对象；普通子进程会随桥接结束后一起被回收。
# Win32_Process.Create 由 WMI/CIM 服务在本机会话中创建独立进程，不继承调用方的作业对象，
# 因此最后一个租约释放后的正常收口完全交给 session_supervisor.py 判断。
# 相比注册常驻计划任务，这既不会在 Windows 登录时自动启动服务，也能避免多个 Codex 会话互相关闭。
# 安全边界：只启动固定本机脚本，不接受任意命令、不读取记忆正文、不修改数据库；监督器日志由 Python 进程自行落盘。
param()

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "config.ps1")

$python = Join-Path $NB.ProjectRoot ".venv\Scripts\python.exe"
$supervisor = Join-Path $NB.ServiceRoot "session_supervisor.py"
$pidRoot = Join-Path $NB.ServiceRoot "pids"
$logRoot = Join-Path $NB.ServiceRoot "logs"
$pidFile = Join-Path $pidRoot "session_supervisor.pid"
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

# 使用单个命令行串明确固定解释器与固定脚本；两个路径都来自本脚本目录内的可信配置。
$commandLine = '"{0}" "{1}" --run' -f $python, $supervisor
try {
    # Win32_ProcessStartup 的 ShowWindow=0 对应 SW_HIDE，确保 WMI 创建的进程不出现控制台窗口。
    # 该对象只含可见性参数，不向命令行写入任何密码、令牌或记忆正文。
    $startup = New-CimInstance -ClassName Win32_ProcessStartup `
        -Property @{ ShowWindow = [uint16]0 } -ClientOnly
    $result = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine = $commandLine
        CurrentDirectory = $NB.ServiceRoot
        ProcessStartupInformation = $startup
    }
    if ($null -eq $result -or [int]$result.ReturnValue -ne 0) {
        $rc = if ($null -eq $result) { 'null' } else { [int]$result.ReturnValue }
        throw ("Win32_Process.Create 失败，ReturnValue={0}" -f $rc)
    }
    $launchedPid = [int]$result.ProcessId
} catch {
    # WMI 不可用时不退回会随桥接作业一起被回收的旧启动方式，直接让调用方看到失败；
    # MCP 桥接仍会进入降级模式，避免宿主因记忆服务启动失败而无法打开。
    $failureLine = "[{0}] LAUNCH_FAILED={1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $_.Exception.Message
    Add-Content -LiteralPath $launchLog -Encoding UTF8 -Value $failureLine
    throw
}

$line = "[{0}] LAUNCHED_PID={1} VIA=Win32_Process.Create" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $launchedPid
Add-Content -LiteralPath $launchLog -Value $line -Encoding UTF8
Write-Output ("STARTED_SUPERVISOR_PID={0}" -f $launchedPid)
