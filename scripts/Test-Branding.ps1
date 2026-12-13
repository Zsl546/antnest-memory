# --- 蚁巢 PowerShell 源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，使用系统内置命令与 .NET 基础类型。
# 命名格式：函数使用 Verb-Noun；参数和局部变量使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，使用系统内置命令与 .NET 基础类型。
# 主要实现逻辑：按 PowerShell 管道和 AST/文件 API 顺序执行；函数前的说明解释局部输入、输出与副作用。
# 方案优势：参数化 PowerShell 脚本可直接调用系统 API，同时保留类型校验和结构化错误处理；
# 相比外部拼装命令字符串，显式参数和原生命令更容易审计、排错和跨 PowerShell 版本验证。
[CmdletBinding()]
param()

# 本脚本验证“蚁巢”当前品牌、入口、图标和技术兼容边界。
# 输入：仓库根目录下受版本控制的品牌与发布文件。
# 输出：逐项通过或失败；任一失败时退出码为 1。
# 副作用：只读文件，不修改仓库、运行数据或 GitHub 配置。
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$PackageRoot = [System.IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
$failures = [System.Collections.Generic.List[string]]::new()

# 记录品牌契约失败，继续检查其余项目以便一次看到全部问题。
# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Add-Failure` 对应的单一 PowerShell 职责
# 输入：`Message`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Host`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Add-Failure([string]$Message) {
    $failures.Add($Message)
    Write-Host "[失败] $Message" -ForegroundColor Red
}

# 记录通过项，便于发布日志直接审计。
# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Add-Pass` 对应的单一 PowerShell 职责
# 输入：`Message`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Write-Host`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：按函数体顺序执行命令和赋值。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Add-Pass([string]$Message) {
    Write-Host "[通过] $Message" -ForegroundColor Green
}

# 读取 UTF-8 文本；缺失文件按失败处理并返回空字符串，保证后续检查可继续执行。
# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Read-RequiredText` 对应的单一 PowerShell 职责
# 输入：`RelativePath`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Join-Path`、`Test-Path`、`Add-Failure`、`Get-Content`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、返回结果。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Read-RequiredText([string]$RelativePath) {
    $path = Join-Path $PackageRoot $RelativePath
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        Add-Failure "缺少文件：$RelativePath"
        return ''
    }
    return Get-Content -LiteralPath $path -Raw -Encoding UTF8
}

