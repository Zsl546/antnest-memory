[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# 从脚本位置推导仓库根目录，避免依赖调用者的当前工作目录。
$PackageRoot = [System.IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
$failures = [System.Collections.Generic.List[string]]::new()

# 记录一项品牌契约失败，但仍继续运行其余检查以一次列出全部问题。
function Add-Failure([string]$Message) {
    $failures.Add($Message)
    Write-Host "[失败] $Message" -ForegroundColor Red
}

# 记录一项通过的品牌契约，便于发布日志直接审计。
function Add-Pass([string]$Message) {
    Write-Host "[通过] $Message" -ForegroundColor Green
}

# 读取仓库内 UTF-8 文本；文件缺失时返回空字符串并记录失败。
function Read-RequiredText([string]$RelativePath) {
    $path = Join-Path $PackageRoot $RelativePath
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        Add-Failure "缺少文件：$RelativePath"
        return ''
    }
    return Get-Content -LiteralPath $path -Raw -Encoding UTF8
}

$version = (Read-RequiredText 'VERSION').Trim()
if ($version -eq '1.2.4') {
    Add-Pass '版本号已升级到 1.2.4'
} else {
    Add-Failure "版本号应为 1.2.4，实际为：$version"
}

$branding = Read-RequiredText 'docs\brand\GUIDELINES.md'
if ($branding -match '(?m)^- 中文正式名：\*\*年轮\*\*\s*$') {
    Add-Pass '中文正式名只使用“年轮”'
} else {
    Add-Failure '品牌规范未将中文正式名固定为“年轮”'
}
if ($branding -match '(?m)^- 英文正式名：`TreeRing Memory`\s*$') {
    Add-Pass '英文正式名为 TreeRing Memory'
} else {
    Add-Failure '品牌规范未将英文正式名固定为 TreeRing Memory'
}

$readme = Read-RequiredText 'README.md'
if ($readme -match '(?m)^# TreeRing Memory\s*$') {
    Add-Pass 'README 使用英文正式名'
} else {
    Add-Failure 'README 标题应为 TreeRing Memory'
}

$mark = Read-RequiredText 'docs\brand\treering-mark.svg'
$ringPathCount = ([regex]::Matches($mark, '<path ')).Count
if ($mark -match '年轮品牌标识' -and $ringPathCount -ge 7 -and $mark -notmatch '<text|<image') {
    Add-Pass '商标主体为无文字树木年轮线稿'
} else {
    Add-Failure '商标应为至少 7 层、无可见文字的树木年轮路径'
}
if ($mark -notmatch '黑白脑纹|线条大脑|大脑标识') {
    Add-Pass '商标说明已移除旧大脑图形'
} else {
    Add-Failure '商标资产仍保留旧大脑图形说明'
}

$preview = Read-RequiredText 'docs\brand\treering-github-social-preview.svg'
if ($preview -notmatch '<text') {
    Add-Pass 'GitHub 社交预览不含可见文字'
} else {
    Add-Failure 'GitHub 社交预览不应包含可见文字'
}

$currentFiles = @(
    'docs\brand\GUIDELINES.md',
    'README.md',
    'docs\architecture\overview.md',
    'docs\operations\INSTALL.md',
    'docs\releases\PACKAGING.md',
    'service\README.md',
    'app\AGENTS.md',
    'docs\reference\agent-policy.md',
    'installer\scripts\Install-NeuroBrain.ps1'
)
foreach ($relative in $currentFiles) {
    $text = Read-RequiredText $relative
    if ($text -match '知枢|ZhiShu|zhishu') {
        Add-Failure "当前入口仍含旧品牌：$relative"
    }
    if ($text -match '年轮记忆|年轮系统') {
        Add-Failure "当前入口仍在“年轮”后追加禁用后缀：$relative"
    }
}
if (-not ($failures | Where-Object {
    $_ -like '当前入口仍含旧品牌*' -or $_ -like '当前入口仍在“年轮”后追加禁用后缀*'
})) {
    Add-Pass '当前入口已移除旧品牌和禁用后缀'
}

$required = @(
    'Install-TreeRing.cmd',
    'Uninstall-TreeRing.cmd',
    'docs\releases\notes\v1.2.4.md',
    'docs\brand\treering-mark.svg',
    'docs\brand\treering-mark-1024.png',
    'docs\brand\treering-github-social-preview.svg',
    'docs\brand\treering-github-social-preview.png'
)
foreach ($relative in $required) {
    if (-not (Test-Path -LiteralPath (Join-Path $PackageRoot $relative))) {
        Add-Failure "缺少新品牌资产：$relative"
    }
}

$retiredRootLaunchers = @(
    'Install-NeuroBrain.cmd',
    'Uninstall-NeuroBrain.cmd',
    'Install-ZhiShu.cmd',
    'Uninstall-ZhiShu.cmd'
)
foreach ($relative in $retiredRootLaunchers) {
    if (Test-Path -LiteralPath (Join-Path $PackageRoot $relative)) {
        Add-Failure "旧启动器仍位于根目录：$relative"
    }
}
if (-not ($failures | Where-Object { $_ -like '旧启动器仍位于根目录*' })) {
    Add-Pass '根目录只保留当前正式启动器'
}

$build = Read-RequiredText 'scripts\Build-Release.ps1'
if ($build -match 'treering-memory-v') {
    Add-Pass '发布包使用 TreeRing Memory 英文名'
} else {
    Add-Failure '发布包尚未改用 treering-memory-v<version>'
}

# 技术标识是兼容契约，品牌改名不得破坏现有安装、数据库和 MCP 配置。
$technicalText = Read-RequiredText 'app\config\codex-config.generated.toml'
if ($technicalText -match '\[mcp_servers\.neuro-brain\]') {
    Add-Pass 'MCP 技术标识 neuro-brain 保持不变'
} else {
    Add-Failure 'MCP 技术标识 neuro-brain 被误改'
}

if ($failures.Count -gt 0) {
    Write-Host "`nBRANDING_TEST_FAILED：$($failures.Count) 项" -ForegroundColor Red
    exit 1
}

Write-Host "`nBRANDING_TEST_OK" -ForegroundColor Green
