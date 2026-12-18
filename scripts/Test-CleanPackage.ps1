# --- 蚁巢 PowerShell 源码说明 ---
# 注释版本：2026-12-13-v1
# 语言与运行环境：Windows PowerShell 5.1 / PowerShell 7。
# 命名格式：函数使用 Verb-Noun；参数和局部变量使用 PascalCase。
# 文件目的：在全新解压目录中验证真实发布 ZIP，而不是开发工作区。
# 主要实现逻辑：构建或读取 ZIP → 解压到临时目录 → 运行品牌、包结构、
#   安装器只读校验和核心 Python 回归 → 删除临时目录。
# 方案优势：能发现“源码能测但 ZIP 漏文件/混入运行时文件”的问题；相比直接
#   在仓库根运行 Test-Package，更接近用户下载 Release 后的真实体验。
# 输入：可选 -PackageZip 和 -PythonExe。
# 输出：逐阶段结果；失败返回非零退出码。
# 副作用：读 ZIP、创建并清理系统临时目录；不修改生产数据或 Codex 配置。
[CmdletBinding()]
param(
    [string]$PackageZip = '',
    [string]$PythonExe = ''
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PackageRoot = [System.IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
if (-not $PackageZip) {
    $buildOut = Join-Path $PackageRoot 'dist-ci'
    & (Join-Path $PSScriptRoot 'Build-Release.ps1') -OutputDirectory $buildOut
    if ($LASTEXITCODE -ne 0) { throw '干净包测试前构建失败。' }
    $PackageZip = (Get-ChildItem -LiteralPath $buildOut -Filter 'antnest-memory-v*.zip' |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
}
if (-not (Test-Path -LiteralPath $PackageZip -PathType Leaf)) {
    throw "发布 ZIP 不存在：$PackageZip"
}

$verifyRoot = Join-Path ([System.IO.Path]::GetTempPath()) (
    'antnest-clean-package-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $verifyRoot -Force | Out-Null
try {
    Expand-Archive -LiteralPath $PackageZip -DestinationPath $verifyRoot -Force
    $inner = @(Get-ChildItem -LiteralPath $verifyRoot -Directory)
    if ($inner.Count -ne 1) {
        throw "ZIP 顶层应只有一个包目录，实际为 $($inner.Count) 个。"
    }
    $cleanRoot = $inner[0].FullName
    # 发布包只应包含可审查源码与资产；缓存、测试运行产物、虚拟环境和
    # 生产数据目录都会让安装包不确定或泄露本机状态，因此必须在干净包层拦截。
    $forbidden = @(Get-ChildItem -LiteralPath $cleanRoot -Recurse -Force |
        Where-Object {
            $_.FullName -match '(\\|/)(__pycache__|\.runtime|dist|dist-[^\\/]*|[^\\/]+\.egg-info)(\\|$)' -or
            $_.Name -match '^\.verify_.+_results\.json$'
        })
    if ($forbidden.Count -gt 0) {
        throw "发布包混入构建或测试产物：$($forbidden[0].FullName)"
    }
    & (Join-Path $cleanRoot 'scripts\Test-Branding.ps1')
    & (Join-Path $cleanRoot 'scripts\Test-Package.ps1') -PackageRoot $cleanRoot
    & (Join-Path $cleanRoot 'installer\scripts\Install-AntNest.ps1') -ValidateOnly
    $coreArgs = @{}
    if ($PythonExe) { $coreArgs['PythonExe'] = $PythonExe }
    & (Join-Path $cleanRoot 'scripts\Test-CoreRegression.ps1') @coreArgs
    Write-Host 'CLEAN_PACKAGE_E2E_OK' -ForegroundColor Green
} finally {
    Remove-Item -LiteralPath $verifyRoot -Recurse -Force -ErrorAction SilentlyContinue
}
