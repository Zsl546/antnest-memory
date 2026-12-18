# --- 蚁巢 PowerShell 源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，使用系统内置命令与 .NET 基础类型。
# 命名格式：函数使用 Verb-Noun；参数和局部变量使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：Neuro-Brain resident watchdog (standalone, no WorkBuddy session dependency).
# 主要实现逻辑：按 PowerShell 管道和 AST/文件 API 顺序执行；函数前的说明解释局部输入、输出与副作用。
# 方案优势：参数化 PowerShell 脚本可直接调用系统 API，同时保留类型校验和结构化错误处理；
# 相比外部拼装命令字符串，显式参数和原生命令更容易审计、排错和跨 PowerShell 版本验证。
# Neuro-Brain resident watchdog (standalone, no WorkBuddy session dependency).
# Default: single check. -Daemon: keep parent alive, self-heal every 5 minutes.
param([switch]$Daemon)
$ErrorActionPreference = 'Continue'
. (Join-Path $PSScriptRoot 'config.ps1')

$root     = $NB.ProjectRoot
$venv     = Join-Path $root '.venvs'
$pidRoot  = Join-Path $NB.ServiceRoot 'pids'
$logRoot  = Join-Path $NB.ServiceRoot 'logs'
$modelDir = Join-Path $root 'models\minilm-onnx'
$onnx     = Join-Path $modelDir 'onnx\model_quantized.onnx'
New-Item -ItemType Directory -Path $pidRoot -Force | Out-Null
New-Item -ItemType Directory -Path $logRoot -Force | Out-Null
$logFile = Join-Path $logRoot 'watchdog.log'
$maintenanceFlag = Join-Path $pidRoot 'maintenance.lock'

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Log` 对应的单一 PowerShell 职责
# 输入：`msg`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Get-Date`、`Add-Content`、`Write-Output`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Log([string]$msg) {
    $line = '[{0}] {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $msg
    Add-Content -Path $logFile -Value $line -Encoding ASCII
    Write-Output $line
}

