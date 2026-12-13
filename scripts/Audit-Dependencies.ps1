# --- 蚁巢 PowerShell 源码说明 ---
# 注释版本：2026-12-13-v1
# 语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，调用 pip-audit。
# 命名格式：函数使用 Verb-Noun；参数和局部变量使用 PascalCase。
# 文件目的：审计所有隔离环境锁定文件，并只豁免经过记录的精确漏洞公告。
# 主要实现逻辑：逐个 lock 运行 pip-audit JSON → 读取 policy → 精确匹配
#   lockFile/package/version/advisoryId → 未匹配的漏洞立即失败。
# 方案优势：相比按包版本整体豁免，本脚本绑定到具体 PYSEC/GHSA 公告和缓解措施；
#   同一版本后来新增漏洞、升级版本或替换软件包都会重新阻断 CI。
# 输入：可选 -PythonExe 与 -PolicyPath。
# 输出：每个 lock 的漏洞/豁免统计；存在未豁免项时退出 1。
# 副作用：在系统临时目录生成审计报告并清理，不修改锁定文件。
[CmdletBinding()]
param(
    [string]$PythonExe = '',
    [string]$PolicyPath = ''
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PackageRoot = [System.IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
if (-not $PolicyPath) {
    $PolicyPath = Join-Path $PackageRoot 'security\dependency-audit-policy.json'
}
if (-not (Test-Path -LiteralPath $PolicyPath -PathType Leaf)) {
    throw "依赖审计策略不存在：$PolicyPath"
}
if (-not $PythonExe) {
    $PythonExe = (Get-Command python.exe -ErrorAction Stop).Source
}

$policy = Get-Content -LiteralPath $PolicyPath -Raw -Encoding UTF8 | ConvertFrom-Json
$allowed = @{}
foreach ($entry in $policy.allowedVulnerabilities) {
    foreach ($advisoryId in @($entry.advisoryIds)) {
        $key = ('{0}|{1}|{2}|{3}' -f $entry.lockFile, $entry.package,
            $entry.version, $advisoryId).ToLowerInvariant()
        $allowed[$key] = $entry
    }
}

$reportRoot = Join-Path ([System.IO.Path]::GetTempPath()) (
    'antnest-dep-audit-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $reportRoot -Force | Out-Null
$unapproved = 0
try {
    foreach ($lockFile in Get-ChildItem -LiteralPath (Join-Path $PackageRoot 'locks') `
            -Filter '*.requirements.txt' | Sort-Object Name) {
        $relative = 'locks/' + $lockFile.Name
        $report = Join-Path $reportRoot ($lockFile.BaseName + '.json')
        Write-Host "`n审计 $relative" -ForegroundColor Cyan
        & $PythonExe -m pip_audit --disable-pip --no-deps -r $lockFile.FullName `
            -f json -o $report
        $auditRc = $LASTEXITCODE
        if ($auditRc -eq 0) {
            Write-Host '  无已知漏洞'
            continue
        }
        if (-not (Test-Path -LiteralPath $report -PathType Leaf)) {
            throw "pip-audit 失败且未生成报告：$relative"
        }
        $data = Get-Content -LiteralPath $report -Raw -Encoding UTF8 | ConvertFrom-Json
        $seen = [System.Collections.Generic.HashSet[string]]::new()
        $allowedCount = 0
        foreach ($dependency in $data.dependencies) {
            foreach ($vuln in @($dependency.vulns)) {
                if ($null -eq $vuln) { continue }
                $identity = ('{0}|{1}|{2}' -f $dependency.name, $dependency.version,
                    $vuln.id).ToLowerInvariant()
                if (-not $seen.Add($identity)) { continue }
                $key = ('{0}|{1}|{2}|{3}' -f $relative, $dependency.name,
                    $dependency.version, $vuln.id).ToLowerInvariant()
                if ($allowed.ContainsKey($key)) {
                    $allowedCount++
                    continue
                }
                $unapproved++
                Write-Host ("  未豁免：{0} {1} {2}" -f $dependency.name,
                    $dependency.version, $vuln.id) -ForegroundColor Red
            }
        }
        Write-Host "  已按精确公告记录豁免：$allowedCount 项"
    }
} finally {
    Remove-Item -LiteralPath $reportRoot -Recurse -Force -ErrorAction SilentlyContinue
}

if ($unapproved -gt 0) {
    throw "依赖审计存在 $unapproved 项未豁免漏洞。"
}
Write-Host "`nDEPENDENCY_AUDIT_OK" -ForegroundColor Green
