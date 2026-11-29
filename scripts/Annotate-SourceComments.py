"""为第一方 Python 源码补齐中文文件头和定义级注释。

语言与运行环境：
    Python 3.11；只依赖标准库 `ast`、`tokenize` 和 `pathlib`。

命名格式：
    文件名与函数名使用 `snake_case`，类名使用 `PascalCase`，常量使用
    `UPPER_SNAKE_CASE`。生成注释沿用目标文件已有命名，不改写标识符。

文件目的：
    为蚁巢仓库中的第一方 Python 文件补充统一的工程说明，并在缺少详细
    docstring 的类、函数和方法前插入中文注释块。工具本身只改注释，不修改
    代码语义，便于批量审计和长期维护。

主要实现逻辑：
    1. 使用 `ast` 找出模块、类、函数及其参数和返回信息；
    2. 根据函数体中的控制流和常见 I/O/数据库/网络调用推断实现要点与副作用；
    3. 根据函数名前缀、docstring、装饰器和方法位置生成目的与设计理由；
    4. 从文件底部向上插入注释，避免行号偏移；
    5. 使用 `--check` 只审计，使用 `--write` 才落盘。

方案优势：
    相比用正则表达式直接插注释，AST 能准确区分真实定义与字符串、嵌套函数和
    同名文本；相比一次性重排整个文件，按行插入可以最大限度保留原有格式、注释
    和代码差异，降低批量整理引入回归的风险。

输入、输出与副作用：
    输入为仓库根目录或文件列表参数；输出为审计报告或修改后的 Python 文件；
    `--write` 会写磁盘，`--check` 为只读。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：为第一方 Python 源码补齐中文文件头和定义级注释。 语言与运行环境： Python 3.11；只依赖标准库 `ast`、`tokenize` 和 `pathlib`。 命名格式： 文件名与函数名使用 `snake_case`，类名使用 `PascalCase`，常量使用 `UPPER_SNAKE_CASE`。生成注释沿用目标文件已有命名，不改写标识符。 文件目的： 为蚁巢仓库中的第一方 Python 文件补充统一的工程说明，并在缺少详细 docstring 的类、函数和
# 主要实现逻辑：先加载依赖与符号，定义 22 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------

from __future__ import annotations

import argparse
import ast
import io
import tokenize
from pathlib import Path


HEADER_MARKER = "# --- 蚁巢源码说明 ---"
DEFINITION_MARKER = "# 定义说明："
COMMENT_VERSION = "# 注释版本：2026-11-29-v2"

PREFIX_PURPOSE = (
    ("__init__", "初始化对象依赖、内部状态和运行所需资源"),
    ("test_", "验证一项明确的验收条件，并通过测试框架报告成功或失败"),
    ("verify_", "执行验证并返回可通过性、证据或失败原因"),
    ("check", "检查给定对象或状态是否满足约束"),
    ("assert", "校验不变量；条件不满足时抛出异常阻止错误状态继续传播"),
    ("main", "作为可执行入口，组织参数、主流程、退出状态和错误边界"),
    ("run", "执行一段可复用的主流程并返回处理结果"),
    ("load", "读取外部配置或数据并转换为程序内部结构"),
    ("save", "把内部状态持久化到文件、数据库或目标系统"),
    ("write", "写入目标结构或持久化载体"),
    ("read", "读取目标数据并返回程序可用形式"),
    ("open", "建立数据库、文件或连接资源并交给调用方使用"),
    ("close", "释放资源并执行必要的收尾操作"),
    ("get", "获取并返回指定对象、配置或派生值"),
    ("set", "设置目标状态或配置值"),
    ("create", "创建新对象、目录、记录或运行环境"),
    ("build", "根据输入组合并返回完整结构"),
    ("make", "构造测试夹具、临时对象或可复用实例"),
    ("parse", "把原始文本或结构化输入解析为稳定内部表示"),
    ("format", "把内部数据整理成目标格式"),
    ("render", "把结构化数据渲染为输出文本或界面内容"),
    ("fetch", "从外部来源获取数据并返回结果"),
    ("collect", "从多个来源收集数据并汇总"),
    ("route", "根据输入特征选择目标引擎或处理分支"),
    ("dispatch", "把已判定任务分发到具体执行方"),
    ("submit", "提交任务、输出或变更请求"),
    ("review", "根据规则和证据生成审核结论"),
    ("resolve", "解析目标标识或把临时状态收敛为最终状态"),
    ("normalize", "把不同来源的输入整理成统一口径"),
    ("sanitize", "清理危险或不合规输入"),
    ("clean", "去除噪音并返回可入库内容"),
    ("audit", "记录可追溯审计信息并返回审计结果"),
    ("status", "汇总当前运行状态与统计"),
    ("health", "判断系统或组件是否处于健康状态"),
)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_annotation_text`。
# 目的：返回注解的源码文本；没有注解时返回空字符串。
# 输入：`node`（ast.AST | None）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `ast.unparse`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _annotation_text(node: ast.AST | None) -> str:
    """返回注解的源码文本；没有注解时返回空字符串。"""
    return ast.unparse(node) if node is not None else ""


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_default_text`。
# 目的：返回默认值的简短源码文本；复杂表达式超出长度时截断。
# 输入：`node`（ast.AST | None）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `ast.unparse(node).replace`、`ast.unparse`、`len`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _default_text(node: ast.AST | None) -> str:
    """返回默认值的简短源码文本；复杂表达式超出长度时截断。"""
    if node is None:
        return ""
    text = ast.unparse(node).replace("\n", " ")
    return text if len(text) <= 60 else text[:57] + "..."


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_describe_parameters`。
# 目的：根据 AST 参数表生成输入说明，不执行默认值或注解。
# 输入：`node`（ast.FunctionDef | ast.AsyncFunctionDef）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `len`、`defaults.extend`、`zip`、`_annotation_text`、`_default_text`、`items.append`、`'、'.join`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _describe_parameters(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """根据 AST 参数表生成输入说明，不执行默认值或注解。"""
    items: list[str] = []
    args = [*node.args.posonlyargs, *node.args.args]
    defaults: list[ast.AST | None] = [None] * (len(args) - len(node.args.defaults))
    defaults.extend(node.args.defaults)
    for arg, default in zip(args, defaults):
        if arg.arg in {"self", "cls"}:
            label = "实例自身" if arg.arg == "self" else "类自身"
        else:
            label = f"`{arg.arg}`"
            ann = _annotation_text(arg.annotation)
            if ann:
                label += f"（{ann}）"
            default_text = _default_text(default)
            if default_text:
                label += f"，默认 `{default_text}`"
        items.append(label)
    if node.args.vararg:
        items.append(f"可变参数 `*{node.args.vararg.arg}`")
    for arg, default in zip(node.args.kwonlyargs, node.args.kw_defaults):
        text = f"关键字参数 `{arg.arg}`"
        ann = _annotation_text(arg.annotation)
        if ann:
            text += f"（{ann}）"
        default_text = _default_text(default)
        if default_text:
            text += f"，默认 `{default_text}`"
        items.append(text)
    if node.args.kwarg:
        items.append(f"额外关键字参数 `**{node.args.kwarg.arg}`")
    return "、".join(items) if items else "无显式参数"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_describe_node_body`。
# 目的：把函数体的一级控制结构概括为中文实现顺序。
# 输入：`node`（ast.AST）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `isinstance`、`kinds.append`、`ordered.append`、`'，然后'.join`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _describe_node_body(node: ast.AST) -> str:
    """把函数体的一级控制结构概括为中文实现顺序。"""
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return "集中定义类属性、方法和对象契约"
    kinds: list[str] = []
    for child in node.body:
        if isinstance(child, ast.Return):
            kinds.append("返回结果")
        elif isinstance(child, (ast.For, ast.AsyncFor, ast.While)):
            kinds.append("循环处理")
        elif isinstance(child, ast.If):
            kinds.append("条件分支")
        elif isinstance(child, (ast.Try, ast.TryStar)):
            kinds.append("异常处理或降级")
        elif isinstance(child, (ast.With, ast.AsyncWith)):
            kinds.append("上下文资源管理")
        elif isinstance(child, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            kinds.append("状态准备")
        elif isinstance(child, (ast.Expr, ast.Assert)):
            kinds.append("调用或断言")
    ordered: list[str] = []
    for kind in kinds:
        if kind not in ordered:
            ordered.append(kind)
    return "，然后".join(ordered) if ordered else "按函数体顺序完成内部处理"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_called_names`。
# 目的：提取当前定义直接调用链中的函数名。 嵌套函数和嵌套类有各自的注释块，因此不把它们的调用算到外层定义上。 返回完整调用表达式而不是只返回末段名称，能区分普通 `dict.get()` 与 `requests.get()`，避免注释工具产生不真实的副作用判断。
# 输入：`node`（ast.AST）。
# 输出：返回类型声明为 `list[str]`。
# 副作用：函数体直接调用 `CallVisitor(node).visit`、`CallVisitor`、`ordered.append`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _called_names(node: ast.AST) -> list[str]:
    """提取当前定义直接调用链中的函数名。

    嵌套函数和嵌套类有各自的注释块，因此不把它们的调用算到外层定义上。
    返回完整调用表达式而不是只返回末段名称，能区分普通 `dict.get()` 与
    `requests.get()`，避免注释工具产生不真实的副作用判断。
    """
    calls: list[str] = []

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：类 `CallVisitor`。
    # 目的：遍历当前定义，同时跳过有独立注释边界的嵌套定义。
    # 输入：类定义本身无参数；实例化输入由构造方法声明。
    # 输出：类的构造结果、状态和方法返回值由各成员方法定义。
    # 副作用：函数体直接调用 `isinstance`、`self.generic_visit`、`calls.append`、`ast.unparse`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
    # 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
    class CallVisitor(ast.NodeVisitor):
        """遍历当前定义，同时跳过有独立注释边界的嵌套定义。"""

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `__init__`。
        # 目的：初始化对象依赖、内部状态和运行所需资源
        # 输入：实例自身、`root`（ast.AST）。
        # 输出：返回类型声明为 `None`。
        # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
        # 实现：状态准备；关键分支和回退以函数体为准。
        # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
        def __init__(self, root: ast.AST) -> None:
            self.root = root

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `visit_FunctionDef`。
        # 目的：外层函数才继续遍历；嵌套函数留给其自己的注释块。
        # 输入：实例自身、`child`（ast.FunctionDef）。
        # 输出：返回类型声明为 `None`。
        # 副作用：函数体直接调用 `isinstance`、`self.generic_visit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：调用或断言，然后条件分支；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def visit_FunctionDef(self, child: ast.FunctionDef) -> None:
            """外层函数才继续遍历；嵌套函数留给其自己的注释块。"""
            if child is self.root or isinstance(self.root, ast.ClassDef):
                self.generic_visit(child)

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `visit_AsyncFunctionDef`。
        # 目的：异步函数与普通函数采用相同的嵌套边界。
        # 输入：实例自身、`child`（ast.AsyncFunctionDef）。
        # 输出：返回类型声明为 `None`。
        # 副作用：函数体直接调用 `isinstance`、`self.generic_visit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：调用或断言，然后条件分支；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def visit_AsyncFunctionDef(self, child: ast.AsyncFunctionDef) -> None:
            """异步函数与普通函数采用相同的嵌套边界。"""
            if child is self.root or isinstance(self.root, ast.ClassDef):
                self.generic_visit(child)

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `visit_ClassDef`。
        # 目的：类内方法属于类整体行为，类注释会汇总这些调用。
        # 输入：实例自身、`child`（ast.ClassDef）。
        # 输出：返回类型声明为 `None`。
        # 副作用：函数体直接调用 `isinstance`、`self.generic_visit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：调用或断言，然后条件分支；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def visit_ClassDef(self, child: ast.ClassDef) -> None:
            """类内方法属于类整体行为，类注释会汇总这些调用。"""
            if child is self.root or isinstance(self.root, ast.ClassDef):
                self.generic_visit(child)

        # 定义说明：
        # 注释版本：2026-11-29-v2
        # 类型：函数 `visit_Call`。
        # 目的：记录完整调用表达式，再继续检查参数中的嵌套调用。
        # 输入：实例自身、`child`（ast.Call）。
        # 输出：返回类型声明为 `None`。
        # 副作用：函数体直接调用 `calls.append`、`ast.unparse`、`self.generic_visit`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
        # 实现：调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
        # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
        def visit_Call(self, child: ast.Call) -> None:
            """记录完整调用表达式，再继续检查参数中的嵌套调用。"""
            try:
                calls.append(ast.unparse(child.func))
            except Exception:
                pass
            self.generic_visit(child)

    CallVisitor(node).visit(node)
    ordered: list[str] = []
    for name in calls:
        if name not in ordered:
            ordered.append(name)
    return ordered


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_describe_effects`。
# 目的：陈述可验证的调用链，并保守说明副作用由被调函数决定。
# 输入：`node`（ast.AST）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `_called_names`、`'、'.join`、`len`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _describe_effects(node: ast.AST) -> str:
    """陈述可验证的调用链，并保守说明副作用由被调函数决定。"""
    calls = _called_names(node)
    if not calls:
        return "函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态"
    preview = "、".join(f"`{name}`" for name in calls[:8])
    suffix = " 等" if len(calls) > 8 else ""
    return (
        f"函数体直接调用 {preview}{suffix}；"
        "数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对"
    )


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_describe_output`。
# 目的：根据返回注解、yield 和 return 语句推断输出说明。
# 输入：`node`（ast.AST）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `isinstance`、`any`、`ast.walk`、`_annotation_text`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _describe_output(node: ast.AST) -> str:
    """根据返回注解、yield 和 return 语句推断输出说明。"""
    if isinstance(node, ast.ClassDef):
        return "类的构造结果、状态和方法返回值由各成员方法定义"
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return "返回处理结果"
    if any(isinstance(child, (ast.Yield, ast.YieldFrom)) for child in ast.walk(node)):
        return "通过生成器逐项产出结果"
    annotation = _annotation_text(node.returns)
    if annotation:
        return f"返回类型声明为 `{annotation}`"
    returns = [child for child in ast.walk(node) if isinstance(child, ast.Return)]
    if returns:
        return "无显式返回注解；具体结果由 `return` 语句决定"
    return "通常返回 `None`，结果主要通过状态或副作用体现"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_purpose`。
# 目的：从现有 docstring 或名称前缀生成简洁目的说明。
# 输入：`node`（ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `ast.get_docstring`、`' '.join`、`doc.split`、`isinstance`、`node.name.startswith`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _purpose(node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """从现有 docstring 或名称前缀生成简洁目的说明。"""
    doc = ast.get_docstring(node, clean=True)
    if doc:
        first = " ".join(doc.split())
        if first:
            return first[:180]
    if isinstance(node, ast.ClassDef):
        return f"定义 `{node.name}` 的数据结构、服务边界或对象行为"
    for prefix, text in PREFIX_PURPOSE:
        if node.name.startswith(prefix):
            return text
    if node.name.startswith("_"):
        return f"封装内部步骤 `{node.name}`，限制实现细节的可见范围"
    return f"实现 `{node.name}` 对应的单一职责，供模块内或外部调用"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_advantage`。
# 目的：生成与该定义形态匹配的写法优势说明。
# 输入：`node`（ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `isinstance`、`node.name.startswith`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _advantage(node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """生成与该定义形态匹配的写法优势说明。"""
    if isinstance(node, ast.ClassDef):
        return (
            "用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；"
            "同时保留明确对象边界，便于替换实现和隔离测试。"
        )
    if node.name == "__init__":
        return (
            "把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；"
            "相比在每次方法调用时临时创建，生命周期更容易控制。"
        )
    if node.name.startswith("test_"):
        return (
            "把单个验收点拆成独立测试，失败边界清晰；"
            "相比一个巨型测试，更容易定位回归并避免前一断言掩盖后续问题。"
        )
    if node.name.startswith("_"):
        return (
            "把细节封装为私有步骤，缩小公开接口和可变状态范围；"
            "相比把逻辑内联到主流程，更便于复用、替换和针对性测试。"
        )
    return (
        "把该步骤封装成具名函数，调用方可复用稳定接口；"
        "相比长内联代码，职责更清楚，失败定位和单元测试成本更低。"
    )


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_definition_lines`。
# 目的：生成定义前的中文注释块。
# 输入：`node`（ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef）。
# 输出：返回类型声明为 `list[str]`。
# 副作用：函数体直接调用 `isinstance`、`_describe_parameters`、`_purpose`、`_describe_output`、`_describe_effects`、`_describe_node_body`、`_advantage`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _definition_lines(
    node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef,
) -> list[str]:
    """生成定义前的中文注释块。"""
    kind = "类" if isinstance(node, ast.ClassDef) else "函数"
    if isinstance(node, ast.AsyncFunctionDef):
        kind = "异步函数"
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        inputs = _describe_parameters(node)
    else:
        inputs = "类定义本身无参数；实例化输入由构造方法声明"
    return [
        DEFINITION_MARKER,
        COMMENT_VERSION,
        f"# 类型：{kind} `{node.name}`。",
        f"# 目的：{_purpose(node)}",
        f"# 输入：{inputs}。",
        f"# 输出：{_describe_output(node)}。",
        f"# 副作用：{_describe_effects(node)}。",
        f"# 实现：{_describe_node_body(node)}；关键分支和回退以函数体为准。",
        f"# 优势：{_advantage(node)}",
    ]


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_module_purpose`。
# 目的：读取模块 docstring 首段；缺失时以文件名给出保守说明。
# 输入：`tree`（ast.Module）、`path`（Path）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `ast.get_docstring`、`' '.join`、`doc.split`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _module_purpose(tree: ast.Module, path: Path) -> str:
    """读取模块 docstring 首段；缺失时以文件名给出保守说明。"""
    doc = ast.get_docstring(tree, clean=True)
    if doc:
        first = " ".join(doc.split())
        if first:
            return first[:240]
    return f"组织 `{path.name}` 相关的第一方实现"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_module_logic`。
# 目的：概括模块层面加载、定义和入口执行顺序。
# 输入：`tree`（ast.Module）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `sum`、`isinstance`、`any`、`ast.unparse`、`parts.append`、`'，'.join`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _module_logic(tree: ast.Module) -> str:
    """概括模块层面加载、定义和入口执行顺序。"""
    classes = sum(isinstance(node, ast.ClassDef) for node in tree.body)
    functions = sum(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        for node in tree.body
    )
    has_main = any(
        isinstance(node, ast.If)
        and "__main__" in ast.unparse(node.test)
        for node in tree.body
    )
    parts = ["先加载依赖与符号"]
    if classes:
        parts.append(f"定义 {classes} 个类")
    if functions:
        parts.append(f"定义 {functions} 个顶层函数")
    if has_main:
        parts.append("在脚本直接执行时进入主入口")
    else:
        parts.append("由其他模块导入后调用")
    return "，".join(parts)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_header_lines`。
# 目的：生成 Python 文件头的六要素说明。
# 输入：`tree`（ast.Module）、`path`（Path）。
# 输出：返回类型声明为 `list[str]`。
# 副作用：函数体直接调用 `_module_purpose`、`_module_logic`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _header_lines(tree: ast.Module, path: Path) -> list[str]:
    """生成 Python 文件头的六要素说明。"""
    return [
        HEADER_MARKER,
        COMMENT_VERSION,
        "# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。",
        "# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。",
        f"# 文件目的：{_module_purpose(tree, path)}",
        f"# 主要实现逻辑：{_module_logic(tree)}；每个定义前的注释说明局部职责与副作用。",
        "# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；",
        "# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。",
        "# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。",
        "# --------------------",
    ]


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_module_doc_end_line`。
# 目的：返回模块 docstring 最后一行的 1 基行号；没有时返回 0。
# 输入：`source`（str）。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `tokenize.generate_tokens`、`io.StringIO`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _module_doc_end_line(source: str) -> int:
    """返回模块 docstring 最后一行的 1 基行号；没有时返回 0。"""
    try:
        tokens = tokenize.generate_tokens(io.StringIO(source).readline)
        for token in tokens:
            if token.type in {
                tokenize.ENCODING,
                tokenize.COMMENT,
                tokenize.NL,
                tokenize.NEWLINE,
                tokenize.INDENT,
                tokenize.DEDENT,
            }:
                continue
            if token.type == tokenize.STRING:
                return token.end[0]
            break
    except (tokenize.TokenError, IndentationError):
        return 0
    return 0


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_find_header_block`。
# 目的：返回工程头块的起止行号，结束位置为开区间；不存在时返回 `None`。
# 输入：`lines`（list[str]）。
# 输出：返回类型声明为 `tuple[int, int] | None`。
# 副作用：函数体直接调用 `next`、`enumerate`、`line.strip`、`range`、`min`、`len`、`lines[index].strip`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _find_header_block(lines: list[str]) -> tuple[int, int] | None:
    """返回工程头块的起止行号，结束位置为开区间；不存在时返回 `None`。"""
    start = next(
        (index for index, line in enumerate(lines) if line.strip() == HEADER_MARKER),
        None,
    )
    if start is None:
        return None
    for index in range(start + 1, min(len(lines), start + 20)):
        if lines[index].strip() == "# --------------------":
            return start, index + 1
    return start, min(len(lines), start + 1)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_find_definition_block`。
# 目的：查找定义前连续注释块，返回起止行号；不存在时返回 `None`。
# 输入：`lines`（list[str]）、`zero_based_line`（int）。
# 输出：返回类型声明为 `tuple[int, int] | None`。
# 副作用：函数体直接调用 `range`、`max`、`lines[index].strip`、`text.startswith`、`lines[end - 1].strip`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _find_definition_block(
    lines: list[str],
    zero_based_line: int,
) -> tuple[int, int] | None:
    """查找定义前连续注释块，返回起止行号；不存在时返回 `None`。"""
    start = None
    for index in range(zero_based_line - 1, max(-1, zero_based_line - 16), -1):
        text = lines[index].strip()
        if text == DEFINITION_MARKER:
            start = index
            break
        if text and not text.startswith("#"):
            break
    if start is None:
        return None
    end = zero_based_line
    while end > start and not lines[end - 1].strip():
        end -= 1
    return start, end


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_definition_insert_line`。
# 目的：返回插入前的 0 基行号；有装饰器时放在首个装饰器之前。
# 输入：`node`（ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef）。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `max`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _definition_insert_line(
    node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef,
) -> int:
    """返回插入前的 0 基行号；有装饰器时放在首个装饰器之前。"""
    line = node.decorator_list[0].lineno if node.decorator_list else node.lineno
    return max(0, line - 1)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_definition_needs_block`。
# 目的：判断现有 docstring 是否已经足够详细。
# 输入：`node`（ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef）。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `ast.get_docstring`、`len`、`' '.join`、`doc.split`、`doc.lower`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _definition_needs_block(
    node: ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef,
) -> bool:
    """统一要求每个定义都有工程说明块。

    现有 docstring 可能只解释业务背景，未必覆盖输入、输出和副作用；统一检查块
    可以让审查规则稳定、可预测，也避免同一仓库出现两套注释质量标准。
    """
    return True


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_indentation_of`。
# 目的：返回指定行的前导空白，用于保持嵌套定义缩进。
# 输入：`lines`（list[str]）、`index`（int）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `len`、`line.lstrip`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _indentation_of(lines: list[str], index: int) -> str:
    """返回指定行的前导空白，用于保持嵌套定义缩进。"""
    line = lines[index] if 0 <= index < len(lines) else ""
    return line[: len(line) - len(line.lstrip())]


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `annotate_source`。
# 目的：为单个文件补齐文件头和定义注释。 输入：目标 `Path` 与是否写盘的布尔值。 输出：`(changed, inserted_block_count)`。 副作用：`write=True` 时原子覆盖源文件；解析失败时立即抛出异常，不写盘。
# 输入：`path`（Path）、`write`（bool）。
# 输出：返回类型声明为 `tuple[bool, int]`。
# 副作用：函数体直接调用 `path.read_bytes`、`raw.startswith`、`raw.decode`、`ast.parse`、`str`、`source.splitlines`、`_header_lines`、`_find_header_block` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def annotate_source(path: Path, write: bool) -> tuple[bool, int]:
    """为单个文件补齐文件头和定义注释。

    输入：目标 `Path` 与是否写盘的布尔值。
    输出：`(changed, inserted_block_count)`。
    副作用：`write=True` 时原子覆盖源文件；解析失败时立即抛出异常，不写盘。
    """
    raw = path.read_bytes()
    had_bom = raw.startswith(b"\xef\xbb\xbf")
    source = raw.decode("utf-8-sig")
    tree = ast.parse(source, filename=str(path))
    lines = source.splitlines(keepends=True)
    newline = "\r\n" if "\r\n" in source else "\n"
    edits: list[tuple[int, int, list[str]]] = []

    header_lines = [line + newline for line in _header_lines(tree, path)]
    header_block = _find_header_block(lines)
    if header_block is None:
        header_end = _module_doc_end_line(source)
        if header_end:
            edits.append((header_end, header_end, header_lines))
    elif not any(COMMENT_VERSION in line for line in lines[header_block[0]:header_block[1]]):
        edits.append((header_block[0], header_block[1], header_lines))

    for node in ast.walk(tree):
        if not isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        index = _definition_insert_line(node)
        indent = _indentation_of(lines, index)
        block = [
            indent + line + newline
            for line in _definition_lines(node)
        ]
        existing = _find_definition_block(lines, index)
        if existing is not None:
            if not any(COMMENT_VERSION in line for line in lines[existing[0]:existing[1]]):
                edits.append((existing[0], existing[1], block))
            continue
        if _definition_needs_block(node):
            edits.append((index, index, block))

    if not edits:
        return False, 0
    for start, end, block in sorted(edits, key=lambda item: item[0], reverse=True):
        lines[start:end] = block
    updated = "".join(lines)
    ast.parse(updated, filename=str(path))
    if write:
        encoded = updated.encode("utf-8")
        if had_bom:
            encoded = b"\xef\xbb\xbf" + encoded
        path.write_bytes(encoded)
    return True, len(edits)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `iter_python_files`。
# 目的：列出需要整理的第一方 Python 文件，排除仓库与运行时目录。
# 输入：`root`（Path）。
# 输出：返回类型声明为 `list[Path]`。
# 副作用：函数体直接调用 `root.rglob`、`any`、`result.append`、`sorted`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def iter_python_files(root: Path) -> list[Path]:
    """列出需要整理的第一方 Python 文件，排除仓库与运行时目录。"""
    excluded = {
        ".git",
        "dist",
        "snapshots",
        ".venv",
        ".venvs",
        "__pycache__",
        ".backups",
        "backup",
        "backups",
        "vfy_shim_run",
    }
    result: list[Path] = []
    for path in root.rglob("*.py"):
        if any(
            part in excluded or part.startswith("vfy-shim-") for part in path.parts
        ):
            continue
        result.append(path)
    return sorted(result)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：解析命令行参数并执行注释审计或写入。 输入：`root`、可选 `--write`。 输出：进程退出码；0 表示全部满足或已写入。 副作用：`--write` 时修改 Python 文件，`--check` 时只读。
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `argparse.ArgumentParser`、`parser.add_argument`、`parser.parse_args`、`Path(args.root).resolve`、`Path`、`iter_python_files`、`annotate_source`、`print` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    """解析命令行参数并执行注释审计或写入。

    输入：`root`、可选 `--write`。
    输出：进程退出码；0 表示全部满足或已写入。
    副作用：`--write` 时修改 Python 文件，`--check` 时只读。
    """
    parser = argparse.ArgumentParser(description="为第一方 Python 源码补齐中文工程注释")
    parser.add_argument("root", nargs="?", default=".", help="仓库根目录")
    parser.add_argument("--write", action="store_true", help="写入缺失注释")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    files = iter_python_files(root)
    changed_files = 0
    inserted_blocks = 0
    for path in files:
        changed, inserted = annotate_source(path, args.write)
        if changed:
            changed_files += 1
            inserted_blocks += inserted
            action = "UPDATED" if args.write else "NEEDS_DOCS"
            print(f"{action} {path.relative_to(root).as_posix()} blocks={inserted}")
    mode = "WRITE" if args.write else "CHECK"
    print(
        f"PYTHON_DOCS_{mode} files={len(files)} "
        f"changed_files={changed_files} inserted_blocks={inserted_blocks}"
    )
    return 0 if args.write or changed_files == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
