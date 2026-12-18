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
    [string]$PackageRoot = '',
    [string]$OutputDirectory = ''
)

# 构建蚁巢可复现发布包：刷新快照清单、执行发布校验、生成 ZIP 和 SHA-256。
# 本脚本只写入 dist 目录，不修改生产数据或线上配置。
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (-not $PackageRoot) { $PackageRoot = Split-Path -Parent $PSScriptRoot }
$PackageRoot = [System.IO.Path]::GetFullPath($PackageRoot)
if (-not $OutputDirectory) { $OutputDirectory = Join-Path $PackageRoot 'dist' }
$OutputDirectory = [System.IO.Path]::GetFullPath($OutputDirectory)

# 可复现构建时间源：
# 1. 优先使用 SOURCE_DATE_EPOCH（构建系统可显式固定）；
# 2. 其次使用当前 Git 提交时间；同一提交重复构建得到同一时间；
# 3. 无 Git 时退到 ZIP 可表达的最早 1980-01-01，绝不使用“当前时间”。
$commitSha = if ($env:GITHUB_SHA) { $env:GITHUB_SHA }
             else { try { (git -C $PackageRoot rev-parse HEAD).Trim() } catch { '' } }
$sourceDateEpoch = if ($env:SOURCE_DATE_EPOCH) {
    [long]$env:SOURCE_DATE_EPOCH
} else {
    $gitEpoch = try { [long](git -C $PackageRoot show -s --format=%ct HEAD).Trim() } catch { 0 }
    if ($gitEpoch -gt 0) { $gitEpoch } else { 315532800 }
}
$env:SOURCE_DATE_EPOCH = [string]$sourceDateEpoch
$entryTimestamp = [System.DateTimeOffset]::FromUnixTimeSeconds($sourceDateEpoch)

$global:LASTEXITCODE = 0
& (Join-Path $PSScriptRoot 'Test-Branding.ps1')
if ($LASTEXITCODE -ne 0) { throw '品牌与目录契约检查失败。' }
& (Join-Path $PSScriptRoot 'New-SnapshotManifest.ps1') -PackageRoot $PackageRoot

