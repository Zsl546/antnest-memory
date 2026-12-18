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
    [string]$SnapshotId = ''
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (-not $PackageRoot) { $PackageRoot = Split-Path -Parent $PSScriptRoot }
if (-not $SnapshotId) {
    $SnapshotId = (Get-Content -LiteralPath (Join-Path $PackageRoot 'SNAPSHOT_ID') -Raw -Encoding UTF8).Trim()
}
$PackageRoot = [System.IO.Path]::GetFullPath($PackageRoot)
$SnapshotDir = Join-Path $PackageRoot ('snapshots\' + $SnapshotId)
New-Item -ItemType Directory -Path $SnapshotDir -Force | Out-Null

$manifestPath = Join-Path $SnapshotDir 'manifest.sha256'
$statePath = Join-Path $SnapshotDir 'SNAPSHOT.json'
$readmePath = Join-Path $SnapshotDir 'README.md'
$version = (Get-Content -LiteralPath (Join-Path $PackageRoot 'VERSION') -Raw -Encoding UTF8).Trim()
$sourceDateEpoch = if ($env:SOURCE_DATE_EPOCH) {
    [long]$env:SOURCE_DATE_EPOCH
} else {
    $gitEpoch = try { [long](git -C $PackageRoot show -s --format=%ct HEAD).Trim() } catch { 0 }
    if ($gitEpoch -gt 0) { $gitEpoch } else { 315532800 }
}
$generatedAtUtc = [DateTimeOffset]::FromUnixTimeSeconds(
    $sourceDateEpoch).UtcDateTime.ToString('o')
$readmeText = @"
# 蚁巢快照 $SnapshotId

- 版本：``$version``
- 生成时间（UTC）：``$generatedAtUtc``
- 机器清单：``manifest.sha256``
- 状态数据：``SNAPSHOT.json``

本说明与同目录清单由 ``scripts/New-SnapshotManifest.ps1`` 生成，用于记录发布时的仓库完整性。
"@
[System.IO.File]::WriteAllText(
    $readmePath,
    $readmeText.Replace("`r`n", "`n") + "`n",
    (New-Object System.Text.UTF8Encoding($false))
)

$excludeRoots = @('.git', 'dist', 'app\data', 'app\logs', 'app\.venv', 'app\.venvs',
                  'app\.memos', 'app\obsidian-vault', 'service\logs', 'service\pids',
                  'service\backups')

$files = Get-ChildItem -LiteralPath $PackageRoot -Recurse -File | Where-Object {
    $relative = $_.FullName.Substring($PackageRoot.Length + 1)
        if ($relative -match '^(\.git|dist|dist-[^\\/]*)(\\|$)' -or
            $relative -match '(^|\\)(__pycache__|\.memos|\.runtime|pids|logs|backups)(\\|$)' -or
            $relative -match '(^|\\)[^\\/]+\.egg-info(\\|$)' -or
            $relative -match '(^|\\)\.verify_[^\\/]+_results\.json$' -or
        $_.Extension -in @('.pyc','.db','.db-wal','.db-shm','.log','.pid')) {
        return $false
    }
    $excluded = $false
    foreach ($root in $excludeRoots) {
        if ($relative -eq $root -or $relative.StartsWith($root + '\')) {
            $excluded = $true
            break
        }
    }
    if ($relative -in @(
        "snapshots\$SnapshotId\manifest.sha256",
        "snapshots\$SnapshotId\SNAPSHOT.json"
    )) {
        $excluded = $true
    }
    -not $excluded
}

# 快照清单必须与发布 ZIP 使用同一套文化无关路径顺序；否则文件内容相同，
# 也可能因中文系统与英文 Runner 的排序差异生成不同清单字节。
$fileMap = @{}
foreach ($file in $files) {
    $relative = $file.FullName.Substring($PackageRoot.Length + 1).Replace('\', '/')
    if ($fileMap.ContainsKey($relative)) { throw "快照路径重复：$relative" }
    $fileMap[$relative] = $file
}
[string[]]$orderedPaths = @($fileMap.Keys)
[Array]::Sort($orderedPaths, [StringComparer]::Ordinal)

$entries = foreach ($relative in $orderedPaths) {
    $file = $fileMap[$relative]
    $hash = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash
    [pscustomobject]@{
        Path = $relative
        SHA256 = $hash
        Bytes = $file.Length
    }
}

$lines = @(foreach ($entry in $entries) {
    "$($entry.SHA256)  $($entry.Path)"
})
$manifestText = [string]::Join("`n", [string[]]$lines) + "`n"
[System.IO.File]::WriteAllText(
    $manifestPath,
    $manifestText,
    (New-Object System.Text.UTF8Encoding($false))
)

$state = [ordered]@{
    snapshotId = $SnapshotId
    version = $version
    generatedAtUtc = $generatedAtUtc
    fileCount = @($entries).Count
    totalBytes = [long](($entries | Measure-Object Bytes -Sum).Sum)
    excludedRuntimeData = @(
        'app/data', 'app/obsidian-vault', 'app/.venv', 'app/.venvs',
        'app/.memos', 'service/logs', 'service/pids', 'service/backups',
        'visualizer/.runtime', 'models', 'secrets'
    )
}
$stateJson = ($state | ConvertTo-Json -Depth 5).Replace("`r`n", "`n")
[System.IO.File]::WriteAllText(
    $statePath,
    $stateJson,
    (New-Object System.Text.UTF8Encoding($false))
)

Write-Host "SNAPSHOT_OK files=$($state.fileCount) bytes=$($state.totalBytes)"
Write-Host "manifest=$manifestPath"
