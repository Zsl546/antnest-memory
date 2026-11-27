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
$generatedAtUtc = [DateTime]::UtcNow.ToString('o')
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
    if ($relative -match '(^|\\)(__pycache__|\.memos|pids|logs|backups)(\\|$)' -or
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

$entries = foreach ($file in ($files | Sort-Object FullName)) {
    $relative = $file.FullName.Substring($PackageRoot.Length + 1).Replace('\', '/')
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
        'models', 'secrets'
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