# PowerShell 定义说明：
# 注释版本：2026-12-13-v1
# 目的：读取 Codex 会话租约，判断 watchdog 是否仍有启动依据。
# 输入：无；通过 NEURO_REQUIRE_SESSION_LEASE 和 NEURO_SESSION_LEASE_DIR 获取约束。
# 输出：启用租约约束时存在 45 秒内心跳返回 true；未启用约束时返回 true 以兼容人工排障。
# 副作用：只读 leases 目录，不修改数据库、容器或进程。
# 实现：逐个解析 JSON，坏文件跳过；任一新鲜心跳即可维持共享依赖。
# 优势：即使会话监督器异常退出，watchdog 也不会在 Codex 全部关闭后永久存活。
function Test-ActiveSessionLease {
    if ($env:NEURO_REQUIRE_SESSION_LEASE -ne '1') {
        return $true
    }
    $leaseRoot = $env:NEURO_SESSION_LEASE_DIR
    if ([string]::IsNullOrWhiteSpace($leaseRoot) -or -not (Test-Path -LiteralPath $leaseRoot)) {
        return $false
    }
    $now = [DateTimeOffset]::UtcNow
    foreach ($file in Get-ChildItem -LiteralPath $leaseRoot -Filter '*.json' -File -ErrorAction SilentlyContinue) {
        try {
            $lease = Get-Content -Raw -LiteralPath $file.FullName | ConvertFrom-Json
            $bridgePid = 0
            $parentPid = 0
            [void][int]::TryParse([string]$lease.bridge_pid, [ref]$bridgePid)
            [void][int]::TryParse([string]$lease.parent_pid, [ref]$parentPid)
            if ($bridgePid -le 0 -and $parentPid -gt 0) {
                if (Get-Process -Id $parentPid -ErrorAction SilentlyContinue) {
                    return $true
                }
                continue
            }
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

# Global single-instance guard. This also prevents bridge-triggered duplicate
# daemons from racing the process-list check below.
$mutex = [System.Threading.Mutex]::new($false, 'Global\NeuroBrainWatchdog')
if (-not $mutex.WaitOne(0)) {
    Log 'EXIT   duplicate watchdog mutex is already held'
    return
}
[System.IO.File]::WriteAllText((Join-Path $pidRoot 'watchdog.pid'), "$PID")

# 监督器负责首次启动；若启动时已经没有活动 Codex 租约，立即退出，避免手动或旧任务误拉起。
if (-not (Test-ActiveSessionLease)) {
    Log 'EXIT   no active Codex session lease'
    return
}

# All service-specific env vars; cleared before every start to prevent cross-contamination
$ownedVars = @(
    'https_proxy','http_proxy','HTTPS_PROXY','HTTP_PROXY','ALL_PROXY','NO_PROXY','PYTHONUTF8','PYTHONIOENCODING',
    'HINDSIGHT_API_LLM_PROVIDER','HINDSIGHT_API_EMBEDDINGS_PROVIDER','HINDSIGHT_API_RERANKER_PROVIDER',
    'HINDSIGHT_API_EMBEDDINGS_ONNX_MODEL_PATH','HINDSIGHT_API_EMBEDDINGS_ONNX_TOKENIZER_NAME_OR_PATH',
    'HINDSIGHT_API_EMBEDDINGS_ONNX_DIMENSIONS','HINDSIGHT_API_EMBEDDINGS_ONNX_MAX_TOKENS',
    'HINDSIGHT_API_EMBEDDINGS_ONNX_POOLING','HF_HUB_OFFLINE','HINDSIGHT_URL',
    'LORE_PORT','LORE_ENRICHMENT_ENABLED','LORE_FACT_EXTRACTION','LORE_CLASSIFY',
    'LORE_KNOWLEDGE_GRAPH','LORE_GRAPH_EXTRACTION_ENABLED','LORE_API_KEY','LORE_LLM_API_KEY','DATABASE_URL',
    'OPENAI_API_KEY','OPENAI_API_BASE','MEMRADER_API_BASE','MEMRADER_MODEL','MEMREADER_GENERAL_MODEL',
    'MOS_CHAT_MODEL','MOS_EMBEDDER_MODEL','ENABLE_INTERNET','TRANSFORMERS_OFFLINE',
    'NEO4J_URI','NEO4J_USER','NEO4J_PASSWORD','NEO4J_DB_NAME','EMBEDDING_DIMENSION','QDRANT_URL'
)

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：启动服务或执行主流程（函数 `Start-Svc`）
# 输入：`Name`（Object）、`Exe`（Object）、`ProcArgs`（Object）、`WorkDir`（Object）、`EnvMap`（Object）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Join-Path`、`Start-Process`、`Log`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、循环处理、异常捕获与回退、返回结果。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Start-Svc {
    param($Name, $Exe, $ProcArgs, $WorkDir, $EnvMap)
    foreach ($v in $ownedVars) { [System.Environment]::SetEnvironmentVariable($v, $null) }
    [System.Environment]::SetEnvironmentVariable('NO_PROXY', '*')
    [System.Environment]::SetEnvironmentVariable('PYTHONUTF8', '1')
    [System.Environment]::SetEnvironmentVariable('PYTHONIOENCODING', 'utf-8')
    [System.Environment]::SetEnvironmentVariable('JAVA_HOME', $NB.JavaHome)
    if ($EnvMap) {
        foreach ($k in $EnvMap.Keys) { [System.Environment]::SetEnvironmentVariable([string]$k, [string]$EnvMap[$k]) }
    }
    $out = Join-Path $logRoot "$Name.out.log"
    $err = Join-Path $logRoot "$Name.err.log"
    try {
        if ([string]::IsNullOrWhiteSpace($ProcArgs)) {
            $p = Start-Process -FilePath $Exe -WorkingDirectory $WorkDir `
                 -RedirectStandardOutput $out -RedirectStandardError $err -PassThru -WindowStyle Hidden -ErrorAction Stop
        } else {
            $p = Start-Process -FilePath $Exe -ArgumentList $ProcArgs -WorkingDirectory $WorkDir `
                 -RedirectStandardOutput $out -RedirectStandardError $err -PassThru -WindowStyle Hidden -ErrorAction Stop
        }
        [System.IO.File]::WriteAllText((Join-Path $pidRoot "$Name.pid"), "$($p.Id)")
        Log "STARTED $Name PID=$($p.Id)"
        return $true
    } catch {
        Log "FAILED $Name : $($_.Exception.Message)"
        return $false
    }
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：检查条件并返回可通过性（函数 `Test-Port`）
# 输入：`port`（Int32）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Get-NetTCPConnection`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含返回结果。
# 优势：把检查条件封装成可复用函数，失败边界清楚；相比把断言写进长脚本，便于单独执行和定位回归。
function Test-Port([int]$port) {
    return [bool](Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
}

# 读取 Windows 当前保留的 TCP 端口区间。
# Docker Desktop 无法绑定被 Windows 动态保留的固定端口；解析该表后才能区分
# “容器启动慢”和“宿主机根本不允许绑定”，避免看门狗每轮无效重试。
# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：读取并返回状态、配置或对象（函数 `Get-ExcludedTcpPortRanges`）
# 输入：无显式参数；可通过脚本变量或调用环境获得输入。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `netsh`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、循环处理、返回结果。
# 优势：把目标选择和副作用集中在一个函数中，便于校验参数、复用调用并统一错误处理；相比散落命令更容易审计影响范围。
function Get-ExcludedTcpPortRanges {
    $ranges = @()
    foreach ($line in (& netsh interface ipv4 show excludedportrange protocol=tcp 2>$null)) {
        if ($line -match '^\s*(\d+)\s+(\d+)\s*\*?\s*$') {
            $ranges += [pscustomobject]@{
                Start = [int]$Matches[1]
                End   = [int]$Matches[2]
            }
        }
    }
    return $ranges
}

# 判断一个固定端口是否落在 Windows TCP 保留区间内。
# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：检查条件并返回可通过性（函数 `Test-PortExcluded`）
# 输入：`Port`（Int32）、`Ranges`（Object[]）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体未发现显式命令调用；副作用主要来自变量赋值或 PowerShell 表达式求值。
# 实现：依次包含条件判断、循环处理、返回结果。
# 优势：把检查条件封装成可复用函数，失败边界清楚；相比把断言写进长脚本，便于单独执行和定位回归。
function Test-PortExcluded {
    param([int]$Port, [object[]]$Ranges)
    foreach ($range in $Ranges) {
        if ($Port -ge $range.Start -and $Port -le $range.End) {
            return $true
        }
    }
    return $false
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：检查条件并返回可通过性（函数 `Test-PidAlive`）
# 输入：`name`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Join-Path`、`Test-Path`、`Get-Content`、`Get-Process`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、返回结果。
# 优势：把检查条件封装成可复用函数，失败边界清楚；相比把断言写进长脚本，便于单独执行和定位回归。
function Test-PidAlive([string]$name) {
    $pf = Join-Path $pidRoot "$name.pid"
    if (-not (Test-Path $pf)) { return $false }
    $procId = 0
    if (-not [int]::TryParse((Get-Content $pf -Raw).Trim(), [ref]$procId)) { return $false }
    return [bool](Get-Process -Id $procId -ErrorAction SilentlyContinue)
}

# PowerShell 定义说明：
# 注释版本：2026-12-16-v1
# 目的：在启动 Docker Compose 前准备 NEO4J_PASSWORD 与 LORE_API_KEY 进程环境变量。
# 输入：`DockerExe` 为已验证可用的 docker 客户端路径。
# 输出：无返回值；只在当前进程设置两个环境变量。
# 副作用：可能只读调用 `docker inspect`；不会打印或写入凭据内容。
# 实现：优先使用安装器写入 config.ps1 的 NB 字段；旧部署缺少字段时，从仍存在的
#   neuro-mos-neo4j 与 neuro-lore 容器 Config.Env 继承，避免把默认密码写进发布包。
# 优势：发布版 Compose 可 fail-closed 要求显式凭据，同时现有部署升级时无需轮换密码。
function Initialize-DockerComposeCredentials {
    param([string]$DockerExe)

    $neo4jPassword = [string]$NB['Neo4jPassword']
    if (-not [string]::IsNullOrWhiteSpace($neo4jPassword)) {
        [Environment]::SetEnvironmentVariable('NEO4J_PASSWORD', $neo4jPassword, 'Process')
    } elseif ([string]::IsNullOrWhiteSpace($env:NEO4J_PASSWORD)) {
        try {
            $lines = @(& $DockerExe inspect neuro-mos-neo4j `
                --format '{{range .Config.Env}}{{println .}}{{end}}' 2>$null)
            if ($LASTEXITCODE -eq 0) {
                foreach ($line in $lines) {
                    if ($line -like 'NEO4J_AUTH=neo4j/*') {
                        $value = $line.Substring('NEO4J_AUTH=neo4j/'.Length)
                        if (-not [string]::IsNullOrWhiteSpace($value)) {
                            $env:NEO4J_PASSWORD = $value
                            break
                        }
                    }
                }
            }
        } catch {
            # 首次安装且旧容器不存在时允许继续，由 Compose 的必填变量检查给出明确错误。
        }
    }

    $loreApiKey = [string]$NB['LoreApiKey']
    if (-not [string]::IsNullOrWhiteSpace($loreApiKey)) {
        [Environment]::SetEnvironmentVariable('LORE_API_KEY', $loreApiKey, 'Process')
    } elseif ([string]::IsNullOrWhiteSpace($env:LORE_API_KEY)) {
        try {
            $lines = @(& $DockerExe inspect neuro-lore `
                --format '{{range .Config.Env}}{{println .}}{{end}}' 2>$null)
            if ($LASTEXITCODE -eq 0) {
                foreach ($line in $lines) {
                    if ($line -like 'LORE_API_KEY=*') {
                        $value = $line.Substring('LORE_API_KEY='.Length)
                        if (-not [string]::IsNullOrWhiteSpace($value)) {
                            $env:LORE_API_KEY = $value
                            break
                        }
                    }
                }
            }
        } catch {
            # 同上：没有旧容器时由安装器配置或 Compose 必填变量门负责兜底。
        }
    }
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：执行可复用的内部或外部流程（函数 `Invoke-DockerCheck`）
# 输入：无显式参数；可通过脚本变量或调用环境获得输入。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Test-Path`、`Log`、`Get-Command`、`Start-Process`、`Start-Sleep`、`Out-String`、`Where-Object`、`Test-Port` 等；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、循环处理、异常捕获与回退、返回结果。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Invoke-DockerCheck {
    if (Test-Path $maintenanceFlag) {
        Log 'MAINT  maintenance.lock present; container reconciliation skipped'
        return
    }
    $docker = Get-Command docker.exe -ErrorAction SilentlyContinue
    if (-not $docker) {
        Log 'ERROR  docker.exe not found; container services unavailable'
        return
    }
    & $docker.Source version --format '{{.Server.Version}}' *> $null
    if ($LASTEXITCODE -ne 0) {
        Log 'DOWN   Docker engine unavailable; starting Docker Desktop'
        if (-not (Test-Path $NB.DockerDesktop)) {
            Log 'ERROR  Docker Desktop executable is missing'
            return
        }
        Start-Process -FilePath $NB.DockerDesktop -WindowStyle Hidden
        $ready = $false
        for ($i = 0; $i -lt 30; $i++) {
            Start-Sleep -Seconds 2
            & $docker.Source version --format '{{.Server.Version}}' *> $null
            if ($LASTEXITCODE -eq 0) {
                $ready = $true
                break
            }
        }
        if (-not $ready) {
            Log 'WAIT   Docker engine did not become ready within 60s'
            return
        }
        Log 'OK     Docker engine is ready'
    }
    Initialize-DockerComposeCredentials -DockerExe $docker.Source
    $composeOutput = (& $docker.Source compose -p $NB.ComposeProject -f $NB.ComposeFile up -d 2>&1 | Out-String)
    if ($LASTEXITCODE -ne 0) {
        $summary = ($composeOutput -replace '\s+', ' ').Trim()
        Log ("WARN   docker compose up failed: " + $summary)
    }

    # Docker Desktop 偶尔会留下“容器健康但未发布宿主端口”的状态。
    # 对缺失端口执行定向重建；若端口被 Windows 动态保留，则短暂暂停 WinNAT，
    # 让容器先完成绑定后立即恢复网络服务。数据卷不重建，其他服务不受影响。
    $servicesByPort = @{
        '7687' = 'mos-neo4j'
        '6333' = 'mos-qdrant'
        '8888' = 'hindsight'
        '8765' = 'lore'
        '8001' = 'mos'
    }
    $downPorts = @($servicesByPort.Keys | Where-Object { -not (Test-Port ([int]$_)) })
    if ($downPorts.Count -gt 0) {
        $excludedRanges = @(Get-ExcludedTcpPortRanges)
        $excludedDownPorts = @($downPorts | Where-Object {
            Test-PortExcluded -Port ([int]$_) -Ranges $excludedRanges
        })
        $pausedWinNat = $false
        if ($excludedDownPorts.Count -gt 0) {
            Log ("FIX    Windows 保留了端口 " + ($excludedDownPorts -join ', ') + '；短暂暂停 WinNAT 以完成绑定')
            try {
                Stop-Service -Name winnat -Force -ErrorAction Stop
                $pausedWinNat = $true
            } catch {
                Log ("ERROR  暂停 WinNAT 失败：{0}" -f $_.Exception.Message)
            }
        }

        $downServices = @($downPorts | ForEach-Object { $servicesByPort[[string][int]$_] })
        if ($downServices.Count -gt 0) {
            Log ("FIX    force recreate: " + ($downServices -join ', '))
            $repairOutput = (& $docker.Source compose -p $NB.ComposeProject -f $NB.ComposeFile `
                up -d --force-recreate --no-deps @downServices 2>&1 | Out-String)
            if ($LASTEXITCODE -ne 0) {
                $summary = ($repairOutput -replace '\s+', ' ').Trim()
                Log ("ERROR  targeted container repair failed: " + $summary)
            }
        }
        if ($pausedWinNat) {
            try {
                Start-Service -Name winnat -ErrorAction Stop
            } catch {
                Log ("ERROR  恢复 WinNAT 失败：{0}" -f $_.Exception.Message)
            }
        }
    }

    foreach ($port in @(7687, 6333, 8888, 8765, 8001)) {
        if (Test-Port $port) {
            Log ("OK       container port :{0} LISTENING" -f $port)
        } else {
            Log ("WAIT     container port :{0} not ready" -f $port)
        }
    }
}

$hindsightEnv = @{
    HINDSIGHT_API_LLM_PROVIDER                   = 'none'
    HINDSIGHT_API_EMBEDDINGS_PROVIDER            = 'onnx'
    HINDSIGHT_API_RERANKER_PROVIDER              = 'rrf'
    HINDSIGHT_API_EMBEDDINGS_ONNX_MODEL_PATH     = $onnx
    HINDSIGHT_API_EMBEDDINGS_ONNX_TOKENIZER_NAME_OR_PATH = $modelDir
    HINDSIGHT_API_EMBEDDINGS_ONNX_DIMENSIONS     = '384'
    HINDSIGHT_API_EMBEDDINGS_ONNX_MAX_TOKENS     = '256'
    HINDSIGHT_API_EMBEDDINGS_ONNX_POOLING        = 'mean'
    HF_HUB_OFFLINE                               = '1'
    HINDSIGHT_URL                                = 'http://localhost:8888'
}
$loreEnv = @{
    LORE_PORT                    = '8765'
    LORE_ENRICHMENT_ENABLED      = 'false'
    LORE_FACT_EXTRACTION         = 'false'
    LORE_CLASSIFY                = 'false'
    LORE_KNOWLEDGE_GRAPH         = 'false'
    LORE_GRAPH_EXTRACTION_ENABLED = 'false'
    LORE_API_KEY                 = $env:NEURO_LORE_API_KEY
    LORE_LLM_API_KEY             = ''
}
$mosEnv = @{
    OPENAI_API_KEY          = 'EMPTY'
    OPENAI_API_BASE         = 'https://api.openai.com/v1'
    MEMRADER_API_BASE       = 'https://api.openai.com/v1'
    MEMRADER_MODEL          = 'gpt-4o-mini'
    MEMREADER_GENERAL_MODEL = 'openai/gpt-4o-mini'
    MOS_CHAT_MODEL          = 'gpt-4o-mini'
    MOS_EMBEDDER_MODEL      = 'text-embedding-3-small'
    ENABLE_INTERNET         = 'false'
    HF_HUB_OFFLINE          = '1'
    TRANSFORMERS_OFFLINE    = '1'
    NEO4J_URI               = 'bolt://localhost:7687'
    NEO4J_USER              = 'neo4j'
    NEO4J_PASSWORD          = $env:NEURO_NEO4J_PASSWORD
    NEO4J_DB_NAME           = 'neo4j'
    EMBEDDING_DIMENSION     = '1536'
    QDRANT_URL              = 'http://localhost:6333'
}

$services = @(
    @{ Name='neo4j';     Port=7687; Exe=(Join-Path $NB.Neo4jDir 'bin\neo4j.bat'); ProcArgs='console'; WorkDir=$NB.Neo4jDir; EnvMap=@{}; Tier=1 },
    @{ Name='qdrant';    Port=6333; Exe=(Join-Path $NB.QdrantDir 'qdrant.exe');   ProcArgs='';        WorkDir=$NB.QdrantDir; EnvMap=@{}; Tier=1 },
    @{ Name='hindsight'; Port=8888; Exe=(Join-Path $venv 'hindsight\Scripts\hindsight-api.exe'); ProcArgs='--host 127.0.0.1 --port 8888';                                WorkDir=$root; EnvMap=$hindsightEnv; Tier=2 },
    @{ Name='lore';      Port=8765; Exe=(Join-Path $venv 'lore\Scripts\python.exe');            ProcArgs='-m uvicorn lore.server.app:app --host 0.0.0.0 --port 8765';      WorkDir=$root; EnvMap=$loreEnv;      Tier=2 },
    @{ Name='mos';       Port=8001; Exe=(Join-Path $venv 'mos\Scripts\python.exe');             ProcArgs='-m uvicorn memos.api.server_api:app --host 0.0.0.0 --port 8001'; WorkDir=$root; EnvMap=$mosEnv;       Tier=2 }
)

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：执行可复用的内部或外部流程（函数 `Invoke-Check`）
# 输入：无显式参数；可通过脚本变量或调用环境获得输入。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Log`、`Test-Port`、`Test-PidAlive`、`Where-Object`、`Start-Svc`、`Out-Null`、`Start-Sleep`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、循环处理。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Invoke-Check {
    Log '=== watchdog pass start ==='
    $toStart = @()
    $startedBase = $false

    foreach ($s in $services) {
        if (Test-Port $s.Port) {
            Log ("OK       {0} :{1} LISTENING" -f $s.Name, $s.Port)
            continue
        }
        if (Test-PidAlive $s.Name) {
            Log ("WAIT     {0} :{1} process alive, port not ready" -f $s.Name, $s.Port)
            continue
        }
        Log ("DOWN     {0} :{1} needs start" -f $s.Name, $s.Port)
        $toStart += $s
        if ($s.Tier -eq 1) { $startedBase = $true }
    }

    foreach ($s in ($toStart | Where-Object { $_.Tier -eq 1 })) {
        Start-Svc -Name $s.Name -Exe $s.Exe -ProcArgs $s.ProcArgs -WorkDir $s.WorkDir -EnvMap $s.EnvMap | Out-Null
    }
    if ($startedBase) {
        Log 'Base services starting, waiting 8s...'
        Start-Sleep -Seconds 8
    }
    foreach ($s in ($toStart | Where-Object { $_.Tier -eq 2 })) {
        Start-Svc -Name $s.Name -Exe $s.Exe -ProcArgs $s.ProcArgs -WorkDir $s.WorkDir -EnvMap $s.EnvMap | Out-Null
    }

    if ($toStart.Count -gt 0) { Start-Sleep -Seconds 12 }
    $down = @()
    foreach ($s in $services) {
        if (-not (Test-Port $s.Port)) { $down += $s.Name }
    }
    if ($down.Count -eq 0) {
        Log 'RESULT   ALL 5 SERVICES UP'
    } else {
        Log ("RESULT   STILL DOWN: " + ($down -join ', '))
    }
    Log '=== watchdog pass end ==='
}

if ($Daemon) {
    $triggerFile = Join-Path $NB.ServiceRoot 'pids\check.now'
    Log '=== daemon mode: enter loop (300s, wake on trigger) ==='
    while ($true) {
        if (-not (Test-ActiveSessionLease)) {
            Log 'EXIT   all Codex session leases expired'
            break
        }
        if ($NB.ServiceMode -eq 'docker') {
            Invoke-DockerCheck
        } else {
            Invoke-Check
        }
        for ($i = 0; $i -lt 150; $i++) {
            if (Test-Path $triggerFile) {
                Remove-Item $triggerFile -Force -ErrorAction SilentlyContinue
                Log 'WAKE   trigger received'
                break
            }
            Start-Sleep -Seconds 2
        }
    }
} else {
    if ($NB.ServiceMode -eq 'docker') {
        Invoke-DockerCheck
    } else {
        Invoke-Check
    }
}
