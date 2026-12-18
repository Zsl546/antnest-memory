"""审计第一方源码是否满足蚁巢中文注释规范。

语言与运行环境：
    Python 3.11；使用 `ast` 分析 Python，使用保守正则识别 PowerShell、Bash
    和 Windows Batch 的定义边界。

命名格式：
    工具名使用 `snake_case`；检查规则使用大写常量；报告中的源码路径保留原文。

文件目的：
    在 CI 和发布前阻止“代码已新增但注释没有同步”的情况，覆盖 Python、PowerShell、
    Bash、Batch、HTML、YAML、TOML 和 Dockerfile。

主要实现逻辑：
    先按扩展名选择检查规则，再验证文件头标记；Python 还会遍历所有类和函数，
    PowerShell/Bash 还会检查每个函数前是否有说明块；最后汇总缺口并返回退出码。

方案优势：
    把注释要求从口头约定变成可执行质量门；相比只检查几个关键词，本工具验证
    每个定义的实际位置和最近注释块，能防止只写文件头却没有函数级说明。

输入、输出与副作用：
    输入为仓库根目录；输出为缺失项与汇总；本脚本只读，不修改源码。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：审计第一方源码是否满足蚁巢中文注释规范。 语言与运行环境： Python 3.11；使用 `ast` 分析 Python，使用保守正则识别 PowerShell、Bash 和 Windows Batch 的定义边界。 命名格式： 工具名使用 `snake_case`；检查规则使用大写常量；报告中的源码路径保留原文。 文件目的： 在 CI 和发布前阻止“代码已新增但注释没有同步”的情况，覆盖 Python、PowerShell、 Bash、Batch、HTML、YAML、TOM
# 主要实现逻辑：先加载依赖与符号，定义 11 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------

from __future__ import annotations

import argparse
import ast
import re
from pathlib import Path


PY_HEADER = "# --- 蚁巢源码说明 ---"
PS_HEADER = "# --- 蚁巢 PowerShell 源码说明 ---"
PS_DEF = "# PowerShell 定义说明："
DECL_HEADER = "# --- 蚁巢声明式源码说明 ---"
PY_DEF = "# 定义说明："
SOURCE_VERSION = "2026-11-29-v2"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `read_text`。
# 目的：以 UTF-8（兼容 BOM）读取源码。 输入：`path` 为源码文件。 输出：解码后的文本。 副作用：只读文件。
# 输入：`path`（Path）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `path.read_text`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def read_text(path: Path) -> str:
    """以 UTF-8（兼容 BOM）读取源码。

    输入：`path` 为源码文件。
    输出：解码后的文本。
    副作用：只读文件。
    """
    return path.read_text(encoding="utf-8-sig")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `has_marker_near`。
# 目的：判断目标行上方是否出现指定注释标记。 输入：行列表、0 基目标行、标记文本和最大回溯距离。 输出：是否存在标记。 副作用：无。
# 输入：`lines`（list[str]）、`index`（int）、`marker`（str）、`distance`（int），默认 `16`。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `max`、`any`、`line.lstrip().startswith`、`line.lstrip`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def has_marker_near(lines: list[str], index: int, marker: str, distance: int = 16) -> bool:
    """判断目标行上方是否出现指定注释标记。

    输入：行列表、0 基目标行、标记文本和最大回溯距离。
    输出：是否存在标记。
    副作用：无。
    """
    start = max(0, index - distance)
    return any(line.lstrip().startswith(marker) for line in lines[start:index])


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check_python`。
# 目的：检查 Python 文件头和所有类/函数定义说明。 输入：Python 路径。 输出：缺口描述列表；空列表表示通过。 副作用：只读并解析源码。
# 输入：`path`（Path）。
# 输出：返回类型声明为 `list[str]`。
# 副作用：函数体直接调用 `read_text`、`text.splitlines`、`issues.append`、`ast.parse`、`str`、`ast.walk`、`isinstance`、`ast.get_docstring` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后异常处理或降级，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def check_python(path: Path) -> list[str]:
    """检查 Python 文件头和所有类/函数定义说明。

    输入：Python 路径。
    输出：缺口描述列表；空列表表示通过。
    副作用：只读并解析源码。
    """
    text = read_text(path)
    lines = text.splitlines()
    issues: list[str] = []
    if PY_HEADER not in text:
        issues.append("缺少 Python 文件头")
        return issues
    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError as exc:
        return [f"Python 解析失败：{exc}"]
    for node in ast.walk(tree):
        if not isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        index = (node.decorator_list[0].lineno if node.decorator_list else node.lineno) - 1
        doc = ast.get_docstring(node, clean=True) or ""
        detailed_doc = len(doc) >= 60 and ("输入" in doc or "Args" in doc) and (
            "输出" in doc or "返回" in doc or "Returns" in doc
        )
        if not detailed_doc and not has_marker_near(lines, index, PY_DEF):
            issues.append(f"{node.lineno}:{node.name} 缺少定义说明")
    return issues


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check_powershell`。
# 目的：检查 PowerShell 文件头和函数说明。 输入：`.ps1` 路径。 输出：缺口描述列表。 副作用：只读文本。
# 输入：`path`（Path）。
# 输出：返回类型声明为 `list[str]`。
# 副作用：函数体直接调用 `read_text`、`text.splitlines`、`issues.append`、`enumerate`、`re.match`、`has_marker_near`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def check_powershell(path: Path) -> list[str]:
    """检查 PowerShell 文件头和函数说明。

    输入：`.ps1` 路径。
    输出：缺口描述列表。
    副作用：只读文本。
    """
    text = read_text(path)
    lines = text.splitlines()
    issues: list[str] = []
    if PS_HEADER not in text:
        issues.append("缺少 PowerShell 文件头")
    for index, line in enumerate(lines):
        if re.match(r"^\s*function\s+[A-Za-z0-9_-]+", line):
            if not has_marker_near(lines, index, PS_DEF):
                issues.append(f"{index + 1}:PowerShell 函数缺少定义说明")
    return issues


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check_shell`。
# 目的：检查 Bash 文件头和函数说明。 输入：`.sh` 路径。 输出：缺口描述列表。 副作用：只读文本。
# 输入：`path`（Path）。
# 输出：返回类型声明为 `list[str]`。
# 副作用：函数体直接调用 `read_text`、`text.splitlines`、`'\n'.join`、`issues.append`、`enumerate`、`re.match`、`has_marker_near`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def check_shell(path: Path) -> list[str]:
    """检查 Bash 文件头和函数说明。

    输入：`.sh` 路径。
    输出：缺口描述列表。
    副作用：只读文本。
    """
    text = read_text(path)
    lines = text.splitlines()
    issues: list[str] = []
    if f"# 注释版本：{SOURCE_VERSION}" not in "\n".join(lines[:20]):
        issues.append("缺少 Bash 文件头")
    for index, line in enumerate(lines):
        if re.match(r"^\s*[A-Za-z_][A-Za-z0-9_]*\s*\(\)\s*\{", line):
            if not has_marker_near(lines, index, "# 函数说明："):
                issues.append(f"{index + 1}:Bash 函数缺少说明")
    return issues


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check_batch`。
# 目的：检查 Windows Batch 文件头。 输入：`.cmd` 路径。 输出：缺口描述列表。 副作用：只读文本。
# 输入：`path`（Path）。
# 输出：返回类型声明为 `list[str]`。
# 副作用：函数体直接调用 `read_text`、`'\n'.join`、`text.splitlines`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def check_batch(path: Path) -> list[str]:
    """检查 Windows Batch 文件头。

    输入：`.cmd` 路径。
    输出：缺口描述列表。
    副作用：只读文本。
    """
    text = read_text(path)
    if f"rem 注释版本：{SOURCE_VERSION}" not in "\n".join(text.splitlines()[:20]):
        return ["缺少 Batch 文件头"]
    return []


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check_html`。
# 目的：检查 HTML 文件头。 输入：`.html` 路径。 输出：缺口描述列表。 副作用：只读文本。
# 输入：`path`（Path）。
# 输出：返回类型声明为 `list[str]`。
# 副作用：函数体直接调用 `read_text`、`'\n'.join`、`text.splitlines`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def check_html(path: Path) -> list[str]:
    """检查 HTML 文件头。

    输入：`.html` 路径。
    输出：缺口描述列表。
    副作用：只读文本。
    """
    text = read_text(path)
    if f"注释版本：{SOURCE_VERSION}" not in "\n".join(text.splitlines()[:30]):
        return ["缺少 HTML 文件头"]
    return []


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check_declarative`。
# 目的：检查 YAML、TOML 和 Dockerfile 的统一声明式文件头。 输入：声明式源码路径。 输出：缺口描述列表。 副作用：只读文本。
# 输入：`path`（Path）。
# 输出：返回类型声明为 `list[str]`。
# 副作用：函数体直接调用 `read_text`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def check_declarative(path: Path) -> list[str]:
    """检查 YAML、TOML 和 Dockerfile 的统一声明式文件头。

    输入：声明式源码路径。
    输出：缺口描述列表。
    副作用：只读文本。
    """
    text = read_text(path)
    return [] if DECL_HEADER in text else ["缺少声明式源码文件头"]


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `iter_sources`。
# 目的：收集需要审计的第一方源码，排除运行时和版本快照。
# 输入：`root`（Path）。
# 输出：返回类型声明为 `list[Path]`。
# 副作用：函数体直接调用 `root.rglob`、`path.is_file`、`any`、`path.suffix.lower`、`targets.append`、`name.startswith`、`sorted`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def iter_sources(root: Path) -> list[Path]:
    """收集需要审计的第一方源码，排除运行时和版本快照。"""
    excluded = {
        ".git",
        ".runtime",
        "dist",
        "snapshots",
        ".venv",
        ".venvs",
        "__pycache__",
        "logs",
        ".backups",
        "backup",
        "backups",
        "vfy_shim_run",
        "node_modules",
    }
    targets: list[Path] = []
    for path in root.rglob("*"):
        if not path.is_file() or any(
            part in excluded or part.startswith("vfy-shim-") for part in path.parts
        ):
            continue
        name = path.name
        suffix = path.suffix.lower()
        if suffix in {".py", ".ps1", ".sh", ".cmd", ".html", ".yml", ".yaml", ".toml"}:
            targets.append(path)
        elif name == "Dockerfile" or name.startswith("Dockerfile."):
            targets.append(path)
    return sorted(targets)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check_file`。
# 目的：按文件类型分派到具体检查器。
# 输入：`path`（Path）。
# 输出：返回类型声明为 `list[str]`。
# 副作用：函数体直接调用 `path.suffix.lower`、`check_python`、`check_powershell`、`check_shell`、`check_batch`、`check_html`、`check_declarative`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def check_file(path: Path) -> list[str]:
    """按文件类型分派到具体检查器。"""
    suffix = path.suffix.lower()
    if suffix == ".py":
        return check_python(path)
    if suffix == ".ps1":
        return check_powershell(path)
    if suffix == ".sh":
        return check_shell(path)
    if suffix == ".cmd":
        return check_batch(path)
    if suffix == ".html":
        return check_html(path)
    return check_declarative(path)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：执行全仓源码注释审计。 输入：可选仓库根目录。 输出：缺口列表和汇总；存在缺口时返回 1。 副作用：只读文件。
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `argparse.ArgumentParser`、`parser.add_argument`、`parser.parse_args`、`Path(args.root).resolve`、`Path`、`iter_sources`、`check_file`、`path.relative_to(root).as_posix` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    """执行全仓源码注释审计。

    输入：可选仓库根目录。
    输出：缺口列表和汇总；存在缺口时返回 1。
    副作用：只读文件。
    """
    parser = argparse.ArgumentParser(description="审计第一方源码中文注释覆盖")
    parser.add_argument("root", nargs="?", default=".", help="仓库根目录")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    targets = iter_sources(root)
    issue_count = 0
    for path in targets:
        issues = check_file(path)
        if issues:
            relative = path.relative_to(root).as_posix()
            for issue in issues:
                print(f"FAIL {relative}: {issue}")
            issue_count += len(issues)
    print(
        f"SOURCE_COMMENT_AUDIT files={len(targets)} "
        f"issues={issue_count} status={'PASS' if issue_count == 0 else 'FAIL'}"
    )
    return 0 if issue_count == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
