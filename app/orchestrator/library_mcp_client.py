"""宿主注入的 MCP 工具函数 → library_bridge.McpLibraryBackend 所需 client 对象（纯加法）。

凭证不进代码：三个 callable 由宿主注入（library_search / clip_page / library_upload）。
本模块只做薄包装与参数校验，不做任何语义判断；异常由 backend 层降级为 ClipResult(ok=False)。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：宿主注入的 MCP 工具函数 → library_bridge.McpLibraryBackend 所需 client 对象（纯加法）。 凭证不进代码：三个 callable 由宿主注入（library_search / clip_page / library_upload）。 本模块只做薄包装与参数校验，不做任何语义判断；异常由 backend 层降级为 ClipResult(ok=False)。
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `LibraryMcpClient`。
# 目的：把宿主 callable 包装成 McpLibraryBackend 契约对象。 宿主签名约定（与 library_bridge.McpLibraryBackend 调用一致）： library_search(query=..., targets=[...]) clip_page(url=..., parent_node_id=...) library_up
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `callable`、`ValueError`、`cls`、`self._search`、`self._clip`、`self._upload`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class LibraryMcpClient:
    """把宿主 callable 包装成 McpLibraryBackend 契约对象。

    宿主签名约定（与 library_bridge.McpLibraryBackend 调用一致）：
      library_search(query=..., targets=[...])
      clip_page(url=..., parent_node_id=...)
      library_upload(path=..., parent_node_id=..., node_kind="doc")
    """

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`search`、`clip`、`upload`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `callable`、`ValueError`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：循环处理，然后状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, search, clip, upload):
        for name, fn in (("search", search), ("clip", clip), ("upload", upload)):
            if not callable(fn):
                raise ValueError(f"LibraryMcpClient 需要 callable：{name} 不是可调用对象")
        self._search, self._clip, self._upload = search, clip, upload

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `from_callables`。
    # 目的：工厂：由宿主注入三个工具函数（凭证留在宿主侧）。
    # 输入：类自身、`search`、`clip`、`upload`。
    # 输出：返回类型声明为 `'LibraryMcpClient'`。
    # 副作用：函数体直接调用 `cls`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    @classmethod
    def from_callables(cls, search, clip, upload) -> "LibraryMcpClient":
        """工厂：由宿主注入三个工具函数（凭证留在宿主侧）。"""
        return cls(search, clip, upload)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `library_search`。
    # 目的：实现 `library_search` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`query`（str）、关键字参数 `targets`（list[str]）。
    # 输出：返回类型声明为 `list[dict]`。
    # 副作用：函数体直接调用 `self._search`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def library_search(self, query: str, *, targets: list[str]) -> list[dict]:
        return self._search(query=query, targets=targets)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `clip_page`。
    # 目的：实现 `clip_page` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`url`（str）、关键字参数 `parent_node_id`（str）、关键字参数 `content`（str | None），默认 `None`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `self._clip`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def clip_page(self, url: str, *, parent_node_id: str, content: str | None = None):
        # content 是桥接层可选参数，宿主 clip 工具签名不含它，不向下透传
        return self._clip(url=url, parent_node_id=parent_node_id)

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `library_upload`。
    # 目的：实现 `library_upload` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`path`（str）、关键字参数 `parent_node_id`（str）、关键字参数 `node_kind`（str），默认 `'doc'`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `self._upload`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def library_upload(self, path: str, *, parent_node_id: str, node_kind: str = "doc"):
        return self._upload(path=path, parent_node_id=parent_node_id, node_kind=node_kind)
