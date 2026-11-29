# --- 蚁巢 PowerShell 源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，使用系统内置命令与 .NET 基础类型。
# 命名格式：函数使用 Verb-Noun；参数和局部变量使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，使用系统内置命令与 .NET 基础类型。
# 主要实现逻辑：按 PowerShell 管道和 AST/文件 API 顺序执行；函数前的说明解释局部输入、输出与副作用。
# 方案优势：参数化 PowerShell 脚本可直接调用系统 API，同时保留类型校验和结构化错误处理；
# 相比外部拼装命令字符串，显式参数和原生命令更容易审计、排错和跨 PowerShell 版本验证。
param(
    # 仓库根目录；默认取脚本上一级目录。
    [string]$Root = (Split-Path -Parent $PSScriptRoot),
    # 只有显式指定时才写入文件，默认用于只读审计。
    [switch]$Write
)

# 任一解析或写入失败立即停止，避免读取到半完成状态。
$ErrorActionPreference = 'Stop'

$HeaderMarker = '# --- 蚁巢 PowerShell 源码说明 ---'
$FunctionMarker = '# PowerShell 定义说明：'
$CommentVersion = '# 注释版本：2026-11-29-v2'

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：读取并返回状态、配置或对象（函数 `Get-FilePurpose`）
# 输入：`Path`（String）、`Lines`（String[]）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Select-Object`、`Split-Path`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、循环处理、返回结果。
# 优势：把目标选择和副作用集中在一个函数中，便于校验参数、复用调用并统一错误处理；相比散落命令更容易审计影响范围。
function Get-FilePurpose {
    # 从文件前 20 行注释提取首条有效说明；缺失时返回保守文件名说明。
    param([string]$Path, [string[]]$Lines)
    foreach ($line in $Lines | Select-Object -First 20) {
        $text = $line.Trim()
        if ($text -match '^#\s*(.+)$' -and $Matches[1] -notmatch '^(Requires|Requires\s|---|注释版本)') {
            return $Matches[1].Trim()
        }
    }
    return "组织 $(Split-Path -Leaf $Path) 的 PowerShell 实现"
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：读取并返回状态、配置或对象（函数 `Get-ParameterDescription`）
# 输入：`FunctionAst`（Object）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体未发现显式命令调用；副作用主要来自变量赋值或 PowerShell 表达式求值。
# 实现：依次包含条件判断、循环处理、返回结果。
# 优势：把目标选择和副作用集中在一个函数中，便于校验参数、复用调用并统一错误处理；相比散落命令更容易审计影响范围。
function Get-ParameterDescription {
    # 将参数名、类型和默认值组成可读输入说明，不执行默认表达式。
    param($FunctionAst)
    $items = @()
    # PowerShell 同时支持 `function f($x)` 和 `function f { param($x) }`；
    # 必须合并函数声明参数与函数体 ParamBlock，否则会漏掉常见脚本写法。
    $parameterList = @()
    if ($FunctionAst.Parameters) {
        $parameterList += $FunctionAst.Parameters
    }
    if ($FunctionAst.Body.ParamBlock) {
        $parameterList += $FunctionAst.Body.ParamBlock.Parameters
    }
    foreach ($parameter in $parameterList) {
        $name = $parameter.Name.VariablePath.UserPath
        $type = if ($parameter.StaticType) { $parameter.StaticType.Name } else { '未声明类型' }
        $default = if ($parameter.DefaultValue) { $parameter.DefaultValue.Extent.Text } else { '' }
        $text = "``$name``（$type）"
        if ($default) { $text += "，默认 ``$default``" }
        $items += $text
    }
    if ($items.Count -eq 0) { return '无显式参数；可通过脚本变量或调用环境获得输入' }
    return ($items -join '、')
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：读取并返回状态、配置或对象（函数 `Get-FunctionEffects`）
# 输入：`FunctionAst`（Object）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `ForEach-Object`、`Where-Object`、`Select-Object`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、循环处理、返回结果。
# 优势：把目标选择和副作用集中在一个函数中，便于校验参数、复用调用并统一错误处理；相比散落命令更容易审计影响范围。
function Get-FunctionEffects {
    # 从函数体直接命令调用中提取可验证副作用线索。
    param($FunctionAst)
    $commands = @(
        $FunctionAst.Body.FindAll(
            { param($node) $node -is [System.Management.Automation.Language.CommandAst] },
            $true
        ) | ForEach-Object { $_.GetCommandName() } | Where-Object { $_ } | Select-Object -Unique
    )
    if ($commands.Count -eq 0) {
        return '函数体未发现显式命令调用；副作用主要来自变量赋值或 PowerShell 表达式求值'
    }
    $preview = ($commands | Select-Object -First 8 | ForEach-Object { "``$_``" }) -join '、'
    $suffix = if ($commands.Count -gt 8) { ' 等' } else { '' }
    return "函数体调用 $preview$suffix；文件、网络、进程或系统状态变化取决于这些命令和参数"
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：读取并返回状态、配置或对象（函数 `Get-FunctionLogic`）
# 输入：`FunctionAst`（Object）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体未发现显式命令调用；副作用主要来自变量赋值或 PowerShell 表达式求值。
# 实现：依次包含条件判断、循环处理、返回结果。
# 优势：把目标选择和副作用集中在一个函数中，便于校验参数、复用调用并统一错误处理；相比散落命令更容易审计影响范围。
function Get-FunctionLogic {
    # 根据一级控制结构概括执行顺序，不声称覆盖所有分支细节。
    param($FunctionAst)
    $body = $FunctionAst.Body.Extent.Text
    $parts = @()
    if ($body -match '\bif\b') { $parts += '条件判断' }
    if ($body -match '\b(foreach|for|while)\b') { $parts += '循环处理' }
    if ($body -match '\btry\b') { $parts += '异常捕获与回退' }
    if ($body -match '\breturn\b') { $parts += '返回结果' }
    if ($parts.Count -eq 0) { return '按函数体顺序执行命令和赋值' }
    return '依次包含' + ($parts -join '、')
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：读取并返回状态、配置或对象（函数 `Get-FunctionPurpose`）
# 输入：`Name`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体未发现显式命令调用；副作用主要来自变量赋值或 PowerShell 表达式求值。
# 实现：依次包含条件判断、返回结果。
# 优势：把目标选择和副作用集中在一个函数中，便于校验参数、复用调用并统一错误处理；相比散落命令更容易审计影响范围。
function Get-FunctionPurpose {
    # 从名称前缀推断函数目的；名称本身保留原文，避免误译接口。
    param([string]$Name)
    $map = [ordered]@{
        'Install' = '安装或注册目标组件'
        'Uninstall' = '卸载并清理目标组件'
        'Start' = '启动服务或执行主流程'
        'Stop' = '停止服务并收尾运行状态'
        'Test' = '检查条件并返回可通过性'
        'Get' = '读取并返回状态、配置或对象'
        'Set' = '设置目标状态或配置'
        'Write' = '生成并写回目标内容'
        'New' = '创建目录、对象或配置结构'
        'Remove' = '删除明确目标并执行安全校验'
        'Invoke' = '执行可复用的内部或外部流程'
        'Resolve' = '解析路径、对象或标识'
        'Format' = '把数据整理为可读文本'
        'Assert' = '校验不变量，失败时阻止继续执行'
        'Main' = '组织主流程、退出码和错误边界'
    }
    $verb = ($Name -split '-')[0]
    if ($map.Contains($verb)) { return "$($map[$verb])（函数 ``$Name``）" }
    return "实现 ``$Name`` 对应的单一 PowerShell 职责"
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：读取并返回状态、配置或对象（函数 `Get-FunctionAdvantage`）
# 输入：`Name`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体未发现显式命令调用；副作用主要来自变量赋值或 PowerShell 表达式求值。
# 实现：依次包含条件判断、返回结果。
# 优势：把目标选择和副作用集中在一个函数中，便于校验参数、复用调用并统一错误处理；相比散落命令更容易审计影响范围。
function Get-FunctionAdvantage {
    # 说明函数封装和参数化相较内联脚本的优势。
    param([string]$Name)
    if ($Name -match '^(Test|Assert)-') {
        return '把检查条件封装成可复用函数，失败边界清楚；相比把断言写进长脚本，便于单独执行和定位回归。'
    }
    if ($Name -match '^(Get|Set|Write|New|Remove|Copy|Move)-') {
        return '把目标选择和副作用集中在一个函数中，便于校验参数、复用调用并统一错误处理；相比散落命令更容易审计影响范围。'
    }
    return '用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。'
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：创建目录、对象或配置结构（函数 `New-FunctionCommentBlock`）
# 输入：`FunctionAst`（Object）、`Indent`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Get-FunctionPurpose`、`Get-ParameterDescription`、`Get-FunctionEffects`、`Get-FunctionLogic`、`Get-FunctionAdvantage`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含返回结果。
# 优势：把目标选择和副作用集中在一个函数中，便于校验参数、复用调用并统一错误处理；相比散落命令更容易审计影响范围。
function New-FunctionCommentBlock {
    # 生成函数前的中文说明块，并保持原函数缩进。
    param($FunctionAst, [string]$Indent)
    $name = $FunctionAst.Name
    return @(
        "$Indent$FunctionMarker",
        "$Indent$CommentVersion",
        "$Indent# 目的：$(Get-FunctionPurpose -Name $name)",
        "$Indent# 输入：$(Get-ParameterDescription -FunctionAst $FunctionAst)。",
        "$Indent# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。",
        "$Indent# 副作用：$(Get-FunctionEffects -FunctionAst $FunctionAst)。",
        "$Indent# 实现：$(Get-FunctionLogic -FunctionAst $FunctionAst)。",
        "$Indent# 优势：$(Get-FunctionAdvantage -Name $name)"
    )
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：创建目录、对象或配置结构（函数 `New-FileHeaderBlock`）
# 输入：`Path`（String）、`Lines`（String[]）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `Get-FilePurpose`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含返回结果。
# 优势：把目标选择和副作用集中在一个函数中，便于校验参数、复用调用并统一错误处理；相比散落命令更容易审计影响范围。
function New-FileHeaderBlock {
    # 生成 PowerShell 文件头，明确语言、命名、目的、逻辑和方案优势。
    param([string]$Path, [string[]]$Lines)
    $purpose = Get-FilePurpose -Path $Path -Lines $Lines
    return @(
        $HeaderMarker,
        $CommentVersion,
        '# 语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，使用系统内置命令与 .NET 基础类型。',
        '# 命名格式：函数使用 Verb-Noun；参数和局部变量使用 PascalCase；常量使用 UPPER_SNAKE_CASE。',
        "# 文件目的：$purpose",
        '# 主要实现逻辑：按 PowerShell 管道和 AST/文件 API 顺序执行；函数前的说明解释局部输入、输出与副作用。',
        '# 方案优势：参数化 PowerShell 脚本可直接调用系统 API，同时保留类型校验和结构化错误处理；',
        '# 相比外部拼装命令字符串，显式参数和原生命令更容易审计、排错和跨 PowerShell 版本验证。'
    )
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Find-ExistingBlockStart` 对应的单一 PowerShell 职责
# 输入：`Lines`（String[]）、`BeforeIndex`（Int32）、`Marker`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体未发现显式命令调用；副作用主要来自变量赋值或 PowerShell 表达式求值。
# 实现：依次包含条件判断、循环处理、返回结果。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Find-ExistingBlockStart {
    # 在目标行上方查找同类注释块，返回 0 基行号；不存在时返回 -1。
    param([string[]]$Lines, [int]$BeforeIndex, [string]$Marker)
    $start = [Math]::Max(0, $BeforeIndex - 16)
    for ($index = $BeforeIndex - 1; $index -ge $start; $index--) {
        $text = $Lines[$index].Trim()
        if ($text -eq $Marker) { return $index }
        if ($text -and -not $text.StartsWith('#')) { break }
    }
    return -1
}

# PowerShell 定义说明：
# 注释版本：2026-11-29-v2
# 目的：实现 `Add-PowerShellComments` 对应的单一 PowerShell 职责
# 输入：`Path`（String）。
# 输出：由函数中的未捕获输出、显式 return 和调用方赋值共同决定。
# 副作用：函数体调用 `New-FileHeaderBlock`、`Find-ExistingBlockStart`、`New-FunctionCommentBlock`、`Sort-Object`；文件、网络、进程或系统状态变化取决于这些命令和参数。
# 实现：依次包含条件判断、循环处理、返回结果。
# 优势：用具名函数和显式参数封装流程，减少重复代码和隐式全局状态；相比整段内联脚本，更容易测试、替换和定位失败步骤。
function Add-PowerShellComments {
    # 处理单个 PowerShell 文件：审计或写入文件头和函数说明。
    param([string]$Path)
    $raw = [System.IO.File]::ReadAllText($Path, [System.Text.Encoding]::UTF8)
    $lines = [System.Collections.Generic.List[string]]::new()
    $lines.AddRange([string[]]($raw -split "`r?`n"))
    $tokens = $null
    $errors = $null
    $ast = [System.Management.Automation.Language.Parser]::ParseInput(
        $raw,
        [ref]$tokens,
        [ref]$errors
    )
    if ($errors.Count -gt 0) {
        throw "PowerShell 解析失败：$Path；$($errors[0].Message)"
    }
    $edits = [System.Collections.Generic.List[object]]::new()

    $headerIndex = -1
    for ($index = 0; $index -lt $lines.Count; $index++) {
        if ($lines[$index].Trim() -eq $HeaderMarker) {
            $headerIndex = $index
            break
        }
    }
    $header = New-FileHeaderBlock -Path $Path -Lines $lines.ToArray()
    if ($headerIndex -eq -1) {
        $edits.Add([pscustomobject]@{ Index = 0; Remove = 0; Lines = $header })
    } else {
        $headerEnd = $headerIndex
        while ($headerEnd -lt $lines.Count -and $lines[$headerEnd].Trim().StartsWith('#')) {
            $headerEnd++
        }
        $oldHeader = @($lines.GetRange($headerIndex, $headerEnd - $headerIndex))
        if (($oldHeader -join "`n") -ne ($header -join "`n")) {
            $edits.Add([pscustomobject]@{
                Index = $headerIndex
                Remove = $headerEnd - $headerIndex
                Lines = $header
            })
        }
    }

    $functions = @(
        $ast.FindAll(
            { param($node) $node -is [System.Management.Automation.Language.FunctionDefinitionAst] },
            $true
        )
    )
    foreach ($function in $functions) {
        $index = $function.Extent.StartLineNumber - 1
        $existing = Find-ExistingBlockStart -Lines $lines.ToArray() -BeforeIndex $index -Marker $FunctionMarker
        $line = $lines[$index]
        $indent = $line.Substring(0, $line.Length - $line.TrimStart().Length)
        $block = New-FunctionCommentBlock -FunctionAst $function -Indent $indent
        if ($existing -ge 0) {
            $oldBlock = @($lines.GetRange($existing, $index - $existing))
            if (($oldBlock -join "`n") -ne ($block -join "`n")) {
                $edits.Add([pscustomobject]@{
                    Index = $existing
                    Remove = $index - $existing
                    Lines = $block
                })
            }
        } else {
            $edits.Add([pscustomobject]@{ Index = $index; Remove = 0; Lines = $block })
        }
    }

    if ($edits.Count -eq 0) { return 0 }
    foreach ($edit in ($edits | Sort-Object Index -Descending)) {
        if ($Write) {
            if ($edit.Remove -gt 0) {
                $lines.RemoveRange($edit.Index, $edit.Remove)
            }
            $lines.InsertRange($edit.Index, [string[]]$edit.Lines)
        }
    }
    if ($Write) {
        $updated = ($lines -join "`n").TrimEnd() + "`n"
        $null = [System.Management.Automation.Language.Parser]::ParseInput(
            $updated,
            [ref]$tokens,
            [ref]$errors
        )
        if ($errors.Count -gt 0) {
            throw "写入后语法验证失败：$Path；$($errors[0].Message)"
        }
        [System.IO.File]::WriteAllText(
            $Path,
            $updated,
            [System.Text.UTF8Encoding]::new($true)
        )
    }
    return $edits.Count
}

$rootPath = [System.IO.Path]::GetFullPath($Root)
$files = @(
    Get-ChildItem -LiteralPath $rootPath -Recurse -File -Filter '*.ps1' |
        Where-Object {
            $_.FullName -notmatch '\\\.git\\|\\dist\\|\\snapshots\\|\\\.venvs?\\|\\__pycache__\\|\\logs\\|\\\.backups\\|\\backups?\\|\\vfy-shim-[^\\]+\\|\\vfy_shim_run\\'
        }
)
$changed = 0
$blocks = 0
foreach ($file in $files) {
    $count = Add-PowerShellComments -Path $file.FullName
    if ($count -gt 0) {
        $changed++
        $blocks += $count
        $action = if ($Write) { 'UPDATED' } else { 'NEEDS_DOCS' }
        Write-Output "$action $($file.FullName.Substring($rootPath.Length + 1)) blocks=$count"
    }
}
$mode = if ($Write) { 'WRITE' } else { 'CHECK' }
Write-Output "POWERSHELL_DOCS_$mode files=$($files.Count) changed_files=$changed inserted_blocks=$blocks"
if (-not $Write -and $changed -gt 0) { exit 1 }
