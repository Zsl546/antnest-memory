# --- 蚁巢 PowerShell 源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，使用系统内置命令与 .NET 基础类型。
# 命名格式：函数使用 Verb-Noun；参数和局部变量使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，使用系统内置命令与 .NET 基础类型。
# 主要实现逻辑：按 PowerShell 管道和 AST/文件 API 顺序执行；函数前的说明解释局部输入、输出与副作用。
# 方案优势：参数化 PowerShell 脚本可直接调用系统 API，同时保留类型校验和结构化错误处理；
# 相比外部拼装命令字符串，显式参数和原生命令更容易审计、排错和跨 PowerShell 版本验证。
[CmdletBinding()]
param(
    [string]$PackageRoot = ''
)

# 校验蚁巢发布包的必需文件、目录分层、运行时污染、脚本语法、敏感信息和快照哈希。
# 根目录只允许当前安装入口；旧启动器必须留在 compat 兼容归档中。
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (-not $PackageRoot) { $PackageRoot = Split-Path -Parent $PSScriptRoot }
$PackageRoot = [System.IO.Path]::GetFullPath($PackageRoot)
$errors = New-Object System.Collections.Generic.List[string]

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Add-Error` 对应的单一 PowerShell 职责
# 输入：`Message`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Host`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Add-Error([string]$Message) {
    $errors.Add($Message)
    Write-Host "[失败] $Message" -ForegroundColor Red
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Add-Ok` 对应的单一 PowerShell 职责
# 输入：`Message`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Host`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Add-Ok([string]$Message) {
    Write-Host "[通过] $Message" -ForegroundColor Green
}

$required = @(
    'VERSION',
    'README.md',
    'LICENSE',
    'NOTICE.md',
    'SECURITY.md',
    'CONTRIBUTING.md',
    'SUPPORT.md',
    'CODE_OF_CONDUCT.md',
    'Install-AntNest.cmd',
    'Uninstall-AntNest.cmd',
    'compat\legacy-launchers\Install-ZhiShu.cmd',
    'compat\legacy-launchers\Uninstall-ZhiShu.cmd',
    'compat\legacy-launchers\Install-NeuroBrain.cmd',
    'compat\legacy-launchers\Uninstall-NeuroBrain.cmd',
    'compat\legacy-launchers\Install-TreeRing.cmd',
    'compat\legacy-launchers\Uninstall-TreeRing.cmd',
    'docs\README.md',
    'docs\getting-started\README.md',
    'docs\architecture\README.md',
    'docs\operations\README.md',
    'docs\reference\README.md',
    'docs\history\README.md',
    'docs\releases\README.md',
    'app\pyproject.toml',
    'app\orchestrator\mcp_server_guardian.py',
    'app\orchestrator\brain_hub.py',
    'app\docker\Dockerfile.hindsight',
    'app\docker\Dockerfile.lore',
    'app\docker\Dockerfile.mos',
    'app\docker\docker-compose.full.yml',
    'app\docker\lore_migrate_compat.py',
    'app\docker\mos-embed\server.py',
    'service\codex_bridge.py',
    'service\session_supervisor.py',
    'service\watchdog.ps1',
    'service\start_session_supervisor_hidden.ps1',
    'service\start_watchdog_hidden.ps1',
    'service\verify.py',
    'service\verify_session_lifecycle.py',
    'visualizer\README.md',
    'visualizer\start.cmd',
    'visualizer\verify.py',
    'visualizer\antnest_live\collector.py',
    'visualizer\antnest_live\config.py',
    'visualizer\antnest_live\launcher.py',
    'visualizer\antnest_live\server.py',
    'visualizer\antnest_live\topology.py',
    'visualizer\web\index.html',
    'visualizer\web\app.js',
    'visualizer\web\styles.css',
    'docs\architecture\diagrams\six-layer-structure.html',
    'docs\architecture\diagrams\six-layer-structure-2026-12-18.png',
    'locks\hindsight.requirements.txt',
    'locks\lore.requirements.txt',
    'locks\mos.requirements.txt',
    'installer\scripts\Install-AntNest.ps1',
    'installer\scripts\Uninstall-AntNest.ps1'
)
foreach ($relative in $required) {
    if (-not (Test-Path -LiteralPath (Join-Path $PackageRoot $relative))) {
        Add-Error "缺少必需文件：$relative"
    }
}
if ($errors.Count -eq 0) { Add-Ok "关键文件齐全：$($required.Count) 项" }

# 生产 Docker 编排与镜像构建文件必须成套存在，避免 Dockerfile 已引用而 ZIP
# 漏掉本地嵌入服务或迁移补丁，导致“核心代码同步、部署能力不同步”。
$composePath = Join-Path $PackageRoot 'app\docker\docker-compose.full.yml'
if (Test-Path -LiteralPath $composePath -PathType Leaf) {
    $composeText = Get-Content -LiteralPath $composePath -Raw -Encoding UTF8
    $composeMarkers = @(
        'HINDSIGHT_API_WORKER_ID',
        'mos_embed_server.py',
        'lore-app-data',
        'external: true',
        'LORE_API_KEY_required',
        'NEO4J_PASSWORD_required'
    )
    $missingMarkers = @($composeMarkers | Where-Object { $composeText -notmatch [regex]::Escape($_) })
    if ($missingMarkers.Count -gt 0) {
        Add-Error ("docker-compose.full.yml 缺少生产编排标记：" + ($missingMarkers -join ', '))
    } else {
        Add-Ok 'Docker 生产编排与离线嵌入依赖完整'
    }
}

# Dockerfile 必须真正复制迁移兼容脚本和离线嵌入服务；只保留 Compose 标记
# 无法防止“本机镜像可用、重新构建镜像失败”的发布偏差。
$loreDockerfile = Join-Path $PackageRoot 'app\docker\Dockerfile.lore'
if (Test-Path -LiteralPath $loreDockerfile -PathType Leaf) {
    $loreText = Get-Content -LiteralPath $loreDockerfile -Raw -Encoding UTF8
    $loreMarkers = @(
        'lore_migrate_compat.py',
        'model_quantized.onnx',
        '/root/.lore/models/all-MiniLM-L6-v2/model.onnx'
    )
    $missingLore = @($loreMarkers | Where-Object { $loreText -notmatch [regex]::Escape($_) })
    if ($missingLore.Count -gt 0) {
        Add-Error ("Dockerfile.lore 缺少生产构建标记：" + ($missingLore -join ', '))
    } else {
        Add-Ok 'Dockerfile.lore 已包含迁移兼容与离线模型复制'
    }
}

$mosDockerfile = Join-Path $PackageRoot 'app\docker\Dockerfile.mos'
if (Test-Path -LiteralPath $mosDockerfile -PathType Leaf) {
    $mosText = Get-Content -LiteralPath $mosDockerfile -Raw -Encoding UTF8
    $mosMarkers = @(
        'mos-embed/server.py',
        'onnxruntime',
        '/opt/minilm-onnx/',
        '/opt/minilm-onnx/model.onnx'
    )
    $missingMos = @($mosMarkers | Where-Object { $mosText -notmatch [regex]::Escape($_) })
    if ($missingMos.Count -gt 0) {
        Add-Error ("Dockerfile.mos 缺少生产构建标记：" + ($missingMos -join ', '))
    } else {
        Add-Ok 'Dockerfile.mos 已包含离线嵌入服务与模型复制'
    }
}

# watchdog 必须能从安装器配置或旧容器安全继承 Compose 必填凭据；
# 两个解析分支分别对应 Neo4j 的 `neo4j/<password>` 与 Lore 的 `KEY=value`。
$watchdogPath = Join-Path $PackageRoot 'service\watchdog.ps1'
if (Test-Path -LiteralPath $watchdogPath -PathType Leaf) {
    $watchdogText = Get-Content -LiteralPath $watchdogPath -Raw -Encoding UTF8
    $watchdogMarkers = @(
        'function Initialize-DockerComposeCredentials',
        'NEO4J_AUTH=neo4j/*',
        'LORE_API_KEY=*',
        'Initialize-DockerComposeCredentials -DockerExe $docker.Source'
    )
    $missingWatchdog = @($watchdogMarkers | Where-Object {
        $watchdogText -notmatch [regex]::Escape($_)
    })
    if ($missingWatchdog.Count -gt 0) {
        Add-Error ("watchdog 缺少安全凭据传递逻辑：" + ($missingWatchdog -join ', '))
    } else {
        Add-Ok 'watchdog 安全凭据继承逻辑完整'
    }
}

$version = (Get-Content -LiteralPath (Join-Path $PackageRoot 'VERSION') -Raw -Encoding UTF8).Trim()
$releaseNote = Join-Path $PackageRoot ('docs\releases\notes\v' + $version + '.md')
if (-not (Test-Path -LiteralPath $releaseNote -PathType Leaf)) {
    Add-Error "当前版本的发布说明缺失：docs/releases/notes/v$version.md"
} else {
    Add-Ok "当前版本发布说明存在：v$version"
}

$retiredLayoutPaths = @(
    'BRANDING.md',
    'release-notes',
    'docs\root',
    'docs\release',
    'docs\snapshot'
)
foreach ($relative in $retiredLayoutPaths) {
    if (Test-Path -LiteralPath (Join-Path $PackageRoot $relative)) {
        Add-Error "旧目录结构仍存在：$relative"
    }
}
if ($errors.Count -eq 0) { Add-Ok '文档与兼容目录分层符合当前规范' }

$retiredRootLaunchers = @(
    'Install-ZhiShu.cmd',
    'Uninstall-ZhiShu.cmd',
    'Install-NeuroBrain.cmd',
    'Uninstall-NeuroBrain.cmd',
    'Install-TreeRing.cmd',
    'Uninstall-TreeRing.cmd'
)
foreach ($relative in $retiredRootLaunchers) {
    if (Test-Path -LiteralPath (Join-Path $PackageRoot $relative)) {
        Add-Error "旧启动器混入根目录：$relative"
    }
}
if ($errors.Count -eq 0) { Add-Ok '根目录仅保留当前正式启动器' }

$forbiddenDirs = @(
    'app\data',
    'app\logs',
    'app\.venv',
    'app\.venvs',
    'app\.memos',
    'app\obsidian-vault',
    'service\logs',
    'service\pids',
    'service\backups',
    'visualizer\.runtime'
)
foreach ($relative in $forbiddenDirs) {
    if (Test-Path -LiteralPath (Join-Path $PackageRoot $relative)) {
        Add-Error "发布包混入运行时目录：$relative"
    }
}
if ($errors.Count -eq 0) { Add-Ok '未混入数据、虚拟环境、日志或备份目录' }

$forbiddenFiles = Get-ChildItem -LiteralPath $PackageRoot -Recurse -File | Where-Object {
    $relative = $_.FullName.Substring($PackageRoot.Length + 1)
    $relative -notmatch '^(\.git|dist)(\\|$)' -and (
        $relative -match '(^|\\)(__pycache__|\.memos|\.runtime|pids|logs|backups)(\\|$)' -or
        $_.Extension -in @('.db','.db-wal','.db-shm','.log','.pid','.pyc')
    )
}
if ($forbiddenFiles) {
    foreach ($file in $forbiddenFiles | Select-Object -First 20) {
        Add-Error ("发现禁止发布的运行文件：" + $file.FullName.Substring($PackageRoot.Length + 1))
    }
} elseif ($errors.Count -eq 0) {
    Add-Ok '未发现数据库、日志、PID 或字节码文件'
}

$psFiles = Get-ChildItem -LiteralPath $PackageRoot -Recurse -File -Filter '*.ps1'
foreach ($file in $psFiles) {
    $tokens = $null
    $parseErrors = $null
    [System.Management.Automation.Language.Parser]::ParseFile(
        $file.FullName,
        [ref]$tokens,
        [ref]$parseErrors
    ) | Out-Null
    if ($parseErrors.Count -gt 0) {
        Add-Error ("PowerShell 语法错误：" + $file.FullName + "；" +
            (($parseErrors | ForEach-Object { $_.Message }) -join ' | '))
    }
}
Add-Ok "PowerShell 语法检查：$($psFiles.Count) 个文件"

# Windows 计划任务和安装器仍可能使用 PowerShell 5.1；仅用 PowerShell 7 检查会漏掉
# UTF-8 无 BOM、PowerShell 7 专属语法等问题。这里调用系统自带 5.1 做第二遍解析。
$windowsPowerShell = 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe'
if (Test-Path -LiteralPath $windowsPowerShell -PathType Leaf) {
    $env:ANTNEST_PS51_SCAN_ROOT = $PackageRoot
    try {
        & $windowsPowerShell -NoProfile -Command @'
$files = Get-ChildItem -LiteralPath $env:ANTNEST_PS51_SCAN_ROOT -Recurse -File -Filter "*.ps1"
$bad = @()
foreach ($file in $files) {
    $tokens = $null
    $errors = $null
    [System.Management.Automation.Language.Parser]::ParseFile(
        $file.FullName,
        [ref]$tokens,
        [ref]$errors
    ) | Out-Null
    if ($errors.Count -gt 0) {
        $bad += ($file.FullName + "；" + (($errors | ForEach-Object { $_.Message }) -join " | "))
    }
}
if ($bad.Count -gt 0) {
    $bad | ForEach-Object { Write-Error $_ }
    exit 1
}
'@
        if ($LASTEXITCODE -ne 0) {
            Add-Error 'PowerShell 5.1 语法检查失败'
        } else {
            Add-Ok 'PowerShell 5.1 语法检查通过'
        }
    } finally {
        Remove-Item Env:ANTNEST_PS51_SCAN_ROOT -ErrorAction SilentlyContinue
    }
} else {
    Write-Host '[提示] 当前系统没有 Windows PowerShell 5.1，已跳过第二遍兼容解析。' -ForegroundColor Yellow
}

$pythonCommand = $null
$py = Get-Command py.exe -ErrorAction SilentlyContinue
if ($py) {
    & $py.Source -3.11 -c "import sys" 2>$null
    if ($LASTEXITCODE -eq 0) { $pythonCommand = @($py.Source, '-3.11') }
}
if (-not $pythonCommand) {
    $python = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($python) { $pythonCommand = @($python.Source) }
}
if ($pythonCommand) {
    $tempCache = Join-Path $env:TEMP ('neuro-pycache-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $tempCache -Force | Out-Null
    $oldCache = $env:PYTHONPYCACHEPREFIX
    $env:PYTHONPYCACHEPREFIX = $tempCache
    try {
        $exe = $pythonCommand[0]
        $prefix = @()
        if ($pythonCommand.Count -gt 1) { $prefix = $pythonCommand[1..($pythonCommand.Count - 1)] }
        & $exe @prefix -m compileall -q (Join-Path $PackageRoot 'app\orchestrator') (Join-Path $PackageRoot 'service')
        if ($LASTEXITCODE -ne 0) { Add-Error 'Python 源码编译检查失败' }
        else { Add-Ok 'Python 源码编译检查通过' }
        # 注释规范是可执行发布门：逐文件检查文件头、类和函数说明，避免后续任务只写代码不补注释。
        & $exe @prefix (Join-Path $PackageRoot 'scripts\Test-SourceComments.py') $PackageRoot
        if ($LASTEXITCODE -ne 0) { Add-Error '第一方源码中文注释审计失败' }
        else { Add-Ok '第一方源码中文注释审计通过' }
    } finally {
        $env:PYTHONPYCACHEPREFIX = $oldCache
        Remove-Item -LiteralPath $tempCache -Recurse -Force -ErrorAction SilentlyContinue
    }
} else {
    Add-Error '未找到 Python，无法执行源码编译检查'
}

$secretPatterns = @(
    'C:\\Users\\ZSL13',
    'C:/Users/ZSL13',
    'lore_sk_changeme',
    'neopass123',
    'LSLJCHOj6t3KiztyRenWhD',
    'Hpoe3Se1d4P3lXIoSGb2i5',
    '-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----',
    'gh[pousr]_[A-Za-z0-9]{20,}',
    'github_pat_[A-Za-z0-9_]{20,}',
    'AKIA[0-9A-Z]{16}'
)
$textFiles = Get-ChildItem -LiteralPath $PackageRoot -Recurse -File |
    Where-Object {
        $relativeTextPath = $_.FullName.Substring($PackageRoot.Length + 1)
        $_.Extension.ToLowerInvariant() -in @(
            '.md','.py','.yaml','.yml','.toml','.ps1','.sh','.txt','.json','.cmd','.example'
        ) -and $_.FullName -notmatch '\\.git\\|\\dist[^\\]*\\' -and
            $_.FullName -ne $PSCommandPath -and
            $relativeTextPath -ne 'scripts\Test-Package.ps1'
    }
foreach ($file in $textFiles) {
    $text = Get-Content -LiteralPath $file.FullName -Raw -Encoding UTF8
    foreach ($pattern in $secretPatterns) {
        if ($text -match $pattern) {
            $relative = $file.FullName.Substring($PackageRoot.Length + 1)
            Add-Error "敏感模式 '$pattern' 命中：$relative"
        }
    }
}
if ($errors.Count -eq 0) { Add-Ok "敏感信息扫描通过：$($textFiles.Count) 个文本文件" }

$validateScript = Join-Path $PackageRoot 'installer\scripts\Install-AntNest.ps1'
& pwsh -NoProfile -ExecutionPolicy Bypass -File $validateScript -ValidateOnly
if ($LASTEXITCODE -ne 0) { Add-Error '安装器只读校验失败' }
else { Add-Ok '安装器只读校验通过' }

$snapshotId = (Get-Content -LiteralPath (Join-Path $PackageRoot 'SNAPSHOT_ID') -Raw -Encoding UTF8).Trim()
$manifest = Join-Path $PackageRoot ('snapshots\' + $snapshotId + '\manifest.sha256')
if (Test-Path -LiteralPath $manifest) {
    $manifestErrors = 0
    foreach ($line in Get-Content -LiteralPath $manifest -Encoding UTF8) {
        if (-not $line.Trim()) { continue }
        if ($line -notmatch '^([0-9A-Fa-f]{64})\s{2}(.+)$') {
            Add-Error "快照清单格式错误：$line"
            continue
        }
        $expected = $Matches[1].ToUpperInvariant()
        $relative = $Matches[2].Replace('/', '\')
        $path = Join-Path $PackageRoot $relative
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
            Add-Error "快照文件缺失：$relative"
            $manifestErrors++
            continue
        }
        $actual = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash
        if ($actual -ne $expected) {
            Add-Error "快照哈希不一致：$relative"
            $manifestErrors++
        }
    }
    if ($manifestErrors -eq 0) { Add-Ok '快照 SHA-256 清单一致' }
} else {
    Write-Host '[提示] 尚未生成快照清单；构建 Release 前会自动生成。' -ForegroundColor Yellow
}

if ($errors.Count -gt 0) {
    Write-Host "`nPACKAGE_TEST_FAILED：$($errors.Count) 项" -ForegroundColor Red
    exit 1
}

Write-Host "`nPACKAGE_TEST_OK" -ForegroundColor Green
