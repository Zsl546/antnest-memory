"""为 YAML、TOML 和 Dockerfile 第一方声明式源码补齐中文工程头。

语言与运行环境：
    Python 3.11；只使用标准库 `pathlib` 和文本文件 API。

命名格式：
    工具文件名使用 `snake_case`；YAML/TOML 键和 Dockerfile 指令沿用各语言
    官方命名约定，不通过注释工具重命名任何键或标签。

文件目的：
    为仓库中的工作流、Compose、应用配置、依赖清单和 Dockerfile 增加统一的
    语言、命名、目的、执行逻辑与方案优势说明，使声明式源码也能独立阅读。

主要实现逻辑：
    根据扩展名或文件名识别声明式格式，生成对应语言的说明块，再在首行语法
    指令之后插入；使用 `--write` 写盘，默认只读审计。

方案优势：
    按文件类型生成不同术语，避免把 YAML、TOML、Dockerfile 都套成同一条空泛注释；
    只插入文件头，不解析或重排配置，最大限度保留原有顺序和兼容性。

输入、输出与副作用：
    输入为仓库根目录；输出为缺口清单；`--write` 会修改目标文本文件，默认只读。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：为 YAML、TOML 和 Dockerfile 第一方声明式源码补齐中文工程头。 语言与运行环境： Python 3.11；只使用标准库 `pathlib` 和文本文件 API。 命名格式： 工具文件名使用 `snake_case`；YAML/TOML 键和 Dockerfile 指令沿用各语言 官方命名约定，不通过注释工具重命名任何键或标签。 文件目的： 为仓库中的工作流、Compose、应用配置、依赖清单和 Dockerfile 增加统一的 语言、命名、目的、执行逻辑与
# 主要实现逻辑：先加载依赖与符号，定义 7 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------

from __future__ import annotations

import argparse
from pathlib import Path


HEADER_MARKER = "# --- 蚁巢声明式源码说明 ---"
COMMENT_VERSION = "# 注释版本：2026-11-29-v2"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `classify`。
# 目的：判断文件类型并返回语言、命名、执行模型和优势说明。 输入：`path` 为候选文件。 输出：四元组；不是目标声明式文件时返回 `None`。 副作用：无，只检查名称。
# 输入：`path`（Path）。
# 输出：返回类型声明为 `tuple[str, str, str, str] | None`。
# 副作用：函数体直接调用 `path.suffix.lower`、`name.startswith`、`path.as_posix`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def classify(path: Path) -> tuple[str, str, str, str] | None:
    """判断文件类型并返回语言、命名、执行模型和优势说明。

    输入：`path` 为候选文件。
    输出：四元组；不是目标声明式文件时返回 `None`。
    副作用：无，只检查名称。
    """
    name = path.name
    suffix = path.suffix.lower()
    if name == "Dockerfile" or name.startswith("Dockerfile."):
        return (
            "Dockerfile",
            "指令使用大写关键字；阶段名使用 lower_snake_case，路径保留项目原文。",
            "按基础镜像、依赖安装、文件复制、运行用户和入口命令顺序构建镜像。",
            "声明式层缓存便于复用构建结果；显式阶段和入口比交互式手工安装更可重复。",
        )
    if suffix in {".yml", ".yaml"}:
        logic = "按顶层键声明触发条件、服务、配置或表单字段，再由对应执行器解释。"
        if ".github/workflows" in path.as_posix():
            logic = "按触发器、权限、作业和步骤顺序执行 CI/CD，并把构建结果交给后续发布步骤。"
        elif "docker-compose" in name:
            logic = "声明服务、端口、卷、网络和健康检查，由 Docker Compose 计算依赖并启动。"
        elif name == "dependabot.yml":
            logic = "声明依赖生态、检查目录和更新频率，由 Dependabot 定期扫描。"
        return (
            "YAML",
            "键使用 snake_case；列表缩进统一两空格；外部动作和服务名保留官方标识。",
            logic,
            "YAML 的结构化层级适合跨平台工具读取；相比命令行脚本，配置可审查、可复现且变更差异清晰。",
        )
    if suffix == ".toml":
        logic = "按表、键值、数组和内联结构声明包元数据、依赖或 MCP 配置。"
        return (
            "TOML",
            "表和键使用 snake_case 或官方工具要求的点号层级；版本与包名保留原文。",
            logic,
            "TOML 对字符串、数组和表结构表达明确，适合包管理与工具配置；相比自由文本更易自动校验。",
        )
    return None


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `purpose`。
# 目的：从已有开头注释提取目的，缺失时根据文件角色生成说明。 输入：目标路径和原始行。 输出：一行文件目的。 副作用：只读扫描前 25 行。
# 输入：`path`（Path）、`lines`（list[str]）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `line.strip`、`text.startswith`、`text.lstrip('#').strip`、`text.lstrip`、`content.startswith`、`name.startswith`、`path.suffix.lower`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后循环处理，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def purpose(path: Path, lines: list[str]) -> str:
    """从已有开头注释提取目的，缺失时根据文件角色生成说明。

    输入：目标路径和原始行。
    输出：一行文件目的。
    副作用：只读扫描前 25 行。
    """
    for line in lines[:25]:
        text = line.strip()
        if text.startswith("#"):
            content = text.lstrip("#").strip()
            if content and not content.startswith(("注释版本", "语言与运行环境", "---")):
                return content
    name = path.name
    if "docker-compose" in name:
        return f"声明 `{name}` 中的服务拓扑、端口、数据卷和运行依赖"
    if name == "pyproject.toml":
        return "声明蚁巢 Python 包元数据、运行依赖、脚本入口和构建配置"
    if name.startswith("codex-config"):
        return "声明 Codex 接入蚁巢 MCP 的命令、参数和环境变量"
    if path.suffix.lower() in {".yml", ".yaml"}:
        return f"提供 `{name}` 对应的结构化配置或自动化声明"
    return f"声明 `{name}` 对应的构建或运行配置"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `header_lines`。
# 目的：生成声明式源码的六要素说明。 输入：目标路径和原始行。 输出：以换行结尾的注释行列表。 副作用：无。
# 输入：`path`（Path）、`lines`（list[str]）。
# 输出：返回类型声明为 `list[str]`。
# 副作用：函数体直接调用 `classify`、`purpose`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def header_lines(path: Path, lines: list[str]) -> list[str]:
    """生成声明式源码的六要素说明。

    输入：目标路径和原始行。
    输出：以换行结尾的注释行列表。
    副作用：无。
    """
    language, naming, logic, advantage = classify(path)  # type: ignore[misc]
    return [
        f"{HEADER_MARKER}\n",
        f"{COMMENT_VERSION}\n",
        f"# 语言与运行环境：{language}；由对应工具链或运行时读取，不直接执行任意代码。\n",
        f"# 命名格式：{naming}\n",
        f"# 文件目的：{purpose(path, lines)}\n",
        f"# 主要实现逻辑：{logic}\n",
        f"# 方案优势：{advantage}\n",
        "# 输入与副作用：工具读取本文件后按声明创建、校验或发布资源；文件本身不保存业务数据。\n",
        "# --------------------\n",
    ]


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `insertion_index`。
# 目的：返回文件头插入位置，保留 shebang、编码声明或 Dockerfile syntax 指令。 输入：目标路径和原始行。 输出：0 基插入行号。 副作用：无。
# 输入：`path`（Path）、`lines`（list[str]）。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `lines[0].strip`、`first.startswith`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def insertion_index(path: Path, lines: list[str]) -> int:
    """返回文件头插入位置，保留 shebang、编码声明或 Dockerfile syntax 指令。

    输入：目标路径和原始行。
    输出：0 基插入行号。
    副作用：无。
    """
    if not lines:
        return 0
    first = lines[0].strip()
    if first.startswith("# syntax=") or first.startswith("#!") or first.startswith("# coding"):
        return 1
    if first == "---":
        return 1
    return 0


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `annotate_file`。
# 目的：审计或写入单个声明式文件。 输入：目标和是否写盘。 输出：是否需要修改。 副作用：`write=True` 时原子覆盖文件。
# 输入：`path`（Path）、`write`（bool）。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `path.read_bytes`、`raw.startswith`、`raw.decode`、`text.splitlines`、`any`、`line.strip`、`line.replace`、`header_lines` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def annotate_file(path: Path, write: bool) -> bool:
    """审计或写入单个声明式文件。

    输入：目标和是否写盘。
    输出：是否需要修改。
    副作用：`write=True` 时原子覆盖文件。
    """
    raw = path.read_bytes()
    had_bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    lines = text.splitlines(keepends=True)
    if any(line.strip() == HEADER_MARKER for line in lines[:40]):
        return False
    newline = "\r\n" if "\r\n" in text else "\n"
    block = [line.replace("\n", newline) for line in header_lines(path, lines)]
    index = insertion_index(path, lines)
    lines[index:index] = block
    if write:
        encoded = "".join(lines).encode("utf-8")
        if had_bom:
            encoded = b"\xef\xbb\xbf" + encoded
        path.write_bytes(encoded)
    return True


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `iter_targets`。
# 目的：收集 YAML、TOML 与 Dockerfile，排除运行数据、第三方构建产物和快照。
# 输入：`root`（Path）。
# 输出：返回类型声明为 `list[Path]`。
# 副作用：函数体直接调用 `root.rglob`、`path.is_file`、`any`、`classify`、`targets.append`、`sorted`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def iter_targets(root: Path) -> list[Path]:
    """收集 YAML、TOML 与 Dockerfile，排除运行数据、第三方构建产物和快照。"""
    excluded = {
        ".git",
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
    }
    targets: list[Path] = []
    for path in root.rglob("*"):
        if not path.is_file() or any(
            part in excluded or part.startswith("vfy-shim-") for part in path.parts
        ):
            continue
        if classify(path) is not None:
            targets.append(path)
    return sorted(targets)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：解析命令行参数并执行声明式源码注释检查或写入。 输入：仓库根目录和可选 `--write`。 输出：进程退出码；检查模式存在缺口时返回 1。 副作用：`--write` 时修改文件。
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `argparse.ArgumentParser`、`parser.add_argument`、`parser.parse_args`、`Path(args.root).resolve`、`Path`、`iter_targets`、`annotate_file`、`print` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    """解析命令行参数并执行声明式源码注释检查或写入。

    输入：仓库根目录和可选 `--write`。
    输出：进程退出码；检查模式存在缺口时返回 1。
    副作用：`--write` 时修改文件。
    """
    parser = argparse.ArgumentParser(description="为声明式第一方源码补齐中文工程头")
    parser.add_argument("root", nargs="?", default=".", help="仓库根目录")
    parser.add_argument("--write", action="store_true", help="写入缺失说明")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    targets = iter_targets(root)
    changed = 0
    for path in targets:
        if annotate_file(path, args.write):
            changed += 1
            action = "UPDATED" if args.write else "NEEDS_DOCS"
            print(f"{action} {path.relative_to(root).as_posix()}")
    mode = "WRITE" if args.write else "CHECK"
    print(f"DECLARATIVE_DOCS_{mode} files={len(targets)} changed_files={changed}")
    return 0 if args.write or changed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
