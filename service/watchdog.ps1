# Neuro-Brain resident watchdog (standalone, no WorkBuddy session dependency).
# Default: single check. -Daemon: keep parent alive, self-heal every 5 minutes.
param([switch]$Daemon)
$ErrorActionPreference = 'Continue'
$configPath = Join-Path $PSScriptRoot 'config.ps1'
if (-not (Test-Path -LiteralPath $configPath)) {
    throw "缺少 service\\config.ps1；请先运行 installer\\Install-NeuroBrain.cmd。"
}
. $configPath

$root     = $NB.ProjectRoot
$venv     = Join-Path $root '.venvs'
$pidRoot  = Join-Path $NB.ServiceRoot 'pids'
$logRoot  = Join-Path $NB.ServiceRoot 'logs'
$modelDir = Join-Path $root 'models\minilm-onnx'
$onnx     = Join-Path $modelDir 'onnx\model_quantized.onnx'
New-Item -ItemType Directory -Path $pidRoot -Force | Out-Null
New-Item -ItemType Directory -Path $logRoot -Force | Out-Null
$logFile = Join-Path $logRoot 'watchdog.log'

function Log([string]$msg) {
    $line = '[{0}] {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $msg
    Add-Content -Path $logFile -Value $line -Encoding ASCII
    Write-Output $line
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

function Test-Port([int]$port) {
    return [bool](Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
}

function Test-PidAlive([string]$name) {
    $pf = Join-Path $pidRoot "$name.pid"
    if (-not (Test-Path $pf)) { return $false }
    $procId = 0
    if (-not [int]::TryParse((Get-Content $pf -Raw).Trim(), [ref]$procId)) { return $false }
    return [bool](Get-Process -Id $procId -ErrorAction SilentlyContinue)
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
    LORE_API_KEY                 = $NB.LoreApiKey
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
    NEO4J_PASSWORD          = $NB.Neo4jPassword
    NEO4J_DB_NAME           = 'neo4j'
    EMBEDDING_DIMENSION     = '1536'
    QDRANT_URL              = 'http://localhost:6333'
}

$services = @(
    @{ Name='neo4j';     Port=7687; Exe=(Join-Path $NB.Neo4jDir 'bin\neo4j.bat'); ProcArgs='console'; WorkDir=$NB.Neo4jDir; EnvMap=@{}; Tier=1 },
    @{ Name='qdrant';    Port=6333; Exe=(Join-Path $NB.QdrantDir 'qdrant.exe');   ProcArgs='';        WorkDir=$NB.QdrantDir; EnvMap=@{ QDRANT__SERVICE__HOST='127.0.0.1' }; Tier=1 },
    @{ Name='hindsight'; Port=8888; Exe=(Join-Path $venv 'hindsight\Scripts\hindsight-api.exe'); ProcArgs='--host 127.0.0.1 --port 8888';                                WorkDir=$root; EnvMap=$hindsightEnv; Tier=2 },
    @{ Name='lore';      Port=8765; Exe=(Join-Path $venv 'lore\Scripts\python.exe');            ProcArgs='-m uvicorn lore.server.app:app --host 127.0.0.1 --port 8765';      WorkDir=$root; EnvMap=$loreEnv;      Tier=2 },
    @{ Name='mos';       Port=8001; Exe=(Join-Path $venv 'mos\Scripts\python.exe');             ProcArgs='-m uvicorn memos.api.server_api:app --host 127.0.0.1 --port 8001'; WorkDir=$root; EnvMap=$mosEnv;       Tier=2 }
)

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
    # Single-instance guard: a bridge-spawned daemon must not stack with the scheduled one.
    $others = @(Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" |
        Where-Object { $_.ProcessId -ne $PID -and
                       $_.CommandLine -like '*watchdog.ps1*' -and
                       $_.CommandLine -like '*-Daemon*' })
    if ($others.Count -gt 0) {
        Log ("EXIT   duplicate daemon already running (PID={0})" -f $others[0].ProcessId)
        return
    }
    $triggerFile = Join-Path $NB.ServiceRoot 'pids\check.now'
    Log '=== daemon mode: enter loop (300s, wake on trigger) ==='
    while ($true) {
        Invoke-Check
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
    Invoke-Check
}
