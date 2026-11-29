# --- 蚁巢 PowerShell 源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，使用系统内置命令与 .NET 基础类型。
# 命名格式：函数使用 Verb-Noun；参数和局部变量使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，使用系统内置命令与 .NET 基础类型。
# 主要实现逻辑：按 PowerShell 管道和 AST/文件 API 顺序执行；函数前的说明解释局部输入、输出与副作用。
# 方案优势：参数化 PowerShell 脚本可直接调用系统 API，同时保留类型校验和结构化错误处理；
# 相比外部拼装命令字符串，显式参数和原生命令更容易审计、排错和跨 PowerShell 版本验证。
param(
    [string]$ProjectRoot = (Join-Path $PSScriptRoot '..\..'),
    [switch]$Stop,
    [string]$Neo4jHome = 'C:\neo4j',
    [string]$QdrantExe = 'C:\qdrant\qdrant.exe',
    [string]$Neo4jPassword = $env:NEURO_NEO4J_PASSWORD,
    [string]$LoreApiKey = $env:NEURO_LORE_API_KEY
)

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Info` 对应的单一 PowerShell 职责
# 输入：`m`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Host`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Info { param([string]$m) Write-Host ("       " + $m) -ForegroundColor DarkGray }
# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Ok` 对应的单一 PowerShell 职责
# 输入：`m`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Host`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Ok   { param([string]$m) Write-Host ("[通过] " + $m) -ForegroundColor Green }
# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Warn` 对应的单一 PowerShell 职责
# 输入：`m`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Host`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Warn { param([string]$m) Write-Host ("[注意] " + $m) -ForegroundColor Yellow }
# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Bad` 对应的单一 PowerShell 职责
# 输入：`m`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Host`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Bad  { param([string]$m) Write-Host ("[失败] " + $m) -ForegroundColor Red }
# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Head` 对应的单一 PowerShell 职责
# 输入：`m`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Host`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Head { param([string]$m) Write-Host ("`n=== " + $m + " ===") -ForegroundColor Cyan }

try {
    $ProjectRoot = [System.IO.Path]::GetFullPath($ProjectRoot)
} catch {
    Bad ("项目根路径无效：$ProjectRoot（$($_.Exception.Message)）"); exit 1
}

