# --- 蚁巢 PowerShell 源码说明 ---
# 注释版本：2026-12-13-v1
# 语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，调用 Python 3.11。
# 命名格式：函数使用 Verb-Noun；参数和局部变量使用 PascalCase。
# 文件目的：在无生产数据库、无外部 MCP 的 CI 环境中执行核心离线回归。
# 主要实现逻辑：定位 Python，设置 UTF-8/PYTHONPATH，逐个运行召回、守护并发、
#   R2 修复、强化层、守护对抗测试和只读可视化监视器；任一失败立即以非零退出码结束。
# 方案优势：相比完整落地验证依赖正在运行的五引擎，本套回归可在 GitHub
#   Windows runner 上重复执行，并能覆盖本次修复最关键的相关性和跨进程竞态。
# 输入：可选 -PythonExe 指定解释器。
# 输出：每个套件名称及最终 PASS；失败时保留原始退出码。
# 副作用：只调用测试脚本；测试内部仅使用临时目录。
[CmdletBinding()]
param(
    [string]$PythonExe = ''
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PackageRoot = [System.IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
$AppRoot = Join-Path $PackageRoot 'app'

if (-not $PythonExe) {
    $candidates = @(
        (Join-Path $PackageRoot '.venv\Scripts\python.exe'),
        (Join-Path $AppRoot '.venv\Scripts\python.exe')
    )
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            $PythonExe = $candidate
            break
        }
    }
}
if (-not $PythonExe) {
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py) {
        & $py.Source -3.11 -c "import sys" 2>$null
        if ($LASTEXITCODE -eq 0) { $PythonExe = $py.Source }
    }
}
if (-not $PythonExe) {
    $python = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($python) { $PythonExe = $python.Source }
}
if (-not $PythonExe) {
    throw '未找到 Python 3.11，无法执行核心回归。'
}

$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONPATH = $AppRoot
$env:PYTHONDONTWRITEBYTECODE = '1'
$runtimeRoot = Join-Path ([System.IO.Path]::GetTempPath()) (
    'antnest-core-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $runtimeRoot -Force | Out-Null
$env:NEURO_DB_PATH = Join-Path $runtimeRoot 'memory.db'
$env:NEURO_VAULT_PATH = Join-Path $runtimeRoot 'obsidian-vault'
$env:NEURO_LIBRARY_ROOT = Join-Path $runtimeRoot 'knowledge-base'

$suites = @(
    @{ Name = '召回相关性与分类'; Script = 'app\demo\verify_recall_quality.py' },
    @{ Name = '守护并发收敛'; Script = 'app\demo\verify_guardian_consolidation.py' },
    @{ Name = 'R2 核心修复'; Script = 'app\demo\verify_r2_fix.py' },
    @{ Name = '守护基础验收'; Script = 'app\demo\verify_guardian.py' },
    @{ Name = '输出回写契约'; Script = 'app\demo\verify_output_bridge.py' },
    @{ Name = '只读可视化监视器'; Script = 'visualizer\verify.py' }
)

try {
    foreach ($suite in $suites) {
        Write-Host "`n=== $($suite.Name) ===" -ForegroundColor Cyan
        $scriptPath = Join-Path $PackageRoot $suite.Script
        if (-not (Test-Path -LiteralPath $scriptPath -PathType Leaf)) {
            throw "核心回归脚本缺失：$($suite.Script)"
        }
        if ($PythonExe -like '*py.exe') {
            & $PythonExe -3.11 $scriptPath
        } else {
            & $PythonExe $scriptPath
        }
        if ($LASTEXITCODE -ne 0) {
            throw "核心回归失败：$($suite.Name)，退出码 $LASTEXITCODE"
        }
    }
} finally {
    Remove-Item -LiteralPath $runtimeRoot -Recurse -Force -ErrorAction SilentlyContinue
}

Write-Host "`nCORE_REGRESSION_OK suites=$($suites.Count)" -ForegroundColor Green
