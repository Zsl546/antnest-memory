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
    [switch]$SkipMount
)

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

$script:PassCount = 0
$script:FailCount = 0
$script:SkipCount = 0
$script:Rows = @()

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Report` 对应的单一 PowerShell 职责
# 输入：`Status`（String）、`Name`（String）、`Detail`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Host`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Report {
    param(
        [ValidateSet('PASS', 'FAIL', 'SKIP')][string]$Status,
        [string]$Name,
        [string]$Detail
    )
    $tag = @{ PASS = '[通过]'; FAIL = '[失败]'; SKIP = '[跳过]' }[$Status]
    $clr = @{ PASS = 'Green'; FAIL = 'Red'; SKIP = 'Yellow' }[$Status]
    Write-Host ("{0} {1}" -f $tag, $Name) -ForegroundColor $clr
    if ($Detail) { Write-Host ("       " + $Detail) -ForegroundColor DarkGray }
    $script:Rows += [pscustomobject]@{ 检查项 = $Name; 状态 = $tag; 说明 = $Detail }
    switch ($Status) {
        'PASS' { $script:PassCount++ }
        'FAIL' { $script:FailCount++ }
        'SKIP' { $script:SkipCount++ }
    }
}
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
# 目的：实现 `Head` 对应的单一 PowerShell 职责
# 输入：`m`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Host`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Head { param([string]$m) Write-Host ("`n" + $m) -ForegroundColor Cyan }

# ============================================================
# 内嵌探针 1：MCP 握手 + tools/list（与 demo/selftest_windows.ps1 完全一致的协议）
# ============================================================
$PY_HANDSHAKE = @'
import os, sys, json, subprocess

ROOT = sys.argv[1]
DB = sys.argv[2]

env = dict(os.environ)
env["PYTHONPATH"] = ROOT
env["NEURO_DB_PATH"] = DB          # 关键：指向临时库，绝不碰 data/memory.db
env["NEURO_ENABLE_HINDSIGHT"] = "0"
env["NEURO_ENABLE_LORE"] = "0"
env["NEURO_ENABLE_MOS"] = "0"