$version = (Get-Content -LiteralPath (Join-Path $PackageRoot 'VERSION') -Raw -Encoding UTF8).Trim()
$packageName = "antnest-memory-v$version"
$zipPath = Join-Path $OutputDirectory ($packageName + '.zip')
New-Item -ItemType Directory -Path $OutputDirectory -Force | Out-Null
$outputRelative = ''
if ($OutputDirectory.StartsWith($PackageRoot + [IO.Path]::DirectorySeparatorChar,
        [StringComparison]::OrdinalIgnoreCase)) {
    $outputRelative = $OutputDirectory.Substring($PackageRoot.Length + 1).Replace('\', '/')
}
if (Test-Path -LiteralPath $zipPath) { Remove-Item -LiteralPath $zipPath -Force }

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [System.IO.Compression.ZipFile]::Open(
    $zipPath,
    [System.IO.Compression.ZipArchiveMode]::Create
)
try {
    $files = @(Get-ChildItem -LiteralPath $PackageRoot -Recurse -File | Where-Object {
        $candidateRelative = $_.FullName.Substring($PackageRoot.Length + 1)
        $candidateRelativeForPath = $candidateRelative.Replace('\', '/')
        $candidateRelative -notmatch '^(\.git|dist|dist-[^\\/]*)(\\|$)' -and
        $candidateRelative -notmatch '(^|\\)(__pycache__|\.memos|\.runtime|pids|logs|backups)(\\|$)' -and
        $candidateRelative -notmatch '(^|\\)[^\\/]+\.egg-info(\\|$)' -and
        $candidateRelative -notmatch '(^|\\)\.verify_[^\\/]+_results\.json$' -and
        (-not $outputRelative -or (
            $candidateRelativeForPath -ne $outputRelative -and
            -not $candidateRelativeForPath.StartsWith(
                $outputRelative + '/', [StringComparison]::OrdinalIgnoreCase))) -and
        $_.Extension -notin @('.pyc','.db','.db-wal','.db-shm','.log','.pid')
    })
    # 发布顺序必须使用文化无关的 Ordinal 比较。默认 Sort-Object 在中文系统与
    # 英文 Runner 上可能得到不同顺序，导致文件集合相同但 ZIP 字节不同。
    $fileMap = @{}
    foreach ($file in $files) {
        $relative = $file.FullName.Substring($PackageRoot.Length + 1).Replace('\', '/')
        if ($fileMap.ContainsKey($relative)) { throw "发布路径重复：$relative" }
        $fileMap[$relative] = $file
    }
    [string[]]$orderedPaths = @($fileMap.Keys)
    [Array]::Sort($orderedPaths, [StringComparer]::Ordinal)
    foreach ($relative in $orderedPaths) {
        $file = $fileMap[$relative]
        $entryName = "$packageName/$relative"
        # 先创建条目并固定时间，再写入字节；CreateEntryFromFile 会在写入流
        # 打开后禁止修改时间，因此这里使用显式流复制保持跨构建确定性。
        $entry = $archive.CreateEntry(
            $entryName,
            [System.IO.Compression.CompressionLevel]::NoCompression)
        $entry.LastWriteTime = $entryTimestamp
        $input = [System.IO.File]::OpenRead($file.FullName)
        $output = $entry.Open()
        try {
            $input.CopyTo($output, 81920)
        } finally {
            $output.Dispose()
            $input.Dispose()
        }
    }
} finally {
    $archive.Dispose()
}

# 发布校验针对“解压后的实际产物”，而不是仍可能残留 __pycache__ 或 app/data
# 的开发工作区。这样既能保证最终 ZIP 干净，又允许开发者在本机跑过测试后构建。
$verifyRoot = Join-Path ([System.IO.Path]::GetTempPath()) (
    'antnest-release-verify-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $verifyRoot -Force | Out-Null
try {
    [System.IO.Compression.ZipFile]::ExtractToDirectory($zipPath, $verifyRoot)
    $extractedRoot = Join-Path $verifyRoot $packageName
    & (Join-Path $PSScriptRoot 'Test-Package.ps1') -PackageRoot $extractedRoot
    if ($LASTEXITCODE -ne 0) { throw '解压后发布包验证失败。' }
} finally {
    Remove-Item -LiteralPath $verifyRoot -Recurse -Force -ErrorAction SilentlyContinue
}

$hash = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash
$sumFile = Join-Path $OutputDirectory 'SHA256SUMS.txt'
[System.IO.File]::WriteAllText(
    $sumFile,
    "$hash  $($packageName).zip`n",
    (New-Object System.Text.UTF8Encoding($false))
)

$snapshotId = (Get-Content -LiteralPath (Join-Path $PackageRoot 'SNAPSHOT_ID') `
    -Raw -Encoding UTF8).Trim()
$metadata = [ordered]@{
    formatVersion = 1
    product = 'AntNest Memory'
    version = $version
    snapshotId = $snapshotId
    commitSha = $commitSha
    sourceDateEpoch = $sourceDateEpoch
    sourceDateUtc = $entryTimestamp.UtcDateTime.ToString('o')
    buildCommand = 'pwsh -File ./scripts/Build-Release.ps1'
    archive = "$packageName.zip"
    sha256 = $hash
    compression = 'none'
    fileOrder = 'relative-path-ordinal-utf8'
}
$metadataPath = Join-Path $OutputDirectory 'BUILD-METADATA.json'
$metadataJson = ($metadata | ConvertTo-Json -Depth 4).Replace("`r`n", "`n")
[System.IO.File]::WriteAllText(
    $metadataPath,
    $metadataJson + "`n",
    (New-Object System.Text.UTF8Encoding($false))
)

Write-Host "RELEASE_OK"
Write-Host "package=$zipPath"
Write-Host "sha256=$hash"
Write-Host "checksums=$sumFile"
Write-Host "metadata=$metadataPath"
