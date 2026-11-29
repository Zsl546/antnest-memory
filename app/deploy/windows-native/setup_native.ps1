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
    [switch]$SkipModelDownload
)

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

$script:PassCount = 0
$script:FailCount = 0
$script:SkipCount = 0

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
function Head { param([string]$m) Write-Host ("`n=== " + $m + " ===") -ForegroundColor Cyan }

# ---------- 解析项目根 ----------
try {
    $ProjectRoot = [System.IO.Path]::GetFullPath($ProjectRoot)
} catch {
    Write-Host "[失败] 项目根路径无效：$ProjectRoot（$($_.Exception.Message)）" -ForegroundColor Red
    exit 1
}

$VenvRoot  = Join-Path $ProjectRoot '.venvs'
$ModelDir  = Join-Path $ProjectRoot 'models\minilm-onnx'
$PipIndex  = 'https://mirrors.aliyun.com/pypi/simple'
$HfMirror  = 'https://hf-mirror.com'

Write-Host '========== neuro-brain 原生部署 · 环境准备 ==========' -ForegroundColor Cyan
Write-Host ("项目根：" + $ProjectRoot)
Write-Host ("开始时间：" + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))

# ---------- 定位 Python（优先 py -3.11 启动器，回退 PATH 上的 python）----------
$PythonBase = $null
$pyCmd = Get-Command py -ErrorAction SilentlyContinue
if ($pyCmd) {
    & $pyCmd.Source -3.11 -c "import sys; sys.exit(0)" 2>$null
    if ($LASTEXITCODE -eq 0) { $PythonBase = @($pyCmd.Source, '-3.11') }
}
if (-not $PythonBase) {
    $pythonCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pythonCmd) {
        $ver = (& $pythonCmd.Source -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>&1 | Out-String).Trim()
        if ($LASTEXITCODE -eq 0 -and $ver -match '^3\.(10|11|12)') { $PythonBase = @($pythonCmd.Source) }
    }
}
if (-not $PythonBase) {
    Report FAIL 'Python 探测' '未找到 Python 3.10/3.11/3.12。请安装 Python 3.11（勾选 Add to PATH）后重试'
    Write-Host ("总体：失败 {0} 项 → 退出码 1" -f $script:FailCount) -ForegroundColor Red
    exit 1
}
Report PASS 'Python 探测' ("基础解释器：" + ($PythonBase -join ' '))