$version = (Read-RequiredText 'VERSION').Trim()
if ($version -match '^\d+\.\d+\.\d+$') {
    Add-Pass "版本号格式正确：$version"
} else {
    Add-Failure "版本号不是三段式语义版本：$version"
}
$pyproject = Read-RequiredText 'app\pyproject.toml'
if ($pyproject -match "(?m)^version\s*=\s*`"$([regex]::Escape($version))`"\s*$") {
    Add-Pass 'app/pyproject.toml 版本与根 VERSION 同步'
} else {
    Add-Failure 'app/pyproject.toml 版本与根 VERSION 不一致'
}

$branding = Read-RequiredText 'docs\brand\GUIDELINES.md'
if ($branding -match '(?m)^- 中文正式名：\*\*蚁巢\*\*\s*$') {
    Add-Pass '中文正式名只使用“蚁巢”'
} else {
    Add-Failure '品牌规范未将中文正式名固定为“蚁巢”'
}
if ($branding -match '(?m)^- 英文正式名：`AntNest Memory`\s*$') {
    Add-Pass '英文正式名为 AntNest Memory'
} else {
    Add-Failure '品牌规范未将英文正式名固定为 AntNest Memory'
}
if ($branding -match '(?m)^- GitHub 仓库名：`antnest-memory`\s*$') {
    Add-Pass 'GitHub 仓库名为 antnest-memory'
} else {
    Add-Failure '品牌规范未将 GitHub 仓库名固定为 antnest-memory'
}

$readme = Read-RequiredText 'README.md'
if ($readme -match '(?m)^# AntNest Memory\s*$' -and
    $readme -match 'antnest-mark-1024\.png' -and
    $readme -match 'Install-AntNest\.cmd') {
    Add-Pass 'README 使用蚁巢英文名、PNG 主标和现行安装入口'
} else {
    Add-Failure 'README 未完整使用蚁巢品牌、PNG 主标或现行安装入口'
}

# 主标必须是用户确认的 1024×1024 原始图像，防止后续误换为近似图标。
$markPath = Join-Path $PackageRoot 'docs\brand\antnest-mark-1024.png'
if (Test-Path -LiteralPath $markPath -PathType Leaf) {
    $actualHash = (Get-FileHash -LiteralPath $markPath -Algorithm SHA256).Hash
    $expectedHash = 'BF9A86FB8264692169AE8CD41C388403C2BEA68DB1C5E68F0A93EB72DBF0EBFA'
    if ($actualHash -eq $expectedHash) {
        Add-Pass '蚁巢 1024×1024 主标 SHA-256 正确'
    } else {
        Add-Failure "蚁巢主标 SHA-256 不一致：$actualHash"
    }
} else {
    Add-Failure '缺少蚁巢 1024×1024 主标 PNG'
}

# 检查 PNG 尺寸和 SVG 无文字约束；图像尺寸是交付契约的一部分。
Add-Type -AssemblyName System.Drawing
$expectedImages = @(
    @('docs\brand\antnest-mark-1024.png', 1024, 1024),
    @('docs\brand\antnest-github-social-preview.png', 1280, 640)
)
foreach ($item in $expectedImages) {
    $relative = $item[0]
    $path = Join-Path $PackageRoot $relative
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        Add-Failure "缺少品牌图片：$relative"
        continue
    }
    $stream = [System.IO.File]::OpenRead($path)
    try {
        $image = [System.Drawing.Image]::FromStream($stream)
        if ($image.Width -eq $item[1] -and $image.Height -eq $item[2]) {
            Add-Pass "$relative 尺寸正确：$($item[1])×$($item[2])"
        } else {
            Add-Failure "$relative 尺寸错误：$($image.Width)×$($image.Height)"
        }
        $image.Dispose()
    } finally {
        $stream.Dispose()
    }
}

$markSvg = Read-RequiredText 'docs\brand\antnest-mark.svg'
if ($markSvg -match '蚁巢品牌标识' -and $markSvg -notmatch '<text') {
    Add-Pass '蚁巢 SVG 主标不含可见文字'
} else {
    Add-Failure '蚁巢 SVG 主标缺少正确说明或包含文字元素'
}

$previewSvg = Read-RequiredText 'docs\brand\antnest-github-social-preview.svg'
if ($previewSvg -match '蚁巢 GitHub 社交预览' -and $previewSvg -notmatch '<text') {
    Add-Pass 'GitHub 社交预览不含可见文字'
} else {
    Add-Failure 'GitHub 社交预览缺少正确说明或包含文字元素'
}

# 当前用户可见入口不得再出现旧品牌；历史目录和兼容别名由单独规则审计。
$currentFiles = @(
    'README.md',
    'docs\brand\GUIDELINES.md',
    'docs\brand\README.md',
    'docs\architecture\overview.md',
    'docs\operations\INSTALL.md',
    'docs\releases\PACKAGING.md',
    'service\README.md',
    'app\AGENTS.md',
    'docs\reference\agent-policy.md',
    'installer\scripts\Install-AntNest.ps1',
    'installer\scripts\Uninstall-AntNest.ps1',
    'Install-AntNest.cmd',
    'Uninstall-AntNest.cmd'
)
foreach ($relative in $currentFiles) {
    $text = Read-RequiredText $relative
    if ($text -match 'TreeRing|treering|年轮') {
        Add-Failure "当前入口仍含旧品牌：$relative"
    }
    foreach ($suffix in @('蚁巢记忆', '蚁巢系统', '蚁巢大脑')) {
        if ($text.Contains($suffix)) {
            Add-Failure "当前入口在正式名后追加禁用后缀：$relative（$suffix）"
        }
    }
}
if (-not ($failures | Where-Object { $_ -like '当前入口仍含旧品牌*' -or $_ -like '当前入口在正式名后追加禁用后缀*' })) {
    Add-Pass '当前入口无旧品牌和禁用后缀'
}

$required = @(
    'Install-AntNest.cmd',
    'Uninstall-AntNest.cmd',
    'installer\scripts\Install-AntNest.ps1',
    'installer\scripts\Uninstall-AntNest.ps1',
    ('docs\releases\notes\v{0}.md' -f $version),
    'docs\brand\antnest-mark.svg',
    'docs\brand\antnest-mark-1024.png',
    'docs\brand\antnest-github-social-preview.svg',
    'docs\brand\antnest-github-social-preview.png',
    'compat\legacy-launchers\Install-TreeRing.cmd',
    'compat\legacy-launchers\Uninstall-TreeRing.cmd'
)
foreach ($relative in $required) {
    if (-not (Test-Path -LiteralPath (Join-Path $PackageRoot $relative))) {
        Add-Failure "缺少蚁巢发布资产：$relative"
    }
}

$retiredRootLaunchers = @(
    'Install-NeuroBrain.cmd',
    'Uninstall-NeuroBrain.cmd',
    'Install-ZhiShu.cmd',
    'Uninstall-ZhiShu.cmd',
    'Install-TreeRing.cmd',
    'Uninstall-TreeRing.cmd'
)
foreach ($relative in $retiredRootLaunchers) {
    if (Test-Path -LiteralPath (Join-Path $PackageRoot $relative)) {
        Add-Failure "旧启动器仍位于根目录：$relative"
    }
}
if (-not ($failures | Where-Object { $_ -like '旧启动器仍位于根目录*' })) {
    Add-Pass '根目录只保留蚁巢正式启动器'
}

$build = Read-RequiredText 'scripts\Build-Release.ps1'
if ($build -match 'antnest-memory-v') {
    Add-Pass '发布包使用 AntNest Memory 英文名'
} else {
    Add-Failure '发布包尚未改用 antnest-memory-v<version>'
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