$VenvRoot = Join-Path $ProjectRoot '.venvs'
$PidRoot  = Join-Path $ProjectRoot '.pids'
$LogRoot  = Join-Path $ProjectRoot 'logs'
$ModelDir = Join-Path $ProjectRoot 'models\minilm-onnx'
$OnnxFile = Join-Path $ModelDir 'onnx\model_quantized.onnx'

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：设置目标状态或配置（函数 `Set-Env`）
# 输入：`Name`（String）、`Value`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体未发现显式命令调用；副作用主要来自变量赋值或 PowerShell 表达式求值。
# 实现：按函数体顺序执行命令和赋值。
# 优势：把目标选择和副作用集中在一个函数中，便于校验参数、复用调用并统一错误处理；相比散落命令更容易审计影响范围。
function Set-Env {
    param([string]$Name, [string]$Value)
    [Environment]::SetEnvironmentVariable($Name, $Value, 'Process')
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Save-Pid` 对应的单一 PowerShell 职责
# 输入：`Name`（String）、`Id`（Int32）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `New-Item`、`Out-Null`、`Join-Path`、`New-Object`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Save-Pid {
    param([string]$Name, [int]$Id)
    New-Item -ItemType Directory -Path $PidRoot -Force | Out-Null
    [System.IO.File]::WriteAllText((Join-Path $PidRoot "$Name.pid"), "$Id", (New-Object System.Text.UTF8Encoding($false)))
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：启动服务或执行主流程（函数 `Start-ServiceProcess`）
# 输入：`Name`（String）、`FilePath`（String）、`ArgumentList`（String[]）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Join-Path`、`Test-Path`、`New-Item`、`Out-Null`、`Where-Object`、`Start-Process`、`Save-Pid`、`Ok` 等；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、异常捕获与回退、返回结果。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Start-ServiceProcess {
    param(
        [string]$Name,
        [string]$FilePath,
        [string[]]$ArgumentList
    )
    $outLog = Join-Path $LogRoot "$Name.out.log"
    $errLog = Join-Path $LogRoot "$Name.err.log"
    if (-not (Test-Path -LiteralPath $LogRoot -PathType Container)) {
        New-Item -ItemType Directory -Path $LogRoot -Force | Out-Null
    }
    try {
        # PS 5.1: normalize argument array to avoid null/empty binding errors
        if ($null -eq $ArgumentList -or $ArgumentList.Count -eq 0) {
            $argList = @('')
        } else {
            $argList = @($ArgumentList | Where-Object { $_ -ne $null -and $_ -ne '' })
            if ($argList.Count -eq 0) { $argList = @('') }
        }
        $p = Start-Process -FilePath $FilePath -ArgumentList $argList `
                -RedirectStandardOutput $outLog -RedirectStandardError $errLog `
                -PassThru -WindowStyle Hidden -ErrorAction Stop
        Save-Pid -Name $Name -Id $p.Id
        Ok ("{0} 已启动 PID={1}" -f $Name, $p.Id)
        Info ("stdout: " + $outLog)
        Info ("stderr: " + $errLog)
        return $true
    } catch {
        Bad ("{0} 启动失败：{1}" -f $Name, $_.Exception.Message)
        return $false
    }
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：检查条件并返回可通过性（函数 `Test-HttpOk`）
# 输入：`Port`（Int32）、`Paths`（String[]）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Get-Command`、`Invoke-WebRequest`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、循环处理、异常捕获与回退、返回结果。
# 优势：把检查条件封装成可复用函数，失败边界清楚；相比把断言写进长脚本，便于单独执行和定位回归。
function Test-HttpOk {
    param([int]$Port, [string[]]$Paths)
    foreach ($p in $Paths) {
        $url = "http://127.0.0.1:$Port$p"
        $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
        if ($curl) {
            $code = & $curl.Source -s -o NUL -w "%{http_code}" --max-time 5 $url 2>$null
            if ("$code" -eq '200') { return $true }
        } else {
            try {
                $r = Invoke-WebRequest -Uri $url -TimeoutSec 5 -UseBasicParsing -ErrorAction Stop
                if ($r.StatusCode -eq 200) { return $true }
            } catch { }
        }
    }
    return $false
}

Write-Host '========== neuro-brain 原生服务启动 ==========' -ForegroundColor Cyan
Write-Host ("项目根：" + $ProjectRoot)
Write-Host ("开始时间：" + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))

# ============================================================
# -Stop：停止所有已记录 PID 的服务
# ============================================================
if ($Stop) {
    Head '停止所有已记录服务'
    if (-not (Test-Path -LiteralPath $PidRoot -PathType Container)) {
        Warn '无 .pids 目录，无需停止'
        exit 0
    }
    $pidFiles = Get-ChildItem -LiteralPath $PidRoot -Filter '*.pid' -File
    if (-not $pidFiles) {
        Warn '.pids 内无 PID 文件，无需停止'
        exit 0
    }
    foreach ($pf in $pidFiles) {
        $idText = (Get-Content -LiteralPath $pf.FullName -Raw -ErrorAction SilentlyContinue).Trim()
        $procId = 0
        if ([int]::TryParse($idText, [ref]$procId)) {
            $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
            if ($proc) {
                try {
                    Stop-Process -Id $procId -Force -ErrorAction Stop
                    Ok ("已停止 " + $pf.BaseName + " PID=" + $procId + "（进程名 " + $proc.ProcessName + "）")
                } catch {
                    Bad ("停止失败 " + $pf.BaseName + " PID=" + $procId + "：" + $_.Exception.Message)
                }
            } else {
                Info ($pf.BaseName + " PID=" + $procId + " 已不在运行")
            }
        }
        Remove-Item -LiteralPath $pf.FullName -Force -ErrorAction SilentlyContinue
    }
    Warn 'Neo4j 可能残留 java 子进程（cmd 包装 PID 被杀后）；如 7687 仍占用，请运行 neo4j.bat stop 或在任务管理器结束 java.exe'
    exit 0
}

# ============================================================
# 0) 前置检查
# ============================================================
Head '0/2 前置检查'
$missing = @()
foreach ($n in @('hindsight', 'lore', 'mos', 'orchestrator')) {
    $py = Join-Path $VenvRoot "$n\Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $py -PathType Leaf)) { $missing += "venv:$n" }
}
if (-not (Test-Path -LiteralPath $Neo4jHome -PathType Container)) { $missing += "Neo4jHome:$Neo4jHome" }
if (-not (Test-Path -LiteralPath $QdrantExe -PathType Leaf)) { $missing += "QdrantExe:$QdrantExe" }
if (-not (Test-Path -LiteralPath $OnnxFile -PathType Leaf)) { $missing += "离线模型:$OnnxFile" }
if ($missing.Count -gt 0) {
    Bad ("前置条件不齐：" + ($missing -join '；'))
    Info '请先运行 setup_native.ps1 完成环境准备，并按 README 手动安装 Neo4j / Qdrant'
    exit 1
}
Ok '四个 venv / Neo4j / Qdrant / 离线模型路径均存在'

# ---------- 公共环境变量（所有子进程继承）----------
Set-Env 'HINDSIGHT_URL' 'http://localhost:8888'
Set-Env 'LORE_API_URL'  'http://localhost:8765'
Set-Env 'MOS_API_URL'   'http://localhost:8001'
Set-Env 'HINDSIGHT_API_KEY' ''
if (-not $LoreApiKey) { Bad '未提供 LORE_API_KEY；请设置 NEURO_LORE_API_KEY'; exit 1 }
Set-Env 'LORE_API_KEY' $LoreApiKey
Set-Env 'LORE_LLM_API_KEY' ''
Set-Env 'HF_ENDPOINT' 'https://hf-mirror.com'

# ============================================================
# 1) 启动 Neo4j → Qdrant → 三个引擎
# ============================================================
Head '1/2 依次启动五个原生服务'

# --- Neo4j ---
$neoBat = Join-Path $Neo4jHome 'bin\neo4j.bat'
if (-not (Test-Path -LiteralPath $neoBat -PathType Leaf)) {
    Bad ("Neo4j 启动脚本缺失：" + $neoBat); exit 1
}
$null = Start-ServiceProcess -Name 'neo4j' -FilePath $neoBat -ArgumentList @('console')

# --- Qdrant ---
Set-Env 'QDRANT__SERVICE__HOST' '127.0.0.1'
$null = Start-ServiceProcess -Name 'qdrant' -FilePath $QdrantExe -ArgumentList @()

Start-Sleep -Seconds 4  # 给 Neo4j / Qdrant 一点初始化时间

# --- hindsight (8888) ---
Set-Env 'HINDSIGHT_API_LLM_PROVIDER' 'none'
Set-Env 'HINDSIGHT_API_EMBEDDINGS_PROVIDER' 'onnx'
Set-Env 'HINDSIGHT_API_RERANKER_PROVIDER' 'rrf'
Set-Env 'HINDSIGHT_API_EMBEDDINGS_ONNX_MODEL_PATH' $OnnxFile
Set-Env 'HINDSIGHT_API_EMBEDDINGS_ONNX_TOKENIZER_NAME_OR_PATH' $ModelDir
Set-Env 'HINDSIGHT_API_EMBEDDINGS_ONNX_DIMENSIONS' '384'
Set-Env 'HINDSIGHT_API_EMBEDDINGS_ONNX_MAX_TOKENS' '256'
Set-Env 'HINDSIGHT_API_EMBEDDINGS_ONNX_POOLING' 'mean'

$hindsightCli = Join-Path $VenvRoot 'hindsight\Scripts\hindsight-api.exe'
if (Test-Path -LiteralPath $hindsightCli -PathType Leaf) {
    $null = Start-ServiceProcess -Name 'hindsight' -FilePath $hindsightCli `
        -ArgumentList @('--host', '127.0.0.1', '--port', '8888')
} else {
    Bad 'hindsight 控制台脚本 hindsight-api.exe 缺失，跳过 hindsight 启动'
}

# --- lore (8765) ---
Set-Env 'LORE_PORT' '8765'
Set-Env 'LORE_ENRICHMENT_ENABLED' 'false'
Set-Env 'LORE_FACT_EXTRACTION' 'false'
Set-Env 'LORE_CLASSIFY' 'false'
Set-Env 'LORE_KNOWLEDGE_GRAPH' 'false'
Set-Env 'LORE_GRAPH_EXTRACTION_ENABLED' 'false'
Set-Env 'HF_HUB_OFFLINE' '1'
# lore 在 Docker 版依赖 pgvector(PostgreSQL) 的 lore-db；原生版默认连本机同端口。
# 若 lore 因数据库不可达启动失败，请本机安装 PostgreSQL+pgvector 或设置 LORE_DATABASE_URL。
# lore 1.4.2 solo extra bundles sqlite-vec; prefer built-in SQLite when no explicit DB URL is given.
$loreDb = $env:LORE_DATABASE_URL
if ($loreDb) {
    Set-Env 'DATABASE_URL' $loreDb
    Info ("lore DATABASE_URL = " + $loreDb + " (explicit override)")
} else {
    # Do not set DATABASE_URL so lore uses its built-in SQLite store (verified via sqlite-vec dependency)
    [Environment]::SetEnvironmentVariable('DATABASE_URL', $null, 'Process')
    Info "lore DATABASE_URL not set -> using built-in SQLite (solo extra)"
}

$lorePy = Join-Path $VenvRoot 'lore\Scripts\python.exe'
$null = Start-ServiceProcess -Name 'lore' -FilePath $lorePy `
    -ArgumentList @('-m', 'uvicorn', 'lore.server.app:app', '--host', '127.0.0.1', '--port', '8765')

# --- mos (8001) ---
Set-Env 'OPENAI_API_KEY' 'EMPTY'
Set-Env 'OPENAI_API_BASE' 'https://api.openai.com/v1'
Set-Env 'MEMRADER_API_BASE' 'https://api.openai.com/v1'
Set-Env 'MEMRADER_MODEL' 'gpt-4o-mini'
Set-Env 'MEMREADER_GENERAL_MODEL' 'openai/gpt-4o-mini'
Set-Env 'MOS_CHAT_MODEL' 'gpt-4o-mini'
Set-Env 'MOS_EMBEDDER_MODEL' 'text-embedding-3-small'
Set-Env 'ENABLE_INTERNET' 'false'
Set-Env 'HF_HUB_OFFLINE' '1'
Set-Env 'TRANSFORMERS_OFFLINE' '1'
Set-Env 'NEO4J_URI' 'bolt://localhost:7687'
Set-Env 'NEO4J_USER' 'neo4j'
if (-not $Neo4jPassword) { Bad '未提供 Neo4j 密码；请设置 NEURO_NEO4J_PASSWORD'; exit 1 }
Set-Env 'NEO4J_PASSWORD' $Neo4jPassword
Set-Env 'NEO4J_DB_NAME' 'neo4j'
Set-Env 'EMBEDDING_DIMENSION' '1536'
Set-Env 'QDRANT_HOST' 'localhost'
Set-Env 'QDRANT_PORT' '6333'
Set-Env 'QDRANT_URL' 'http://localhost:6333'

$mosPy = Join-Path $VenvRoot 'mos\Scripts\python.exe'
$null = Start-ServiceProcess -Name 'mos' -FilePath $mosPy `
    -ArgumentList @('-m', 'uvicorn', 'memos.api.server_api:app', '--host', '127.0.0.1', '--port', '8001')

# ============================================================
# 2) 轮询三个 /health 端点，最多 60 秒
# ============================================================
Head '2/2 健康检查（8888 / 8765 / 8001，最多 60 秒）'
$probes = @(
    @{ Name = 'hindsight'; Port = 8888; Paths = @('/health', '/') },
    @{ Name = 'lore';      Port = 8765; Paths = @('/health', '') },
    @{ Name = 'mos';       Port = 8001; Paths = @('/health', '/docs', '') }
)
$deadline = (Get-Date).AddSeconds(60)
$result = @{}
foreach ($pr in $probes) { $result[$pr.Name] = $false }

while ((Get-Date) -lt $deadline) {
    $allOk = $true
    foreach ($pr in $probes) {
        if (-not $result[$pr.Name]) {
            if (Test-HttpOk -Port $pr.Port -Paths $pr.Paths) { $result[$pr.Name] = $true }
            else { $allOk = $false }
        }
    }
    if ($allOk) { break }
    Start-Sleep -Seconds 3
}

foreach ($pr in $probes) {
    if ($result[$pr.Name]) {
        Ok ("{0} http://127.0.0.1:{1} 健康" -f $pr.Name, $pr.Port)
    } else {
        Bad ("{0} http://127.0.0.1:{1} 60 秒内未就绪（查 logs\{0}.err.log）" -f $pr.Name, $pr.Port)
    }
}

Write-Host "`n========== 启动汇总 ==========" -ForegroundColor Cyan
Info ("PID 文件：" + (Join-Path $PidRoot '*.pid'))
Info ("日志目录：" + $LogRoot)
Info '停止服务：powershell -ExecutionPolicy ByPass -File .\deploy\windows-native\start_native.ps1 -Stop'
Info '下一步自检：powershell -ExecutionPolicy ByPass -File .\deploy\windows-native\selftest_native.ps1'
if ($result.Values -contains $false) { exit 1 }
Write-Host '五个原生服务均已启动且三端点健康 → 退出码 0' -ForegroundColor Green
exit 0