# ---------- 工具函数 ----------
# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：读取并返回状态、配置或对象（函数 `Get-VenvPython`）
# 输入：`Name`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Join-Path`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含返回结果。
# 优势：把目标选择和副作用集中在一个函数中，便于校验参数、复用调用并统一错误处理；相比散落命令更容易审计影响范围。
function Get-VenvPython {
    param([string]$Name)
    return (Join-Path $VenvRoot "$Name\Scripts\python.exe")
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Ensure-Venv` 对应的单一 PowerShell 职责
# 输入：`Name`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Join-Path`、`Get-VenvPython`、`Test-Path`、`Info`、`New-Item`、`Out-Null`、`Report`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、异常捕获与回退、返回结果。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Ensure-Venv {
    param([string]$Name)
    $dir = Join-Path $VenvRoot $Name
    $py  = Get-VenvPython -Name $Name
    if (Test-Path -LiteralPath $py -PathType Leaf) {
        Info ("venv 已存在，复用：$dir")
        return $true
    }
    try {
        New-Item -ItemType Directory -Path $VenvRoot -Force | Out-Null
        $pyExe = $PythonBase[0]
        $baseArgs = @()
        if ($PythonBase.Count -gt 1) { $baseArgs = $PythonBase[1..($PythonBase.Count-1)] }
        $venvArgs = $baseArgs + @('-m', 'venv', $dir)
        & $pyExe @venvArgs 2>&1 | Out-Null
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $py -PathType Leaf)) {
            Report FAIL ("建 venv:" + $Name) "venv 创建失败，请检查 Python 安装是否完整"
            return $false
        }
        Info ("已创建 venv：$dir")
        return $true
    } catch {
        Report FAIL ("建 venv:" + $Name) $_.Exception.Message
        return $false
    }
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：执行可复用的内部或外部流程（函数 `Invoke-Pip`）
# 输入：`Name`（String）、`Label`（String）、`Packages`（String[]）、`NoDeps`（SwitchParameter）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Get-VenvPython`、`Test-Path`、`Report`、`ForEach-Object`、`Info`、`Out-String`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、循环处理、返回结果。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Invoke-Pip {
    param(
        [string]$Name,
        [string]$Label,
        [string[]]$Packages,
        [switch]$NoDeps
    )
    $py = Get-VenvPython -Name $Name
    if (-not (Test-Path -LiteralPath $py -PathType Leaf)) {
        Report FAIL $Label ("venv python 缺失：" + $py)
        return $false
    }
    $argsList = @('-m', 'pip', 'install', '--disable-pip-version-check', '--index-url', $PipIndex)
    if ($NoDeps) { $argsList += '--no-deps' }
    $argsList += $Packages
    & $py @argsList 2>&1 | ForEach-Object { Info ("$_" | Out-String).Trim() }
    if ($LASTEXITCODE -ne 0) {
        Report FAIL $Label "pip 安装失败（退出码 $LASTEXITCODE）。可换网络或手动执行上方 pip 命令。"
        return $false
    }
    Report PASS $Label ("已装：" + ($Packages -join ' '))
    return $true
}

