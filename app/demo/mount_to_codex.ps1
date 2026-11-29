# --- 蚁巢 PowerShell 源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，使用系统内置命令与 .NET 基础类型。
# 命名格式：函数使用 Verb-Noun；参数和局部变量使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，使用系统内置命令与 .NET 基础类型。
# 主要实现逻辑：按 PowerShell 管道和 AST/文件 API 顺序执行；函数前的说明解释局部输入、输出与副作用。
# 方案优势：参数化 PowerShell 脚本可直接调用系统 API，同时保留类型校验和结构化错误处理；
# 相比外部拼装命令字符串，显式参数和原生命令更容易审计、排错和跨 PowerShell 版本验证。
param(
    [string]$ProjectRoot = (Join-Path $PSScriptRoot '..'),
    [switch]$UseTomlEdit
)

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Log` 对应的单一 PowerShell 职责
# 输入：`m`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Host`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Log  { param([string]$m) Write-Host "[mount] $m" }
# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Warn` 对应的单一 PowerShell 职责
# 输入：`m`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Host`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Warn { param([string]$m) Write-Host "[mount] 注意：$m" -ForegroundColor Yellow }
# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Fail` 对应的单一 PowerShell 职责
# 输入：`m`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Host`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Fail { param([string]$m) Write-Host "[mount] 错误：$m" -ForegroundColor Red; exit 1 }

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：检查条件并返回可通过性（函数 `Test-IsNeuroHeader`）
# 输入：`line`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体未发现显式命令调用；副作用主要来自变量赋值或 PowerShell 表达式求值。
# 实现：依次包含返回结果。
# 优势：把检查条件封装成可复用函数，失败边界清楚；相比把断言写进长脚本，便于单独执行和定位回归。
function Test-IsNeuroHeader {
    param([string]$line)
    $s = $line.Trim()
    return ($s -eq '[mcp_servers.neuro-brain]' -or $s.StartsWith('[mcp_servers.neuro-brain.'))
}

# --- 0. 解析项目根为绝对路径 ---
try {
    $ProjectRoot = [System.IO.Path]::GetFullPath($ProjectRoot)
} catch {
    Fail "项目根路径无效：$ProjectRoot（$($_.Exception.Message)）"
}

$VenvPy         = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
$GuardianEntry  = Join-Path $ProjectRoot 'orchestrator\mcp_server_guardian.py'
$ServiceDir     = '<NEURO_SERVICE_ROOT>'
$BridgeEntry    = Join-Path $ServiceDir 'codex_bridge.py'
$WindowsTmpl    = Join-Path $ProjectRoot 'config\codex-config.windows.toml'
$AgentsSrc      = Join-Path $ProjectRoot 'AGENTS.md'
$NeuroDbPath    = Join-Path $ProjectRoot 'data\memory.db'
$NeuroVaultPath = Join-Path $ProjectRoot 'obsidian-vault'

# Windows 配置路径 %USERPROFILE%\.codex；允许 CODEX_HOME 覆盖以便隔离验证
$CodexHome   = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $env:USERPROFILE '.codex' }
$CodexCfg    = Join-Path $CodexHome 'config.toml'
$CodexAgents = Join-Path $CodexHome 'AGENTS.md'
$ts = Get-Date -Format 'yyyyMMdd-HHmmss'

# --- 1. codex CLI 探测 ---
$codex = Get-Command codex -ErrorAction SilentlyContinue
if (-not $codex) {
    Fail '未检测到 codex CLI。请先安装（任选其一）：powershell -ExecutionPolicy ByPass -c "irm https://chatgpt.com/codex/install.ps1 | iex" 或 npm install -g @openai/codex'
}
Log "codex CLI：$($codex.Source)"