msgs = [
    {"jsonrpc": "2.0", "id": 1, "method": "initialize",
     "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                "clientInfo": {"name": "selftest", "version": "1.0"}}},
    {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
    {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
]

result = {"init_ok": False, "protocol": "", "tools": 0, "guard": 0,
          "guard_names": [], "attr_error": False, "note": ""}
try:
    payload = "\n".join(json.dumps(m, ensure_ascii=False) for m in msgs) + "\n"
    p = subprocess.Popen(
        [sys.executable, "-m", "orchestrator.mcp_server_guardian"],
        cwd=ROOT, env=env, stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        out, err = p.communicate(input=payload.encode("utf-8"), timeout=25)
    except subprocess.TimeoutExpired:
        p.kill()
        out, err = p.communicate()
        result["note"] = "握手超时(25s)"
    out_s = out.decode("utf-8", "replace")
    err_s = err.decode("utf-8", "replace")
    result["attr_error"] = "AttributeError" in (out_s + err_s)
    parsed = {}
    for line in out_s.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
        except Exception:
            continue
        if isinstance(o, dict) and "id" in o:
            parsed[o["id"]] = o
    init = parsed.get(1, {})
    result["init_ok"] = ("result" in init and
                         "protocolVersion" in init.get("result", {}))
    result["protocol"] = init.get("result", {}).get("protocolVersion", "")
    tools = [t.get("name") for t in
             parsed.get(2, {}).get("result", {}).get("tools", [])]
    result["tools"] = len(tools)
    guard = [t for t in tools if t and t.startswith("neuro_guard_")]
    result["guard"] = len(guard)
    result["guard_names"] = guard
except Exception as e:
    result["note"] = type(e).__name__ + ": " + str(e)[:200]

print(json.dumps(result, ensure_ascii=True))
ok = (result["init_ok"] and result["tools"] == 11 and
      result["guard"] == 4 and not result["attr_error"])
sys.exit(0 if ok else 1)
'@

# ============================================================
# 内嵌探针 2：并发零漏记（临时库 + 20×20=400 + RLock 去重竞态）
# ============================================================
$PY_CONCURRENCY = @'
import os, sys, json, sqlite3, threading
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = sys.argv[1]
TD = sys.argv[2]
DB = os.path.join(TD, "concurrency.db")

os.environ["PYTHONPATH"] = ROOT
os.environ["NEURO_DB_PATH"] = DB          # 关键：临时库
os.environ["NEURO_VAULT_PATH"] = os.path.join(TD, "vault")
os.environ["NEURO_ENABLE_HINDSIGHT"] = "0"
os.environ["NEURO_ENABLE_LORE"] = "0"
os.environ["NEURO_ENABLE_MOS"] = "0"

sys.path.insert(0, ROOT)
from orchestrator.brain import NeuroBrain

result = {"stored": 0, "errors": 0, "integrity": "",
          "dedup_stored": 0, "dedup_duplicate": 0, "dedup_errors": 0,
          "workers": 20, "per_worker": 20, "note": ""}
WORKERS, PER = 20, 20
try:
    brain = NeuroBrain()

    def write_one(t):
        w, i = t
        c = ("Windows并发自检条目%d_%d：团队决定采用方案%d提升检索吞吐与系统稳定性"
             % (w, i, i % 7))
        try:
            return brain.remember(c, skip_dedup=True).status, None
        except Exception as e:
            return None, type(e).__name__ + ": " + str(e)[:80]

    tasks = [(w, i) for w in range(WORKERS) for i in range(PER)]
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for f in as_completed([ex.submit(write_one, t) for t in tasks]):
            st, err = f.result()
            if err:
                result["errors"] += 1
            elif st == "stored":
                result["stored"] += 1

    conn = sqlite3.connect(DB)
    result["integrity"] = conn.execute("PRAGMA integrity_check").fetchone()[0]
    conn.close()

    # RLock 竞态：N 线程同时写完全相同内容，期望 1 stored + (N-1) duplicate，零异常
    SAME = "去重竞态验证：团队统一使用 Redis 作为会话缓存层并持续优化性能表现"
    bar = threading.Barrier(WORKERS)

    def race(_):
        bar.wait()
        try:
            return brain.remember(SAME).status, None
        except Exception as e:
            return None, type(e).__name__

    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for st, err in ex.map(race, range(WORKERS)):
            if err:
                result["dedup_errors"] += 1
            elif st == "stored":
                result["dedup_stored"] += 1
            elif st == "duplicate":
                result["dedup_duplicate"] += 1
except Exception as e:
    result["note"] = type(e).__name__ + ": " + str(e)[:200]

print(json.dumps(result, ensure_ascii=True))
ok = (result["stored"] == WORKERS * PER and result["errors"] == 0 and
      result["integrity"] == "ok" and result["dedup_errors"] == 0 and
      result["dedup_stored"] == 1)
sys.exit(0 if ok else 1)
'@

# ---------- data/ 组合哈希 ----------
# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：读取并返回状态、配置或对象（函数 `Get-TreeHash`）
# 输入：`Dir`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Test-Path`、`New-Object`、`Get-ChildItem`、`Sort-Object`、`Get-FileHash`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、循环处理、异常捕获与回退、返回结果。
# 优势：把目标选择和副作用集中在一个函数中，便于校验参数、复用调用并统一错误处理；相比散落命令更容易审计影响范围。
function Get-TreeHash {
    param([string]$Dir)
    if (-not (Test-Path -LiteralPath $Dir -PathType Container)) { return 'NO_DIR' }
    $sb = New-Object System.Text.StringBuilder
    $files = Get-ChildItem -LiteralPath $Dir -File -Recurse -Force | Sort-Object FullName
    foreach ($f in $files) {
        try {
            $h = (Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash
            $rel = $f.FullName.Substring($Dir.Length)
            [void]$sb.Append($rel).Append('=').Append($h).Append("`n")
        } catch {
            [void]$sb.Append($f.FullName).Append('=ERR').Append("`n")
        }
    }
    $bytes = [System.Text.Encoding]::UTF8.GetBytes($sb.ToString())
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        return ([System.BitConverter]::ToString($sha.ComputeHash($bytes)).Replace('-', ''))
    } finally {
        $sha.Dispose()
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

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：检查条件并返回可通过性（函数 `Test-PyImport`）
# 输入：`Py`（String）、`Mods`（String[]）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Test-Path`、`Join-Path`、`New-Object`、`Remove-Item`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、异常捕获与回退、返回结果。
# 优势：把检查条件封装成可复用函数，失败边界清楚；相比把断言写进长脚本，便于单独执行和定位回归。
function Test-PyImport {
    param([string]$Py, [string[]]$Mods)
    if (-not (Test-Path -LiteralPath $Py -PathType Leaf)) { return $false }
    $code = 'import ' + ($Mods -join ', ')
    # Use a temp probe file with explicit output capture to avoid PS 5.1 stderr redirect quirks
    $probe = Join-Path $env:TEMP ("venv_probe_" + [guid]::NewGuid().ToString('N') + ".py")
    [System.IO.File]::WriteAllText($probe, $code, (New-Object System.Text.UTF8Encoding($false)))
    try {
        $oldPath = $env:PYTHONPATH
        # Use the already-resolved $ProjectRoot (script-scope variable), not $PSScriptRoot
        $env:PYTHONPATH = $ProjectRoot
        # Call python via cmd.exe with output redirected to a file: PS 5.1 native stderr
        # plus $ErrorActionPreference can make $LASTEXITCODE unreliable in this scope.
        $outFile = Join-Path $env:TEMP ("venv_probe_out_" + [guid]::NewGuid().ToString('N') + ".txt")
        & $Py $probe > $outFile 2>&1
        $code = $LASTEXITCODE
        Remove-Item -LiteralPath $outFile -Force -ErrorAction SilentlyContinue
        $env:PYTHONPATH = $oldPath
        return ($code -eq 0)
    } finally {
        Remove-Item -LiteralPath $probe -Force -ErrorAction SilentlyContinue
    }
}

# ---------- 解析路径 ----------
try {
    $ProjectRoot = [System.IO.Path]::GetFullPath($ProjectRoot)
} catch {
    Write-Host "[失败] 项目根路径无效：$ProjectRoot（$($_.Exception.Message)）" -ForegroundColor Red
    exit 1
}
$VenvRoot = Join-Path $ProjectRoot '.venvs'
$RootVenv = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
$OrcPy    = Join-Path $VenvRoot 'orchestrator\Scripts\python.exe'
$PidRoot  = Join-Path $ProjectRoot '.pids'
$DataDir  = Join-Path $ProjectRoot 'data'

Write-Host '========== neuro-brain 原生部署自检 ==========' -ForegroundColor Cyan
Write-Host ("项目根：" + $ProjectRoot)
Write-Host ("开始时间：" + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))

$tmpWork = Join-Path $env:TEMP ("neuro-selftest-native-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $tmpWork -Force | Out-Null

try {
    $hashBefore = Get-TreeHash -Dir $DataDir

    # ============================================================
    # [1/6] 5 个 venv 与依赖
    # ============================================================
    Head '[1/6] 5 个 venv 与依赖就绪'
    $venvChecks = @(
        @{ Name = 'hindsight';    Py = (Join-Path $VenvRoot 'hindsight\Scripts\python.exe'); Mods = @('huggingface_hub', 'transformers') },
        @{ Name = 'lore';         Py = (Join-Path $VenvRoot 'lore\Scripts\python.exe');      Mods = @('lore.server.app') },
        @{ Name = 'mos';          Py = (Join-Path $VenvRoot 'mos\Scripts\python.exe');       Mods = @('memos.api.config', 'qdrant_client', 'neo4j') },
        @{ Name = 'orchestrator'; Py = $OrcPy;                                              Mods = @('mcp', 'orchestrator.brain') },
        @{ Name = '根.venv(codex)'; Py = $RootVenv;                                          Mods = @('mcp') }
    )
    $venvFail = @()
    foreach ($vc in $venvChecks) {
        $ready = Test-PyImport -Py $vc.Py -Mods $vc.Mods
        Info ("{0} : {1}" -f $vc.Name, $(if ($ready) { '就绪' } else { '缺失/导入失败' }))
        if (-not $ready) { $venvFail += $vc.Name }
    }
    if ($venvFail.Count -eq 0) {
        Report PASS 'venv与依赖' '5 个 venv（4 独立 + 根 .venv）关键依赖均可导入'
    } else {
        Report FAIL 'venv与依赖' ("未就绪：" + ($venvFail -join '、') + "；先跑 setup_native.ps1")
    }

    # ============================================================
    # [2/6] 5 个原生服务进程 + 三端点 health
    # ============================================================
    Head '[2/6] 5 个原生服务进程 + 三端点 health'
    $expected = @('neo4j', 'qdrant', 'hindsight', 'lore', 'mos')
    $procFail = @()
    foreach ($name in $expected) {
        $pf = Join-Path $PidRoot "$name.pid"
        if (-not (Test-Path -LiteralPath $pf -PathType Leaf)) {
            Info ("{0} : 无 PID 文件（未启动？）" -f $name)
            $procFail += $name
            continue
        }
        $idText = (Get-Content -LiteralPath $pf -Raw -ErrorAction SilentlyContinue).Trim()
        $procId = 0
        if ([int]::TryParse($idText, [ref]$procId)) {
            $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
            if ($proc) {
                Info ("{0} : PID={1} 进程名={2}" -f $name, $procId, $proc.ProcessName)
            } else {
                Info ("{0} : PID={1} 已不在运行" -f $name, $procId)
                $procFail += $name
            }
        } else {
            Info ("{0} : PID 文件内容非法" -f $name)
            $procFail += $name
        }
    }
    $portProbe = @(
        @{ Name = 'hindsight'; Port = 8888; Paths = @('/health', '/') },
        @{ Name = 'lore';      Port = 8765; Paths = @('/health', '') },
        @{ Name = 'mos';       Port = 8001; Paths = @('/health', '/docs', '') }
    )
    $portFail = @()
    foreach ($pp in $portProbe) {
        $okp = Test-HttpOk -Port $pp.Port -Paths $pp.Paths
        Info ("端口 {0} ({1}) : {2}" -f $pp.Port, $pp.Name, $(if ($okp) { 'HTTP 200' } else { '非200/不可达' }))
        if (-not $okp) { $portFail += ("{0}:{1}" -f $pp.Name, $pp.Port) }
    }
    if ($procFail.Count -eq 0 -and $portFail.Count -eq 0) {
        Report PASS '原生服务' '5 个进程在跑；8888/8765/8001 三端点均 HTTP 200'
    } else {
        $why = @()
        if ($procFail.Count -gt 0) { $why += ("进程缺失:" + ($procFail -join ',')) }
        if ($portFail.Count -gt 0) { $why += ("端口未就绪:" + ($portFail -join ',')) }
        Report FAIL '原生服务' (($why -join '；') + '；先跑 start_native.ps1 并查 logs\')
    }

    # ============================================================
    # [3/6] MCP 握手 + 11 工具（orchestrator venv）
    # ============================================================
    Head '[3/6] MCP 守护入口握手 + 11 工具'
    if (-not (Test-Path -LiteralPath $OrcPy -PathType Leaf)) {
        Report FAIL 'MCP握手' 'orchestrator venv python 缺失（见检查 1）'
    } elseif (-not (Test-Path -LiteralPath (Join-Path $ProjectRoot 'orchestrator\mcp_server_guardian.py') -PathType Leaf)) {
        Report FAIL 'MCP握手' '守护入口 orchestrator\mcp_server_guardian.py 不存在'
    } else {
        $hsPy = Join-Path $tmpWork 'probe_handshake.py'
        $hsDb = Join-Path $tmpWork 'handshake.db'
        [System.IO.File]::WriteAllText($hsPy, $PY_HANDSHAKE, (New-Object System.Text.UTF8Encoding($false)))
        $hsRaw = (& $OrcPy $hsPy $ProjectRoot $hsDb 2>$null)
        $hsRc = $LASTEXITCODE
        $hsLine = @($hsRaw) | Where-Object { "$_" -match '^\s*\{' } | Select-Object -Last 1
        $hs = $null
        if ($hsLine) { try { $hs = ("$hsLine" | ConvertFrom-Json) } catch { } }
        if ($hs) {
            Info ("initialize：{0}（protocol={1}）" -f $(if ($hs.init_ok) { 'OK' } else { '失败' }), $hs.protocol)
            Info ("tools/list：{0} 个；neuro_guard_*：{1} 个" -f $hs.tools, $hs.guard)
            Info ("守护工具：" + ($hs.guard_names -join ','))
            if ($hs.note) { Info ("备注：" + $hs.note) }
            if ($hsRc -eq 0) {
                Report PASS 'MCP握手' 'initialize OK；11 工具齐全（7 基础 + 4 守护），无 AttributeError'
            } else {
                $why = @()
                if (-not $hs.init_ok) { $why += 'initialize 未返回 protocolVersion' }
                if ($hs.tools -ne 11) { $why += "tools=$($hs.tools)≠11" }
                if ($hs.guard -ne 4) { $why += "guard=$($hs.guard)≠4" }
                if ($hs.attr_error) { $why += '出现 AttributeError' }
                Report FAIL 'MCP握手' ($why -join '；')
            }
        } else {
            Report FAIL 'MCP握手' ("握手探针无有效输出（rc=$hsRc）；检查 mcp 包与 orchestrator venv")
        }
    }

    # ============================================================
    # [4/6] codex 挂载识别
    # ============================================================
    Head '[4/6] codex 挂载识别（codex mcp list）'
    $codexCmd = Get-Command codex -ErrorAction SilentlyContinue
    if ($SkipMount) {
        Report SKIP 'codex挂载' '-SkipMount 指定，跳过'
    } elseif (-not $codexCmd) {
        Report SKIP 'codex挂载' '未检测到 codex CLI → 跳过'
    } else {
        $mcpList = (& $codexCmd.Source mcp list 2>&1 | Out-String)
        if ($mcpList -match 'neuro-brain') {
            if ($mcpList -match 'disabled') { Report FAIL 'codex挂载' '发现 neuro-brain 但状态 disabled；先跑 demo\mount_to_codex.ps1' }
            else { Report PASS 'codex挂载' 'codex mcp list 含 neuro-brain（未 disabled）' }
        } else {
            Report FAIL 'codex挂载' 'codex mcp list 未发现 neuro-brain；先跑 demo\mount_to_codex.ps1'
        }
    }

    # ============================================================
    # [5/6] 并发零漏记（临时库，orchestrator venv）
    # ============================================================
    Head '[5/6] 并发零漏记（临时库 20×20=400 + RLock 竞态）'
    if (-not (Test-Path -LiteralPath $OrcPy -PathType Leaf)) {
        Report FAIL '并发零漏记' 'orchestrator venv python 缺失（见检查 1）'
    } else {
        $ccPy = Join-Path $tmpWork 'probe_concurrency.py'
        $ccTd = Join-Path $tmpWork 'cc'
        New-Item -ItemType Directory -Path $ccTd -Force | Out-Null
        [System.IO.File]::WriteAllText($ccPy, $PY_CONCURRENCY, (New-Object System.Text.UTF8Encoding($false)))
        $ccRaw = (& $OrcPy $ccPy $ProjectRoot $ccTd 2>$null)
        $ccRc = $LASTEXITCODE
        $ccLine = @($ccRaw) | Where-Object { "$_" -match '^\s*\{' } | Select-Object -Last 1
        $cc = $null
        if ($ccLine) { try { $cc = ("$ccLine" | ConvertFrom-Json) } catch { } }
        if ($cc) {
            Info ("写入：stored={0}，error={1}（期望 400/0）" -f $cc.stored, $cc.errors)
            Info ("RLock 竞态：stored={0}，duplicate={1}，error={2}（期望 1/19/0）" -f $cc.dedup_stored, $cc.dedup_duplicate, $cc.dedup_errors)
            Info ("integrity_check：" + $cc.integrity)
            if ($cc.note) { Info ("备注：" + $cc.note) }
            if ($ccRc -eq 0) {
                Report PASS '并发零漏记' ("stored=$($cc.stored)/400，error=$($cc.errors)，integrity=$($cc.integrity)，RLock 去重正常")
            } else {
                $why = @()
                if ($cc.stored -ne 400) { $why += "stored=$($cc.stored)≠400" }
                if ($cc.errors -ne 0) { $why += "error=$($cc.errors)≠0" }
                if ($cc.integrity -ne 'ok') { $why += "integrity=$($cc.integrity)" }
                if ($cc.dedup_stored -ne 1 -or $cc.dedup_errors -ne 0) { $why += "RLock 竞态异常" }
                Report FAIL '并发零漏记' ($why -join '；')
            }
        } else {
            Report FAIL '并发零漏记' ("并发探针无有效输出（rc=$ccRc）")
        }
    }

    # ============================================================
    # [6/6] 生产数据零污染
    # ============================================================
    Head '[6/6] 生产数据零污染（data/ 前后哈希）'
    $hashAfter = Get-TreeHash -Dir $DataDir
    Info ("before：" + $hashBefore)
    Info ("after ：" + $hashAfter)
    if ($hashBefore -eq 'NO_DIR') { Report SKIP '零污染' 'data/ 目录不存在，未创建未污染' }
    elseif ($hashBefore -eq $hashAfter) { Report PASS '零污染' 'data/ 前后哈希一致，生产数据未被探针改写' }
    else { Report FAIL '零污染' 'data/ 前后哈希不一致！立即停止使用并贴回输出排查' }

    # ---------- 汇总表 + 退出码 ----------
    Write-Host "`n========== 自检汇总 ==========" -ForegroundColor Cyan
    $script:Rows | Format-Table -AutoSize | Out-Host
    Write-Host ("通过 {0} / 失败 {1} / 跳过 {2}（共 6 项）" -f `
        $script:PassCount, $script:FailCount, $script:SkipCount)
    Write-Host ("结束时间：" + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
    if ($script:FailCount -gt 0) {
        Write-Host ("总体结论：存在 {0} 项失败 → 退出码 1" -f $script:FailCount) -ForegroundColor Red
        exit 1
    }
    Write-Host '总体结论：无失败（跳过项为降级）→ 退出码 0' -ForegroundColor Green
    Write-Host '请将以上完整输出（含每项数字）贴回主理人做远程诊断。'
    exit 0
} finally {
    if (Test-Path -LiteralPath $tmpWork -PathType Container) {
        Remove-Item -LiteralPath $tmpWork -Recurse -Force -ErrorAction SilentlyContinue
    }
}
