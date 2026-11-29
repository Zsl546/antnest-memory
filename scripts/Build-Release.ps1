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

$global:LASTEXITCODE = 0
& (Join-Path $PSScriptRoot 'Test-Branding.ps1')
if ($LASTEXITCODE -ne 0) { throw '品牌与目录契约检查失败。' }
& (Join-Path $PSScriptRoot 'New-SnapshotManifest.ps1') -PackageRoot $PackageRoot
& (Join-Path $PSScriptRoot 'Test-Package.ps1') -PackageRoot $PackageRoot
if ($LASTEXITCODE -ne 0) { throw '发布前验证失败。' }

$version = (Get-Content -LiteralPath (Join-Path $PackageRoot 'VERSION') -Raw -Encoding UTF8).Trim()
$packageName = "antnest-memory-v$version"
$zipPath = Join-Path $OutputDirectory ($packageName + '.zip')
New-Item -ItemType Directory -Path $OutputDirectory -Force | Out-Null
if (Test-Path -LiteralPath $zipPath) { Remove-Item -LiteralPath $zipPath -Force }

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [System.IO.Compression.ZipFile]::Open(
    $zipPath,
    [System.IO.Compression.ZipArchiveMode]::Create
)
try {
    $files = Get-ChildItem -LiteralPath $PackageRoot -Recurse -File | Where-Object {
        $relative = $_.FullName.Substring($PackageRoot.Length + 1)
        $relative -notmatch '^(\.git|dist)(\\|$)' -and
        $relative -notmatch '(^|\\)(__pycache__|\.memos|pids|logs|backups)(\\|$)' -and
        $_.Extension -notin @('.pyc','.db','.db-wal','.db-shm','.log','.pid')
    }
    foreach ($file in $files) {
        $relative = $file.FullName.Substring($PackageRoot.Length + 1).Replace('\', '/')
        $entryName = "$packageName/$relative"
        [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
            $archive,
            $file.FullName,
            $entryName,
            [System.IO.Compression.CompressionLevel]::Optimal
        ) | Out-Null
    }
} finally {
    $archive.Dispose()
}

$hash = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash
$sumFile = Join-Path $OutputDirectory 'SHA256SUMS.txt'
[System.IO.File]::WriteAllText(
    $sumFile,
    "$hash  $($packageName).zip`n",
    (New-Object System.Text.UTF8Encoding($false))
)

Write-Host "RELEASE_OK"
Write-Host "package=$zipPath"
Write-Host "sha256=$hash"
Write-Host "checksums=$sumFile"