# 唯一临时工作目录（内嵌 Python 脚本都放这里）
$tmpWork = Join-Path $env:TEMP ("neuro-setup-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $tmpWork -Force | Out-Null

try {
    # ============================================================
    # [1/4] 建立 4 个独立 venv
    # ============================================================
    Head '1/4 建立独立 venv'
    $venvOk = $true
    foreach ($n in @('hindsight', 'lore', 'mos', 'orchestrator')) {
        if (-not (Ensure-Venv -Name $n)) { $venvOk = $false }
    }
    if ($venvOk) {
        Report PASS '独立 venv' 'hindsight / lore / mos / orchestrator 四个 venv 就绪'
    } else {
        Report FAIL '独立 venv' '至少一个 venv 创建失败（见上）'
    }

    # ============================================================
    # [2/4] 各 venv 安装锁定依赖（版本对齐 docker/Dockerfile.*）
    # ============================================================
    Head '2/4 安装各引擎依赖（版本锁定）'

    # --- hindsight ---
    if ($venvOk) {
        $ok1 = Invoke-Pip -Name 'hindsight' -Label 'hindsight 依赖' `
            -Packages @('hindsight-api', 'huggingface_hub==0.36.2')
        # Dockerfile.hindsight 步骤 0：镜像自带 tokenizers 0.23.3 与 transformers 4.x 冲突，
        # 故在原生 venv 里同样强制锁成自洽组合 4.46.3 / 0.20.3。
        if ($ok1) {
            $ok1 = Invoke-Pip -Name 'hindsight' -Label 'hindsight transformers 锁版本' `
                -Packages @('transformers==4.46.3', 'tokenizers==0.20.3')
        }
        if ($ok1) {
            $cli = Join-Path $VenvRoot 'hindsight\Scripts\hindsight-api.exe'
            if (Test-Path -LiteralPath $cli -PathType Leaf) {
                Report PASS 'hindsight CLI' $cli
            } else {
                Report FAIL 'hindsight CLI' "未找到 $cli （hindsight-api 控制台脚本未生成；换镜像源或手动 pip install hindsight-api 排查）"
            }
        }
    } else { Report SKIP 'hindsight 依赖' 'venv 未就绪，跳过' }

    # --- lore ---
    if ($venvOk) {
        $ok2 = Invoke-Pip -Name 'lore' -Label 'lore 依赖' `
            -Packages @('lore-sdk[server,solo,mcp]==1.4.2', 'httpx==0.28.1', 'uvicorn', 'huggingface_hub==0.36.2')
        if ($ok2) {
            $pyLore = Get-VenvPython -Name 'lore'
            $probe = Join-Path $tmpWork 'probe_lore.py'
            [System.IO.File]::WriteAllText($probe,
                "import lore.server.app`nprint('LORE_IMPORT_OK')`n",
                (New-Object System.Text.UTF8Encoding($false)))
            $null = & $pyLore $probe 2>&1
            if ($LASTEXITCODE -eq 0) { Report PASS 'lore import 校验' 'lore.server.app 可导入' }
            else { Report FAIL 'lore import 校验' 'lore.server.app 导入失败（版本/依赖冲突），贴回 pip 输出排查' }
        }
    } else { Report SKIP 'lore 依赖' 'venv 未就绪，跳过' }

    # --- mos (MemoryOS) ---
    if ($venvOk) {
        # 与 Dockerfile.mos 一致：先 --no-deps 装本体，再逐项锁版本，绕开 pip 回溯地狱
        $ok3 = Invoke-Pip -Name 'mos' -Label 'mos 本体(--no-deps)' `
            -Packages @('MemoryOS==2.0.33') -NoDeps
        if ($ok3) {
            $mosDeps = @(
                'pydantic>=2,<3', 'pydantic-settings', 'typing-inspection', 'typing_extensions',
                'numpy>=1.26,<3', 'sqlalchemy>=2,<3', 'httpx>=0.27', 'tenacity', 'cachetools',
                'python-dateutil', 'pymysql', 'openai>=1.77,<2', 'prometheus-client',
                'concurrent-log-handler', 'regex', 'tqdm', 'filelock', 'fsspec', 'packaging',
                'pyyaml', 'requests', 'transformers==4.46.3', 'tokenizers==0.20.3',
                'huggingface_hub==0.36.2', 'safetensors==0.4.5', 'charset_normalizer',
                'ollama', 'httpcore', 'h11', 'anyio', 'sniffio', 'scikit-learn', 'chonkie',
                'jieba', 'pika', 'redis', 'pymongo', 'qdrant-client', 'neo4j',
                'fastapi==0.115.14', 'starlette==0.41.3', 'uvicorn[standard]>=0.30'
            )
            $ok3 = Invoke-Pip -Name 'mos' -Label 'mos 依赖集(锁定)' -Packages $mosDeps
        }
        if ($ok3) {
            # Dockerfile.mos 的 tokenizer patch 在 Windows 上等价实现：
            # 把 memos/api/config.py 里硬编码的 "gpt2" 改为 chonkie 内置 "character"（零网络、零模型）
            $pyMos = Get-VenvPython -Name 'mos'
            $patch = Join-Path $tmpWork 'patch_mos_tokenizer.py'
            $patchCode = @'
import sys, os
try:
    import memos.api.config as c
except Exception as e:
    print("PATCH_IMPORT_FAIL", repr(e)); sys.exit(2)
p = c.__file__
s = open(p, encoding="utf-8").read()
old = '"tokenizer_or_token_counter": "gpt2"'
new = '"tokenizer_or_token_counter": "character"'
n = s.count(old)
if n:
    open(p, "w", encoding="utf-8").write(s.replace(old, new))
    print("PATCH_OK", n, p)
else:
    print("PATCH_NOOP_ALREADY_CHARACTER", p)
'@
            [System.IO.File]::WriteAllText($patch, $patchCode, (New-Object System.Text.UTF8Encoding($false)))
            $patchOut = (& $pyMos $patch 2>&1 | Out-String).Trim()
            Info $patchOut
            if ($LASTEXITCODE -eq 0 -and $patchOut -match 'PATCH_OK|PATCH_NOOP') {
                Report PASS 'mos tokenizer 离线补丁' 'config.py 的 gpt2 → character（零联网下载）'
            } else {
                Report FAIL 'mos tokenizer 离线补丁' '补丁未生效；mos 会尝试联网下 gpt2，零 Key 满血可能失败'
            }
        }
    } else { Report SKIP 'mos 依赖' 'venv 未就绪，跳过' }

    # --- orchestrator：mcp + 本地 editable 安装 ---
    if ($venvOk) {
        $pyOrc = Get-VenvPython -Name 'orchestrator'
        $ok4 = Invoke-Pip -Name 'orchestrator' -Label 'orchestrator mcp' `
            -Packages @('mcp')
        if ($ok4) {
            $argsList = @('-m', 'pip', 'install', '--disable-pip-version-check',
                          '--index-url', $PipIndex, '-e', $ProjectRoot)
            & $pyOrc @argsList 2>&1 | ForEach-Object { Info ("$_" | Out-String).Trim() }
            if ($LASTEXITCODE -eq 0) {
                Report PASS 'orchestrator 本地安装' 'pip install -e .（守护入口 mcp_server_guardian 可用）'
            } else {
                Report FAIL 'orchestrator 本地安装' 'editable 安装失败，检查 pyproject.toml 与项目根'
            }
        }
    } else { Report SKIP 'orchestrator 依赖' 'venv 未就绪，跳过' }

    # --- 根 .venv（第 5 个 venv）：demo/mount_to_codex.ps1 硬编码使用它，必须保留 ---
    $rootVenvDir = Join-Path $ProjectRoot '.venv'
    $rootVenvPy  = Join-Path $rootVenvDir 'Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $rootVenvPy -PathType Leaf)) {
        try {
            $pyExe = $PythonBase[0]
            $baseArgs = @()
            if ($PythonBase.Count -gt 1) { $baseArgs = $PythonBase[1..($PythonBase.Count-1)] }
            $rootVenvArgs = $baseArgs + @('-m', 'venv', $rootVenvDir)
            & $pyExe @rootVenvArgs 2>&1 | Out-Null
        } catch { }
    }
    if (Test-Path -LiteralPath $rootVenvPy -PathType Leaf) {
        $rootMcpArgs = @('-m', 'pip', 'install', '--disable-pip-version-check', '--index-url', $PipIndex, 'mcp')
        & $rootVenvPy @rootMcpArgs 2>&1 | ForEach-Object { Info ("$_" | Out-String).Trim() }
        if ($LASTEXITCODE -eq 0) { Report PASS '根 .venv (codex挂载)' 'mcp 就绪，demo\mount_to_codex.ps1 可直接用' }
        else { Report FAIL '根 .venv (codex挂载)' 'mcp 安装失败，codex 挂载可能不可用' }
    } else {
        Report FAIL '根 .venv (codex挂载)' '根 .venv 创建失败；codex 挂载脚本硬编码此路径'
    }

    # ============================================================
    # [3/4] 预置离线模型（hindsight 与 lore 共用）
    # ============================================================
    Head '3/4 预置离线模型 Xenova/all-MiniLM-L6-v2（量化 ONNX, dim=384）'
    if ($SkipModelDownload) {
        Report SKIP '离线模型' '-SkipModelDownload 指定，跳过下载'
        Info ("请手动把 5 个文件放到：" + $ModelDir)
        Info '所需文件：onnx/model_quantized.onnx、config.json、tokenizer.json、tokenizer_config.json、vocab.txt'
        Info ("加速下载：设置环境变量 HF_ENDPOINT=" + $HfMirror + " 后，用 huggingface_hub.hf_hub_download(repo_id='Xenova/all-MiniLM-L6-v2', filename=<上列文件>, local_dir='" + ($ModelDir -replace '\\','/') + "') 逐个下载")
    } else {
        try {
            New-Item -ItemType Directory -Path $ModelDir -Force | Out-Null
            $pyH = Get-VenvPython -Name 'hindsight'
            $dl = Join-Path $tmpWork 'download_model.py'
            $dlCode = @'
import os, sys
from huggingface_hub import hf_hub_download
dst = sys.argv[1]
files = [
    "onnx/model_quantized.onnx", "config.json", "tokenizer.json",
    "tokenizer_config.json", "vocab.txt",
]
missing = []
for f in files:
    try:
        p = hf_hub_download(repo_id="Xenova/all-MiniLM-L6-v2", filename=f, local_dir=dst)
        print("downloaded", p)
    except Exception as e:
        missing.append(f)
        print("FAILED", f, str(e)[:120])
print("MODEL_MISSING", len(missing), ",".join(missing))
sys.exit(1 if missing else 0)
'@
            [System.IO.File]::WriteAllText($dl, $dlCode, (New-Object System.Text.UTF8Encoding($false)))
            $oldHF = $env:HF_ENDPOINT
            $env:HF_ENDPOINT = $HfMirror
            $dlOut = (& $pyH $dl $ModelDir 2>&1 | Out-String).Trim()
            $env:HF_ENDPOINT = $oldHF
            ($dlOut -split "`n") | ForEach-Object { if ($_) { Info $_.Trim() } }
            if ($LASTEXITCODE -eq 0) {
                $onnx = Join-Path $ModelDir 'onnx\model_quantized.onnx'
                if (Test-Path -LiteralPath $onnx -PathType Leaf) {
                    Report PASS '离线模型' ("已缓存到 " + $ModelDir + "（含量化 ONNX）")
                } else {
                    Report FAIL '离线模型' '下载返回 0 但量化 ONNX 文件缺失，请检查目录结构'
                }
            } else {
                Report FAIL '离线模型' '部分文件下载失败（见上）。可设置 HF_ENDPOINT 镜像后重跑，或用 -SkipModelDownload 手动放置'
            }
        } catch {
            Report FAIL '离线模型' $_.Exception.Message
        }
    }

    # ============================================================
    # [4/4] Neo4j / Qdrant 原生安装指引（手动，不代装）
    # ============================================================
    Head '4/4 Neo4j / Qdrant 原生安装指引（需手动执行）'
    Report SKIP 'Neo4j' '脚本不代装；请用 winget 或官方 zip：winget install Neo4j.Neo4j，或下载 neo4j-community-5.26-windows.zip 解压到 C:\neo4j'
    Info '  设密码：安装器会生成随机密码并写入服务配置；不要使用示例或固定密码'
    Info '  启动：C:\neo4j\bin\neo4j.bat console（bolt 端口 7687）'
    Report SKIP 'Qdrant' '脚本不代装；下载 qdrant-x86_64-pc-windows-msvc.zip，解压得 qdrant.exe，放到 C:\qdrant\qdrant.exe'
    Info '  启动：C:\qdrant\qdrant.exe（HTTP 6333，单 exe 无需安装）'

    # ---------- 汇总 ----------
    Write-Host "`n========== 环境准备汇总 ==========" -ForegroundColor Cyan
    Write-Host ("通过 {0} / 失败 {1} / 跳过 {2}" -f $script:PassCount, $script:FailCount, $script:SkipCount)
    Info '下一步：powershell -ExecutionPolicy ByPass -File .\deploy\windows-native\start_native.ps1'
    if ($script:FailCount -gt 0) {
        Write-Host ("存在 {0} 项失败 → 退出码 1" -f $script:FailCount) -ForegroundColor Red
        exit 1
    }
    Write-Host '环境准备完成 → 退出码 0' -ForegroundColor Green
    exit 0
} finally {
    if (Test-Path -LiteralPath $tmpWork -PathType Container) {
        Remove-Item -LiteralPath $tmpWork -Recurse -Force -ErrorAction SilentlyContinue
    }
}