# --- 2. 项目根 / venv / 配置源 / AGENTS.md 探测 ---
if (-not (Test-Path -LiteralPath $GuardianEntry -PathType Leaf)) {
    Fail "守护入口不存在：$GuardianEntry（脚本应放在项目 demo\ 下，或显式传 -ProjectRoot）"
}
if (-not (Test-Path -LiteralPath $VenvPy -PathType Leaf)) {
    Fail "venv python.exe 不存在：$VenvPy。请先在项目根执行：py -3.11 -m venv .venv ; .\.venv\Scripts\python.exe -m pip install mcp"
}
if (-not (Test-Path -LiteralPath $WindowsTmpl -PathType Leaf)) {
    Fail "Windows 配置模板不存在：$WindowsTmpl"
}
if (-not (Test-Path -LiteralPath $AgentsSrc -PathType Leaf)) {
    Fail "项目 AGENTS.md 不存在：$AgentsSrc"
}
Log "项目根：$ProjectRoot"
Log "配置源：$WindowsTmpl"
Log "全局指令源：$AgentsSrc"

if (-not (Test-Path -LiteralPath $CodexHome -PathType Container)) {
    New-Item -ItemType Directory -Path $CodexHome -Force | Out-Null
    Log "已创建 codex 配置目录：$CodexHome"
}

# --- 3. 挂载 ---
if ($UseTomlEdit) {
    # 3a. 读模板 -> 占位符替换 -> 截取 neuro 段作为新块（不依赖 python）
    Log '模式：TOML 行级合并（-UseTomlEdit）'
    $tmplLines = @(Get-Content -LiteralPath $WindowsTmpl -Encoding UTF8)
    $start = -1
    for ($i = 0; $i -lt $tmplLines.Count; $i++) {
        if (Test-IsNeuroHeader $tmplLines[$i]) { $start = $i; break }
    }
    if ($start -lt 0) { Fail "模板中未找到 [mcp_servers.neuro-brain] 段：$WindowsTmpl" }
    $newBlock = @($tmplLines[$start..($tmplLines.Count - 1)] | ForEach-Object {
        # 用 .Replace() 字面替换，避免 -replace 把路径里的 $ 当正则组引用
        $_.Replace('<NEURO_BRAIN_ROOT>', $ProjectRoot).Replace('<NEURO_SERVICE_DIR>', $ServiceDir)
    })

    # 3b. 读现有配置（不存在则视为空）
    $existing = @()
    if (Test-Path -LiteralPath $CodexCfg -PathType Leaf) {
        $existing = @(Get-Content -LiteralPath $CodexCfg -Encoding UTF8)
    }

    # 3c. 行级合并：删除旧 neuro 段（含 env 子段），在原位插入新块，保留其它 mcp_servers
    $out = New-Object 'System.Collections.Generic.List[string]'
    $insertAt = -1
    $i = 0
    while ($i -lt $existing.Count) {
        $line = $existing[$i]
        if (Test-IsNeuroHeader $line) {
            if ($insertAt -lt 0) { $insertAt = $out.Count }
            $i++
            while ($i -lt $existing.Count) {
                $s = $existing[$i].Trim()
                if ($s.StartsWith('[') -and -not (Test-IsNeuroHeader $existing[$i])) { break }
                $i++
            }
            continue
        }
        [void]$out.Add($line)
        $i++
    }
    if ($insertAt -lt 0) { $insertAt = $out.Count }
    for ($j = $newBlock.Count - 1; $j -ge 0; $j--) { $out.Insert($insertAt, $newBlock[$j]) }

    # 3d. 内容无变化则跳过写入（幂等）；写 UTF-8 无 BOM，避免 codex 解析 TOML 出问题
    $merged = ($out -join "`n").TrimEnd() + "`n"
    $oldRaw = ''
    if (Test-Path -LiteralPath $CodexCfg -PathType Leaf) {
        $oldRaw = Get-Content -LiteralPath $CodexCfg -Raw -Encoding UTF8
    }
    $normOld = ($oldRaw -replace "`r`n", "`n").TrimEnd()
    $normNew = ($merged -replace "`r`n", "`n").TrimEnd()

    if ($normOld -ceq $normNew) {
        Log "配置已是最新，无需写入（幂等跳过）：$CodexCfg"
    } else {
        if (Test-Path -LiteralPath $CodexCfg -PathType Leaf) {
            $bak = "$CodexCfg.bak.$ts"
            Copy-Item -LiteralPath $CodexCfg -Destination $bak -Force
            Log "已备份原配置：$bak"
        }
        [System.IO.File]::WriteAllText($CodexCfg, $merged, (New-Object System.Text.UTF8Encoding($false)))
        Log "已写入 MCP 配置：$CodexCfg"
    }
} else {
    # 3e. 默认：codex 原生命令挂载（-- 之后的参数用数组 splatting 传，避免 -m 被 PowerShell 吞掉）
    Log '模式：codex 原生命令挂载（默认）'

    # 先 remove（忽略"不存在"报错）保证幂等；临时降 ErrorActionPreference 防止 stderr 触发终止错误
    $removeArgs = @('mcp', 'remove', 'neuro-brain')
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'SilentlyContinue'
    & $codex.Source @removeArgs 2>&1 | Out-Null
    $removeCode = $LASTEXITCODE
    $ErrorActionPreference = $prevEap
    if ($removeCode -ne 0) {
        Warn 'codex mcp remove neuro-brain 返回非零（通常表示原本不存在，忽略）'
    } else {
        Log '已移除旧 neuro-brain 挂载（幂等）'
    }

    # 全开口径（与本机 ~/.codex/config.toml 一致）：bridge 入口 + 三引擎在线
    $LoreApiKey = $env:NEURO_LORE_API_KEY
    if ([string]::IsNullOrWhiteSpace($LoreApiKey)) {
        Fail '缺少 NEURO_LORE_API_KEY；请先运行一键安装器生成本地密钥'
    }
    $mcpArgs = @(
        'mcp', 'add', 'neuro-brain',
        '--env', "PYTHONPATH=$ProjectRoot",
        '--env', "NEURO_DB_PATH=$NeuroDbPath",
        '--env', "NEURO_VAULT_PATH=$NeuroVaultPath",
        '--env', 'PYTHONUTF8=1',
        '--env', 'NEURO_ENABLE_HINDSIGHT=1',
        '--env', 'NEURO_ENABLE_LORE=1',
        '--env', 'NEURO_ENABLE_MOS=1',
        '--env', 'HINDSIGHT_URL=http://127.0.0.1:8888',
        '--env', 'LORE_API_URL=http://127.0.0.1:8765',
        '--env', "LORE_API_KEY=$LoreApiKey",
        '--env', 'MOS_API_URL=http://127.0.0.1:8001',
        '--', $VenvPy, $BridgeEntry
    )
    & $codex.Source @mcpArgs
    if ($LASTEXITCODE -ne 0) {
        Fail 'codex mcp add 执行失败，请查看上方 codex 输出'
    }
    Log '已通过 codex 原生命令写入 neuro-brain 挂载'
}

