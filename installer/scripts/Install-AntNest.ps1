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
    # 默认安装到兼容目录，品牌改名不迁移已有数据。
    [string]$InstallRoot = (Join-Path $env:LOCALAPPDATA 'NeuroBrain'),
    # 可复用本机已有的 Neo4j，避免重复下载。
    [string]$Neo4jHome = '',
    # 可复用本机已有的 Qdrant 可执行文件。
    [string]$QdrantExe = '',
    # 离线安装时提供的 Neo4j ZIP。
    [string]$Neo4jZipPath = '',
    # 离线安装时提供的 Qdrant ZIP。
    [string]$QdrantZipPath = '',
    # Python 包索引地址，可切换到镜像。
    [string]$PipIndexUrl = 'https://pypi.org/simple',
    # 仅准备文件和环境，不注册 Windows 计划任务。
    [switch]$SkipServiceRegistration,
    # 不修改 Codex MCP 配置。
    [switch]$SkipCodexConfig,
    # 只执行只读环境校验。
    [switch]$ValidateOnly,
    # 允许覆盖可重建文件，但运行时数据仍受保护。
    [switch]$Force
)

# 蚁巢 Windows 安装器：准备 Python、Java、Neo4j、Qdrant、模型、
# 常驻服务和 Codex MCP 配置。默认保留已有业务数据。
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8

$PackageRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$Version = (Get-Content -LiteralPath (Join-Path $PackageRoot 'VERSION') -Raw -Encoding UTF8).Trim()
$InstallRoot = [System.IO.Path]::GetFullPath($InstallRoot)
$AppRoot = Join-Path $InstallRoot 'app'
$ServiceRoot = Join-Path $InstallRoot 'service'
$ToolsRoot = Join-Path $InstallRoot 'tools'
$LogRoot = Join-Path $InstallRoot 'logs'
$StateFile = Join-Path $InstallRoot 'install-state.json'

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：生成并写回目标内容（函数 `Write-Step`）
# 输入：`Message`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Host`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：把目标选择和副作用集中在一个函数中，便于校验参数、复用调用并统一错误处理；相比散落命令更容易审计影响范围。
function Write-Step([string]$Message) {
    Write-Host "`n==> $Message" -ForegroundColor Cyan
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：生成并写回目标内容（函数 `Write-Ok`）
# 输入：`Message`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Host`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：把目标选择和副作用集中在一个函数中，便于校验参数、复用调用并统一错误处理；相比散落命令更容易审计影响范围。
function Write-Ok([string]$Message) {
    Write-Host "    [通过] $Message" -ForegroundColor Green
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：生成并写回目标内容（函数 `Write-Info`）
# 输入：`Message`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Host`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：把目标选择和副作用集中在一个函数中，便于校验参数、复用调用并统一错误处理；相比散落命令更容易审计影响范围。
function Write-Info([string]$Message) {
    Write-Host "    $Message" -ForegroundColor DarkGray
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Fail` 对应的单一 PowerShell 职责
# 输入：`Message`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体未发现显式命令调用；副作用主要来自变量赋值或 PowerShell 表达式求值。
# 实现：按函数体顺序执行命令和赋值。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Fail([string]$Message) {
    throw $Message
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：检查条件并返回可通过性（函数 `Test-IsAdmin`）
# 输入：无显式参数；可通过脚本变量或调用环境获得输入。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `New-Object`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含返回结果。
# 优势：把检查条件封装成可复用函数，失败边界清楚；相比把断言写进长脚本，便于单独执行和定位回归。
function Test-IsAdmin {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：解析路径、对象或标识（函数 `Resolve-Python311`）
# 输入：无显式参数；可通过脚本变量或调用环境获得输入。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Get-Command`、`Out-String`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、异常捕获与回退、返回结果。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Resolve-Python311 {
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py) {
        try {
            $candidate = (& $py.Source -3.11 -c "import sys; print(sys.executable)" 2>$null | Out-String).Trim()
            if ($LASTEXITCODE -eq 0 -and $candidate) {
                return $candidate
            }
        } catch {
        }
    }
    $python = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($python) {
        $version = (& $python.Source -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null | Out-String).Trim()
        if ($LASTEXITCODE -eq 0 -and $version -match '^3\.(10|11|12)$') {
            return $python.Source
        }
    }
    return $null
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Ensure-Python311` 对应的单一 PowerShell 职责
# 输入：无显式参数；可通过脚本变量或调用环境获得输入。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Resolve-Python311`、`Write-Ok`、`Get-Command`、`Fail`、`Write-Step`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、返回结果。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Ensure-Python311 {
    $python = Resolve-Python311
    if ($python) {
        Write-Ok "Python: $python"
        return $python
    }

    $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
    if (-not $winget) {
        Fail '未找到 Python 3.10-3.12，且 winget 不可用。请手动安装 Python 3.11 后重试。'
    }
    Write-Step '安装 Python 3.11'
    & $winget.Source install --id Python.Python.3.11 --exact --silent `
        --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) {
        Fail 'Python 3.11 安装失败。请手动安装并勾选 Add Python to PATH。'
    }
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' +
                [Environment]::GetEnvironmentVariable('Path', 'User')
    $python = Resolve-Python311
    if (-not $python) {
        Fail 'Python 3.11 已调用 winget，但当前会话仍无法定位解释器。请重新打开终端或重启后重试。'
    }
    Write-Ok "Python: $python"
    return $python
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：执行可复用的内部或外部流程（函数 `Invoke-Download`）
# 输入：`Uri`（String）、`OutFile`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Info`、`Invoke-WebRequest`、`Get-Command`、`Test-Path`、`Get-Item`、`Fail`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、异常捕获与回退。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Invoke-Download([string]$Uri, [string]$OutFile) {
    Write-Info "下载：$Uri"
    $oldProgress = $ProgressPreference
    $ProgressPreference = 'SilentlyContinue'
    try {
        Invoke-WebRequest -Uri $Uri -OutFile $OutFile -UseBasicParsing `
            -Headers @{ 'User-Agent' = "AntNestMemoryInstaller/$Version" } -TimeoutSec 300
    } catch {
        $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
        if (-not $curl) { throw }
        & $curl.Source -L --fail --retry 3 --connect-timeout 30 `
            -A "AntNestMemoryInstaller/$Version" -o $OutFile $Uri
        if ($LASTEXITCODE -ne 0) { throw "下载失败：$Uri" }
    } finally {
        $ProgressPreference = $oldProgress
    }
    if (-not (Test-Path -LiteralPath $OutFile -PathType Leaf) -or (Get-Item $OutFile).Length -eq 0) {
        Fail "下载文件为空：$Uri"
    }
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Expand-ZipToFolder` 对应的单一 PowerShell 职责
# 输入：`ZipPath`（String）、`Destination`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Test-Path`、`Remove-Item`、`New-Item`、`Out-Null`、`Expand-Archive`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Expand-ZipToFolder([string]$ZipPath, [string]$Destination) {
    if (Test-Path -LiteralPath $Destination) {
        Remove-Item -LiteralPath $Destination -Recurse -Force
    }
    New-Item -ItemType Directory -Path $Destination -Force | Out-Null
    Expand-Archive -LiteralPath $ZipPath -DestinationPath $Destination -Force
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Find-FirstFile` 对应的单一 PowerShell 职责
# 输入：`Root`（String）、`Name`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Get-ChildItem`、`Select-Object`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Find-FirstFile([string]$Root, [string]$Name) {
    Get-ChildItem -LiteralPath $Root -Recurse -File -Filter $Name |
        Select-Object -First 1 -ExpandProperty FullName
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：创建目录、对象或配置结构（函数 `New-RandomHex`）
# 输入：`Bytes`（Int32），默认 `24`。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `New-Object`、`ForEach-Object`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含循环处理、异常捕获与回退、返回结果。
# 优势：把目标选择和副作用集中在一个函数中，便于校验参数、复用调用并统一错误处理；相比散落命令更容易审计影响范围。
function New-RandomHex([int]$Bytes = 24) {
    $buffer = New-Object byte[] $Bytes
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $rng.GetBytes($buffer)
    } finally {
        $rng.Dispose()
    }
    return -join ($buffer | ForEach-Object { $_.ToString('x2') })
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：解析路径、对象或标识（函数 `Resolve-JavaHome`）
# 输入：无显式参数；可通过脚本变量或调用环境获得输入。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Test-Path`、`Join-Path`、`Where-Object`、`Get-ChildItem`、`Sort-Object`、`Select-Object`、`Get-Command`、`Write-Step` 等；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、循环处理、返回结果。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Resolve-JavaHome {
    if ($env:JAVA_HOME -and (Test-Path -LiteralPath (Join-Path $env:JAVA_HOME 'bin\java.exe'))) {
        return $env:JAVA_HOME
    }
    $roots = @(
        (Join-Path $env:ProgramFiles 'Microsoft'),
        (Join-Path $env:ProgramFiles 'Eclipse Adoptium')
    ) | Where-Object { Test-Path -LiteralPath $_ }
    $candidates = foreach ($root in $roots) {
        Get-ChildItem -LiteralPath $root -Directory -ErrorAction SilentlyContinue |
            Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName 'bin\java.exe') }
    }
    $found = $candidates | Sort-Object Name -Descending | Select-Object -First 1
    if ($found) { return $found.FullName }

    $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
    if ($winget) {
        Write-Step '安装 Microsoft OpenJDK 21'
        & $winget.Source install --id Microsoft.OpenJDK.21 --exact --silent `
            --accept-package-agreements --accept-source-agreements
        if ($LASTEXITCODE -ne 0) { Fail 'OpenJDK 21 安装失败。' }
    } else {
        Fail '未找到 Java 21，且 winget 不可用。Neo4j 5.26 需要 Java 21。'
    }

    $candidates = Get-ChildItem -LiteralPath (Join-Path $env:ProgramFiles 'Microsoft') -Directory |
        Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName 'bin\java.exe') }
    $found = $candidates | Sort-Object Name -Descending | Select-Object -First 1
    if (-not $found) { Fail 'Java 已安装，但无法自动定位 JAVA_HOME。' }
    return $found.FullName
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Ensure-Neo4j` 对应的单一 PowerShell 职责
# 输入：`JavaHome`（String）、`Password`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Join-Path`、`Where-Object`、`Select-Object`、`Test-Path`、`Write-Step`、`New-Item`、`Out-Null`、`Invoke-Download` 等；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、循环处理、异常捕获与回退、返回结果。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Ensure-Neo4j {
    param([string]$JavaHome, [string]$Password)

    $candidates = @($Neo4jHome, (Join-Path $ToolsRoot 'neo4j'), 'C:\neo4j') |
        Where-Object { $_ } | Select-Object -Unique
    $existing = $candidates | Where-Object {
        Test-Path -LiteralPath (Join-Path $_ 'bin\neo4j.bat')
    } | Select-Object -First 1

    if (-not $existing) {
        Write-Step '准备 Neo4j 5.26.34'
        $temp = Join-Path $env:TEMP ('neuro-neo4j-' + [guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $temp -Force | Out-Null
        try {
            $zip = if ($Neo4jZipPath) {
                [System.IO.Path]::GetFullPath($Neo4jZipPath)
            } else {
                $p = Join-Path $temp 'neo4j.zip'
                Invoke-Download 'https://neo4j.com/artifact.php?name=neo4j-community-5.26.34-windows.zip' $p
                $p
            }
            if (-not (Test-Path -LiteralPath $zip -PathType Leaf)) { Fail "Neo4j ZIP 不存在：$zip" }
            Expand-ZipToFolder $zip (Join-Path $temp 'expanded')
            $foundBat = Find-FirstFile (Join-Path $temp 'expanded') 'neo4j.bat'
            if (-not $foundBat) { Fail 'Neo4j ZIP 中未找到 bin\\neo4j.bat。' }
            $foundHome = Split-Path -Parent (Split-Path -Parent $foundBat)
            $dest = Join-Path $ToolsRoot 'neo4j'
            if (Test-Path -LiteralPath $dest) { Remove-Item -LiteralPath $dest -Recurse -Force }
            New-Item -ItemType Directory -Path $ToolsRoot -Force | Out-Null
            robocopy $foundHome $dest /E /NFL /NDL /NJH /NJS /NP | Out-Null
            if ($LASTEXITCODE -ge 8) { Fail "复制 Neo4j 失败（robocopy=$LASTEXITCODE）。" }
            $existing = $dest
        } finally {
            if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Recurse -Force -ErrorAction SilentlyContinue }
        }
    }

    $env:JAVA_HOME = $JavaHome
    $env:Path = (Join-Path $JavaHome 'bin') + ';' + $env:Path
    $conf = Join-Path $existing 'conf\neo4j.conf'
    if (Test-Path -LiteralPath $conf) {
        $text = Get-Content -LiteralPath $conf -Raw -Encoding UTF8
        $settings = [ordered]@{
            'server.default_listen_address' = '127.0.0.1'
            'server.bolt.listen_address' = '127.0.0.1:7687'
            'server.http.listen_address' = '127.0.0.1:7474'
            'server.https.listen_address' = '127.0.0.1:7473'
        }
        foreach ($key in $settings.Keys) {
            $pattern = '(?m)^\s*#?\s*' + [regex]::Escape($key) + '\s*=.*$'
            $replacement = "$key=$($settings[$key])"
            if ($text -match $pattern) {
                $text = [regex]::Replace($text, $pattern, $replacement)
            } else {
                $text += "`r`n$replacement"
            }
        }
        [System.IO.File]::WriteAllText($conf, $text, (New-Object System.Text.UTF8Encoding($false)))
    }

    $authFile = Join-Path $existing 'data\dbms\auth'
    if (-not (Test-Path -LiteralPath $authFile)) {
        Write-Info '初始化 Neo4j 本地随机密码'
        & (Join-Path $existing 'bin\neo4j-admin.bat') dbms set-initial-password $Password
        if ($LASTEXITCODE -ne 0) { Fail 'Neo4j 初始密码设置失败。' }
    }
    Write-Ok "Neo4j: $existing"
    return $existing
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Ensure-Qdrant` 对应的单一 PowerShell 职责
# 输入：无显式参数；可通过脚本变量或调用环境获得输入。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Join-Path`、`Where-Object`、`Select-Object`、`Test-Path`、`Write-Ok`、`Write-Step`、`New-Item`、`Out-Null` 等；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、异常捕获与回退、返回结果。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Ensure-Qdrant {
    $candidates = @($QdrantExe, 'C:\qdrant\qdrant.exe', (Join-Path $ToolsRoot 'qdrant\qdrant.exe')) |
        Where-Object { $_ } | Select-Object -Unique
    $existing = $candidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    if ($existing) {
        Write-Ok "Qdrant: $existing"
        return $existing
    }

    Write-Step '准备 Qdrant 1.20.2'
    $temp = Join-Path $env:TEMP ('neuro-qdrant-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $temp -Force | Out-Null
    try {
        $zip = if ($QdrantZipPath) {
            [System.IO.Path]::GetFullPath($QdrantZipPath)
        } else {
            $p = Join-Path $temp 'qdrant.zip'
            Invoke-Download 'https://github.com/qdrant/qdrant/releases/download/v1.20.2/qdrant-x86_64-pc-windows-msvc.zip' $p
            $p
        }
        $expected = '7A5290B9EF1B204B250A1626DDAFEC580647BA3CC62BA1630B3A8EFDC2718B32'
        $actual = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash
        if ($actual -ne $expected) {
            Fail "Qdrant ZIP SHA-256 不匹配。实际：$actual"
        }
        Expand-ZipToFolder $zip (Join-Path $temp 'expanded')
        $foundExe = Find-FirstFile (Join-Path $temp 'expanded') 'qdrant.exe'
        if (-not $foundExe) { Fail 'Qdrant ZIP 中未找到 qdrant.exe。' }
        $destDir = Join-Path $ToolsRoot 'qdrant'
        if (Test-Path -LiteralPath $destDir) { Remove-Item -LiteralPath $destDir -Recurse -Force }
        New-Item -ItemType Directory -Path $destDir -Force | Out-Null
        Copy-Item -LiteralPath $foundExe -Destination (Join-Path $destDir 'qdrant.exe')
        $existing = Join-Path $destDir 'qdrant.exe'
    } finally {
        if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Recurse -Force -ErrorAction SilentlyContinue }
    }
    Write-Ok "Qdrant: $existing"
    return $existing
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Copy-Package` 对应的单一 PowerShell 职责
# 输入：无显式参数；可通过脚本变量或调用环境获得输入。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Step`、`New-Item`、`Out-Null`、`Join-Path`、`robocopy`、`Fail`、`Test-Path`、`Copy-Item` 等；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、循环处理。
# 优势：把目标选择和副作用集中在一个函数中，便于校验参数、复用调用并统一错误处理；相比散落命令更容易审计影响范围。
function Copy-Package {
    Write-Step "安装或升级到 $InstallRoot"
    New-Item -ItemType Directory -Path $InstallRoot -Force | Out-Null
    $common = @('/E', '/NFL', '/NDL', '/NJH', '/NJS', '/NP')

    $appExcludes = @(
        (Join-Path $AppRoot 'data'),
        (Join-Path $AppRoot 'models'),
        (Join-Path $AppRoot 'logs'),
        (Join-Path $AppRoot 'obsidian-vault'),
        (Join-Path $AppRoot '.venv'),
        (Join-Path $AppRoot '.venvs')
    )
    robocopy (Join-Path $PackageRoot 'app') $AppRoot @common /XD $appExcludes | Out-Null
    if ($LASTEXITCODE -ge 8) { Fail "复制 app 失败（robocopy=$LASTEXITCODE）。" }

    $serviceExcludes = @(
        (Join-Path $ServiceRoot 'logs'),
        (Join-Path $ServiceRoot 'pids'),
        (Join-Path $ServiceRoot 'backups')
    )
    robocopy (Join-Path $PackageRoot 'service') $ServiceRoot @common /XD $serviceExcludes /XF config.ps1 | Out-Null
    if ($LASTEXITCODE -ge 8) { Fail "复制 service 失败（robocopy=$LASTEXITCODE）。" }

    foreach ($dir in @('docs','installer','scripts','snapshots','compat')) {
        $src = Join-Path $PackageRoot $dir
        if (Test-Path -LiteralPath $src) {
            robocopy $src (Join-Path $InstallRoot $dir) @common | Out-Null
            if ($LASTEXITCODE -ge 8) { Fail "复制 $dir 失败（robocopy=$LASTEXITCODE）。" }
        }
    }
    foreach ($file in @('README.md','VERSION','SECURITY.md','CHANGELOG.md')) {
        $src = Join-Path $PackageRoot $file
        if (Test-Path -LiteralPath $src) { Copy-Item -LiteralPath $src -Destination (Join-Path $InstallRoot $file) -Force }
    }
    Write-Ok '源码、服务脚本和文档已安装'
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Initialize-PythonEnvs` 对应的单一 PowerShell 职责
# 输入：`Python`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Step`、`Join-Path`、`Test-Path`、`Fail`、`Write-Ok`、`New-Object`、`Remove-Item`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、循环处理、异常捕获与回退。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Initialize-PythonEnvs([string]$Python) {
    Write-Step '创建隔离虚拟环境并安装锁定依赖'
    $map = [ordered]@{
        '.venv' = 'codex-bridge.requirements.txt'
        '.venvs\orchestrator' = 'orchestrator.requirements.txt'
        '.venvs\hindsight' = 'hindsight.requirements.txt'
        '.venvs\lore' = 'lore.requirements.txt'
        '.venvs\mos' = 'mos.requirements.txt'
    }
    foreach ($relative in $map.Keys) {
        $venvDir = Join-Path $AppRoot $relative
        $venvPython = Join-Path $venvDir 'Scripts\python.exe'
        if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
            & $Python -m venv $venvDir
            if ($LASTEXITCODE -ne 0) { Fail "创建 venv 失败：$relative" }
        }
        & $venvPython -m pip install --disable-pip-version-check --index-url $PipIndexUrl --upgrade pip setuptools wheel
        if ($LASTEXITCODE -ne 0) { Fail "升级 pip 失败：$relative" }
        $lock = Join-Path $PackageRoot ('locks\' + $map[$relative])
        & $venvPython -m pip install --disable-pip-version-check --index-url $PipIndexUrl -r $lock
        if ($LASTEXITCODE -ne 0) { Fail "安装锁定依赖失败：$relative" }
        Write-Ok $relative
    }

    $orchestratorPython = Join-Path $AppRoot '.venvs\orchestrator\Scripts\python.exe'
    & $orchestratorPython -m pip install --disable-pip-version-check --index-url $PipIndexUrl -e $AppRoot
    if ($LASTEXITCODE -ne 0) { Fail '安装 neuro-orchestrator editable 包失败。' }

    $mosPython = Join-Path $AppRoot '.venvs\mos\Scripts\python.exe'
    $patchFile = Join-Path $env:TEMP ('patch-mos-' + [guid]::NewGuid().ToString('N') + '.py')
    $patchCode = @'
import pathlib
import memos.api.config as c
p = pathlib.Path(c.__file__)
s = p.read_text(encoding="utf-8")
s2 = s.replace('"tokenizer_or_token_counter": "gpt2"', '"tokenizer_or_token_counter": "character"')
if s2 != s:
    p.write_text(s2, encoding="utf-8")
print("MOS_TOKENIZER_PATCHED" if s2 != s else "MOS_TOKENIZER_ALREADY_PATCHED")
'@
    [System.IO.File]::WriteAllText($patchFile, $patchCode, (New-Object System.Text.UTF8Encoding($false)))
    try {
        & $mosPython $patchFile
        if ($LASTEXITCODE -ne 0) { Fail 'MemOS 离线 tokenizer 补丁失败。' }
    } finally {
        Remove-Item -LiteralPath $patchFile -Force -ErrorAction SilentlyContinue
    }
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：安装或注册目标组件（函数 `Install-OfflineModel`）
# 输入：无显式参数；可通过脚本变量或调用环境获得输入。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Step`、`Join-Path`、`New-Item`、`Out-Null`、`New-Object`、`Fail`、`Remove-Item`、`Test-Path` 等；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、循环处理、异常捕获与回退。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Install-OfflineModel {
    Write-Step '下载离线 MiniLM ONNX 模型'
    $modelDir = Join-Path $AppRoot 'models\minilm-onnx'
    New-Item -ItemType Directory -Path $modelDir -Force | Out-Null
    $python = Join-Path $AppRoot '.venvs\hindsight\Scripts\python.exe'
    $script = Join-Path $env:TEMP ('download-model-' + [guid]::NewGuid().ToString('N') + '.py')
    $code = @'
import os
import sys
from huggingface_hub import hf_hub_download
dst = sys.argv[1]
files = [
    "onnx/model_quantized.onnx",
    "config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "vocab.txt",
]
missing = []
for name in files:
    try:
        hf_hub_download(
            repo_id="Xenova/all-MiniLM-L6-v2",
            filename=name,
            local_dir=dst,
        )
        print("OK", name)
    except Exception as exc:
        missing.append(name)
        print("FAILED", name, str(exc)[:160])
if missing:
    print("MISSING", ",".join(missing))
    sys.exit(1)
'@
    [System.IO.File]::WriteAllText($script, $code, (New-Object System.Text.UTF8Encoding($false)))
    $oldEndpoint = $env:HF_ENDPOINT
    $env:HF_ENDPOINT = 'https://hf-mirror.com'
    try {
        & $python $script $modelDir
        if ($LASTEXITCODE -ne 0) { Fail '离线模型下载不完整。可设置网络代理后重试。' }
    } finally {
        $env:HF_ENDPOINT = $oldEndpoint
        Remove-Item -LiteralPath $script -Force -ErrorAction SilentlyContinue
    }
    $onnx = Join-Path $modelDir 'onnx\model_quantized.onnx'
    if (-not (Test-Path -LiteralPath $onnx -PathType Leaf)) { Fail '量化 ONNX 文件缺失。' }
    Write-Ok $modelDir
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `ConvertTo-TomlLiteral` 对应的单一 PowerShell 职责
# 输入：`Value`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体未发现显式命令调用；副作用主要来自变量赋值或 PowerShell 表达式求值。
# 实现：依次包含返回结果。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function ConvertTo-TomlLiteral([string]$Value) {
    return "'" + $Value.Replace("'", "''") + "'"
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：生成并写回目标内容（函数 `Write-ServiceConfig`）
# 输入：`JavaHome`（String）、`Neo4jDir`（String）、`QdrantDir`（String）、`Neo4jPassword`（String）、`LoreApiKey`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Join-Path`、`New-Object`、`Write-Ok`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：把目标选择和副作用集中在一个函数中，便于校验参数、复用调用并统一错误处理；相比散落命令更容易审计影响范围。
function Write-ServiceConfig {
    param(
        [string]$JavaHome,
        [string]$Neo4jDir,
        [string]$QdrantDir,
        [string]$Neo4jPassword,
        [string]$LoreApiKey
    )
    $quote = {
        param($v)
        "'" + ([string]$v).Replace("'", "''") + "'"
    }
    $content = @"
# 由安装器生成的服务配置模板；该文件只写入安装目录，不进入发布仓库。
`$NB = @{
    ProjectRoot   = $(& $quote $AppRoot)
    ServiceRoot   = $(& $quote $ServiceRoot)
    JavaHome      = $(& $quote $JavaHome)
    Neo4jDir      = $(& $quote $Neo4jDir)
    QdrantDir     = $(& $quote $QdrantDir)
    TaskName      = 'NeuroBrainWatchdog'
    Neo4jPassword = $(& $quote $Neo4jPassword)
    LoreApiKey    = $(& $quote $LoreApiKey)
}
"@
    [System.IO.File]::WriteAllText(
        (Join-Path $ServiceRoot 'config.ps1'),
        $content,
        (New-Object System.Text.UTF8Encoding($true))
    )
    Write-Ok '生成 service\\config.ps1'
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Update-CodexConfig` 对应的单一 PowerShell 职责
# 输入：`LoreApiKey`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Join-Path`、`New-Item`、`Out-Null`、`Test-Path`、`Get-Content`、`ConvertTo-TomlLiteral`、`Copy-Item`、`Write-Info` 等；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Update-CodexConfig {
    param([string]$LoreApiKey)
    $configDir = Join-Path $env:USERPROFILE '.codex'
    $configPath = Join-Path $configDir 'config.toml'
    New-Item -ItemType Directory -Path $configDir -Force | Out-Null
    $existing = if (Test-Path -LiteralPath $configPath) {
        Get-Content -LiteralPath $configPath -Raw -Encoding UTF8
    } else {
        ''
    }

    $pythonPath = Join-Path $AppRoot '.venv\Scripts\python.exe'
    $bridgePath = Join-Path $ServiceRoot 'codex_bridge.py'
    $dbPath = Join-Path $AppRoot 'data\memory.db'
    $vaultPath = Join-Path $AppRoot 'obsidian-vault'
    $block = @"
# BEGIN NEURO_BRAIN_MANAGED
[mcp_servers.neuro-brain]
command = $(ConvertTo-TomlLiteral $pythonPath)
args = [$(ConvertTo-TomlLiteral $bridgePath)]
startup_timeout_sec = 180.0
tool_timeout_sec = 120.0

[mcp_servers.neuro-brain.env]
NEURO_PROJECT_ROOT = $(ConvertTo-TomlLiteral $AppRoot)
NEURO_PYTHON_EXE = $(ConvertTo-TomlLiteral $pythonPath)
PYTHONPATH = $(ConvertTo-TomlLiteral $AppRoot)
PYTHONUTF8 = '1'
NEURO_DB_PATH = $(ConvertTo-TomlLiteral $dbPath)
NEURO_VAULT_PATH = $(ConvertTo-TomlLiteral $vaultPath)
NEURO_ENABLE_HINDSIGHT = '1'
NEURO_ENABLE_LORE = '1'
NEURO_ENABLE_MOS = '1'
HINDSIGHT_URL = 'http://127.0.0.1:8888'
LORE_API_URL = 'http://127.0.0.1:8765'
LORE_API_KEY = $(ConvertTo-TomlLiteral $LoreApiKey)
MOS_API_URL = 'http://127.0.0.1:8001'
# END NEURO_BRAIN_MANAGED
"@

    if ($existing -match '(?ms)# BEGIN NEURO_BRAIN_MANAGED.*?# END NEURO_BRAIN_MANAGED\s*') {
        $updated = [regex]::Replace(
            $existing,
            '(?ms)# BEGIN NEURO_BRAIN_MANAGED.*?# END NEURO_BRAIN_MANAGED\s*',
            ($block.TrimEnd() + "`r`n")
        )
    } elseif ($existing -match '(?m)^\[mcp_servers\.neuro-brain\]\s*$') {
        throw "现有 $configPath 已包含未标记的 [mcp_servers.neuro-brain]。为避免破坏配置，安装器未自动覆盖；请先备份并移除该段后重试。"
    } else {
        $updated = $existing.TrimEnd()
        if ($updated) { $updated += "`r`n`r`n" }
        $updated += $block
    }

    if (Test-Path -LiteralPath $configPath) {
        $backup = "$configPath.bak-neuro-$([DateTime]::Now.ToString('yyyyMMdd-HHmmss'))"
        Copy-Item -LiteralPath $configPath -Destination $backup -Force
        Write-Info "Codex 配置备份：$backup"
    }
    [System.IO.File]::WriteAllText($configPath, $updated, (New-Object System.Text.UTF8Encoding($false)))
    Write-Ok "已合并 Codex MCP 配置：$configPath"
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：执行可复用的内部或外部流程（函数 `Invoke-WithNeuroEnv`）
# 输入：`Python`（String）、`Script`（String）、`Arguments`（String[]），默认 `@()`。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Join-Path`、`Fail`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Invoke-WithNeuroEnv {
    param([string]$Python, [string]$Script, [string[]]$Arguments = @())
    $env:NEURO_PROJECT_ROOT = $AppRoot
    $env:NEURO_PYTHON_EXE = Join-Path $AppRoot '.venv\Scripts\python.exe'
    $env:PYTHONPATH = $AppRoot
    $env:NEURO_DB_PATH = Join-Path $AppRoot 'data\memory.db'
    $env:NEURO_VAULT_PATH = Join-Path $AppRoot 'obsidian-vault'
    & $Python $Script @Arguments
    if ($LASTEXITCODE -ne 0) { Fail "命令失败：$Script $($Arguments -join ' ')" }
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Initialize-MemoryStore` 对应的单一 PowerShell 职责
# 输入：无显式参数；可通过脚本变量或调用环境获得输入。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Step`、`Join-Path`、`Fail`、`Invoke-WithNeuroEnv`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Initialize-MemoryStore {
    Write-Step '初始化主库、环境脑与本地投影'
    $rootPython = Join-Path $AppRoot '.venv\Scripts\python.exe'
    $initCode = 'from orchestrator.brain import NeuroBrain; b=NeuroBrain(); b.store.close(); print("MAIN_DB_READY")'
    $env:NEURO_PROJECT_ROOT = $AppRoot
    $env:PYTHONPATH = $AppRoot
    $env:NEURO_DB_PATH = Join-Path $AppRoot 'data\memory.db'
    $env:NEURO_VAULT_PATH = Join-Path $AppRoot 'obsidian-vault'
    & $rootPython -c $initCode
    if ($LASTEXITCODE -ne 0) { Fail '主库初始化失败。' }
    Invoke-WithNeuroEnv -Python $rootPython -Script (Join-Path $ServiceRoot 'bootstrap_landing.py') `
        -Arguments @('--only','envs,vault,lorekey,loremodel,outbox,verify')
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Wait-Ports` 对应的单一 PowerShell 职责
# 输入：`Ports`（Int32[]）、`TimeoutSeconds`（Int32），默认 `120`。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `New-Object`、`Start-Sleep`、`Fail`、`ForEach-Object`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、循环处理、异常捕获与回退、返回结果。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Wait-Ports {
    param([int[]]$Ports, [int]$TimeoutSeconds = 120)
    $deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
    while ([DateTime]::UtcNow -lt $deadline) {
        $missing = @()
        foreach ($port in $Ports) {
            $client = New-Object System.Net.Sockets.TcpClient
            try {
                $task = $client.ConnectAsync('127.0.0.1', $port)
                if (-not $task.Wait(400) -or -not $client.Connected) { $missing += $port }
            } catch {
                $missing += $port
            } finally {
                $client.Dispose()
            }
        }
        if ($missing.Count -eq 0) { return }
        Start-Sleep -Seconds 3
    }
    Fail ('服务端口未就绪：' + (($Ports | ForEach-Object { $_ }) -join ', '))
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Save-InstallState` 对应的单一 PowerShell 职责
# 输入：`Neo4jDir`（String）、`QdrantFile`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Join-Path`、`ConvertTo-Json`、`New-Object`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Save-InstallState {
    param([string]$Neo4jDir, [string]$QdrantFile)
    $state = [ordered]@{
        version = $Version
        installedAt = [DateTime]::UtcNow.ToString('o')
        installRoot = $InstallRoot
        appRoot = $AppRoot
        serviceRoot = $ServiceRoot
        neo4jHome = $Neo4jDir
        qdrantExe = $QdrantFile
        dataRoot = (Join-Path $AppRoot 'data')
        vaultRoot = (Join-Path $AppRoot 'obsidian-vault')
        listenerPolicy = 'loopback-only'
    }
    [System.IO.File]::WriteAllText(
        $StateFile,
        ($state | ConvertTo-Json -Depth 5),
        (New-Object System.Text.UTF8Encoding($false))
    )
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：检查条件并返回可通过性（函数 `Test-PackageLayout`）
# 输入：无显式参数；可通过脚本变量或调用环境获得输入。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Test-Path`、`Join-Path`、`Fail`、`Write-Ok`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、循环处理。
# 优势：把检查条件封装成可复用函数，失败边界清楚；相比把断言写进长脚本，便于单独执行和定位回归。
function Test-PackageLayout {
    $required = @(
        'VERSION',
        'app\pyproject.toml',
        'app\orchestrator\mcp_server_guardian.py',
        'service\codex_bridge.py',
        'service\session_supervisor.py',
        'service\start_session_supervisor_hidden.ps1',
        'service\watchdog.ps1',
        'service\start_watchdog_hidden.ps1',
        'service\install_service.ps1',
        'locks\hindsight.requirements.txt',
        'locks\lore.requirements.txt',
        'locks\mos.requirements.txt',
        'installer\scripts\Install-AntNest.ps1'
    )
    foreach ($relative in $required) {
        if (-not (Test-Path -LiteralPath (Join-Path $PackageRoot $relative))) {
            Fail "发布包缺少文件：$relative"
        }
    }
    foreach ($blocked in @('app\data','app\logs','app\.venv','app\.venvs','app\.memos')) {
        if (Test-Path -LiteralPath (Join-Path $PackageRoot $blocked)) {
            Fail "发布包包含不应上传的运行时目录：$blocked"
        }
    }
    Write-Ok "发布包结构完整，版本 $Version"
}

if ($ValidateOnly) {
    Write-Step '一键安装包只读校验'
    Test-PackageLayout
    $python = Resolve-Python311
    if ($python) {
        Write-Ok "Python 可用：$python"
    } else {
        Write-Info '当前机器未检测到 Python 3.11；正式安装时将尝试使用 winget 安装。'
    }
    $neo4j = @($Neo4jHome, 'C:\neo4j', (Join-Path $ToolsRoot 'neo4j')) |
        Where-Object { $_ -and (Test-Path -LiteralPath (Join-Path $_ 'bin\neo4j.bat')) } |
        Select-Object -First 1
    if ($neo4j) { Write-Ok "将复用 Neo4j：$neo4j" } else { Write-Info '正式安装时将下载 Neo4j 5.26.34。' }
    $qdrant = @($QdrantExe, 'C:\qdrant\qdrant.exe', (Join-Path $ToolsRoot 'qdrant\qdrant.exe')) |
        Where-Object { $_ -and (Test-Path -LiteralPath $_ -PathType Leaf) } |
        Select-Object -First 1
    if ($qdrant) { Write-Ok "将复用 Qdrant：$qdrant" } else { Write-Info '正式安装时将下载 Qdrant 1.20.2。' }
    Write-Host "`nVALIDATION_OK" -ForegroundColor Green
    exit 0
}

if (-not (Test-IsAdmin)) {
    Write-Host '需要管理员权限注册 Windows 计划任务，正在请求提升……'
    $arguments = @(
        '-NoProfile',
        '-ExecutionPolicy', 'Bypass',
        '-File', ('"' + $PSCommandPath + '"'),
        '-InstallRoot', ('"' + $InstallRoot + '"'),
        '-PipIndexUrl', ('"' + $PipIndexUrl + '"')
    )
    if ($Neo4jHome) { $arguments += @('-Neo4jHome', ('"' + $Neo4jHome + '"')) }
    if ($QdrantExe) { $arguments += @('-QdrantExe', ('"' + $QdrantExe + '"')) }
    if ($Neo4jZipPath) { $arguments += @('-Neo4jZipPath', ('"' + $Neo4jZipPath + '"')) }
    if ($QdrantZipPath) { $arguments += @('-QdrantZipPath', ('"' + $QdrantZipPath + '"')) }
    if ($SkipServiceRegistration) { $arguments += '-SkipServiceRegistration' }
    if ($SkipCodexConfig) { $arguments += '-SkipCodexConfig' }
    if ($Force) { $arguments += '-Force' }
    Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList ($arguments -join ' ')
    exit 0
}

New-Item -ItemType Directory -Path $LogRoot -Force | Out-Null
$logFile = Join-Path $LogRoot "install-$([DateTime]::Now.ToString('yyyyMMdd-HHmmss')).log"
Start-Transcript -Path $logFile -Append | Out-Null

try {
    Write-Host "蚁巢（AntNest Memory）$Version" -ForegroundColor Magenta
    Write-Host "安装目录：$InstallRoot"
    Write-Host "日志：$logFile"
    Test-PackageLayout

    $python = Ensure-Python311
    $javaHome = Resolve-JavaHome
    $neo4jPassword = New-RandomHex 16
    $loreApiKey = 'lore_sk_' + (New-RandomHex 24)
    $env:LORE_API_KEY = $loreApiKey
    $env:NEURO_LORE_API_KEY = $loreApiKey
    $env:NEURO_NEO4J_PASSWORD = $neo4jPassword
    $neo4j = Ensure-Neo4j -JavaHome $javaHome -Password $neo4jPassword
    $qdrant = Ensure-Qdrant

    Copy-Package
    Initialize-PythonEnvs -Python $python
    Install-OfflineModel
    Write-ServiceConfig -JavaHome $javaHome -Neo4jDir $neo4j `
        -QdrantDir (Split-Path -Parent $qdrant) `
        -Neo4jPassword $neo4jPassword -LoreApiKey $loreApiKey

    if (-not $SkipCodexConfig) {
        Update-CodexConfig -LoreApiKey $loreApiKey
    }

    if (-not $SkipServiceRegistration) {
        Write-Step '清理自动任务并启动安装期会话监督'
        & 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe' `
            -NoProfile -ExecutionPolicy Bypass -File (Join-Path $ServiceRoot 'install_service.ps1')
        if ($LASTEXITCODE -ne 0) { Fail '自动任务清理与恢复任务登记失败。' }
        $servicePython = Join-Path $AppRoot '.venv\Scripts\python.exe'
        & $servicePython (Join-Path $ServiceRoot 'session_supervisor.py') `
            --register-legacy --parent-pid $PID
        if ($LASTEXITCODE -ne 0) { Fail '安装期会话租约登记失败。' }
        & 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe' `
            -NoProfile -ExecutionPolicy Bypass -File (Join-Path $ServiceRoot 'start_session_supervisor_hidden.ps1')
        if ($LASTEXITCODE -ne 0) { Fail '蚁巢会话监督器启动失败。' }
        Wait-Ports -Ports @(7687,6333,8888,8765,8001) -TimeoutSeconds 180
        Initialize-MemoryStore
        Write-Info '安装器退出后，临时租约失效，监督器会关闭依赖；下次由 Codex 启动。'
    }

    Save-InstallState -Neo4jDir $neo4j -QdrantFile $qdrant
    Write-Step '安装完成'
    Write-Host "安装目录：$InstallRoot"
    Write-Host "Codex 配置：$env:USERPROFILE\.codex\config.toml"
    Write-Host "重启 Codex 后应看到 11 个 neuro_* 工具。"
    Write-Host "验证：$InstallRoot\app\.venv\Scripts\python.exe $InstallRoot\service\verify.py"
    Write-Host "卸载：$PackageRoot\Uninstall-AntNest.cmd -InstallRoot `"$InstallRoot`""
    exit 0
} catch {
    Write-Host "`n[失败] $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "日志：$logFile" -ForegroundColor Yellow
    exit 1
} finally {
    Stop-Transcript | Out-Null
}
