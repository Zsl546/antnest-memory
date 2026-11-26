[CmdletBinding()]
param(
    [string]$PackageRoot = '',
    [string]$OutputDirectory = ''
)

# 构建年轮可复现发布包：刷新快照清单、执行发布校验、生成 ZIP 和 SHA-256。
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
$packageName = "treering-memory-v$version"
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