# --- 4. AGENTS.md 全局指令：不存在则写；已存在且不同则备份+警告，不覆盖 ---
if (-not (Test-Path -LiteralPath $CodexAgents -PathType Leaf)) {
    Copy-Item -LiteralPath $AgentsSrc -Destination $CodexAgents -Force
    Log "已写入全局指令：$CodexAgents"
} else {
    $srcHash = (Get-FileHash -LiteralPath $AgentsSrc -Algorithm SHA256).Hash
    $dstHash = (Get-FileHash -LiteralPath $CodexAgents -Algorithm SHA256).Hash
    if ($srcHash -eq $dstHash) {
        Log "全局指令已是最新，跳过：$CodexAgents"
    } else {
        $bak = "$CodexAgents.bak.$ts"
        Copy-Item -LiteralPath $CodexAgents -Destination $bak -Force
        Warn "$CodexAgents 已存在且内容不同，已备份到 $bak"
        Warn '为避免覆盖你的自定义内容，未自动替换。请手动合并差异后再决定。'
    }
}

# --- 5. 验证指引 ---
Log '挂载完成。请在 Windows 上按顺序验证：'
Log '  1) codex mcp list    （确认 neuro-brain 为 enabled）'
Log '  2) 启动 codex 后输入 /mcp，确认 neuro-brain 的 11 个工具（7 基础 + 4 个 neuro_guard_*）'
Log '  3) codex exec "先用 neuro_recall 查最近的决策，再回答：我们当时为什么这么选？"'
Log "  4) 握手烟测（脱离 codex）：cd '$ProjectRoot'; `$env:PYTHONPATH='$ProjectRoot'; & '$VenvPy' '$BridgeEntry'"
Log "  5) 配置文件：$CodexCfg"
