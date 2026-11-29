"""引擎读回适配器（批次1 · P0核心）：让"五工具融合"从只写变读写闭环。

背景：原 recall() 只从本地 SQLite 召回（rrf_fuse 仅有 "local" 单一来源），
      Hindsight/lore/MemOS 写入的记忆从不参与检索——这是最大的结构性隐患。
本模块以纯加法方式补齐读取侧：

设计约束（严格遵守"不动现有内容"）：
  1. 不修改 router.py / config.py / 三个引擎容器里的任何东西。
  2. 只读 HTTP GET/POST，不改引擎数据。
  3. 任何异常都吞掉并返回空列表——引擎不可用时行为退回原状（降级安全）。
  4. 引擎 id 与本地 id 不同源：用"内容文本"作为桥接键，返回文本列表，
     由 brain.recall() 决定是否/如何并入本地候选池。

真实端点（本次满血验证中已实测确认）：
  - Hindsight : POST /v1/default/banks/default/memories/recall  body {"query":...}
  - lore      : GET  /v1/search?query=...&scope=all              Bearer Token
  - MemOS     : POST /product/search  body {"query":..,"user_id":"default"}
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：引擎读回适配器（批次1 · P0核心）：让"五工具融合"从只写变读写闭环。 背景：原 recall() 只从本地 SQLite 召回（rrf_fuse 仅有 "local" 单一来源）， Hindsight/lore/MemOS 写入的记忆从不参与检索——这是最大的结构性隐患。 本模块以纯加法方式补齐读取侧： 设计约束（严格遵守"不动现有内容"）： 1. 不修改 router.py / config.py / 三个引擎容器里的任何东西。 2. 只读 HTTP GET/POST
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 5 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import json
import urllib.parse
import urllib.request


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_post`。
# 目的：封装内部步骤 `_post`，限制实现细节的可见范围
# 输入：`url`（str）、`body`（dict）、`timeout`（float），默认 `5.0`、`headers`（dict | None），默认 `None`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `json.dumps(body).encode`、`json.dumps`、`hdrs.update`、`urllib.request.Request`、`urllib.request.urlopen`、`json.loads`、`r.read().decode`、`r.read`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后上下文资源管理；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _post(url: str, body: dict, timeout: float = 5.0, headers: dict | None = None):
    data = json.dumps(body).encode()
    hdrs = {"Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_get`。
# 目的：封装内部步骤 `_get`，限制实现细节的可见范围
# 输入：`url`（str）、`timeout`（float），默认 `5.0`、`headers`（dict | None），默认 `None`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `urllib.request.Request`、`urllib.request.urlopen`、`json.loads`、`r.read().decode`、`r.read`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后上下文资源管理；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _get(url: str, timeout: float = 5.0, headers: dict | None = None):
    req = urllib.request.Request(url, headers=headers or {}, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_texts_from_hindsight`。
# 目的：兼容 Hindsight recall 多种返回形态：results/memories/直接 list。
# 输入：`data`。
# 输出：返回类型声明为 `list[str]`。
# 副作用：函数体直接调用 `isinstance`、`data.get`、`items.get`、`it.get`、`t.strip`、`out.append`、`it.strip`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _texts_from_hindsight(data) -> list[str]:
    """兼容 Hindsight recall 多种返回形态：results/memories/直接 list。"""
    out: list[str] = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = (data.get("results") or data.get("memories")
                 or data.get("items") or data.get("data") or [])
        if isinstance(items, dict):
            items = items.get("items") or items.get("results") or []
    else:
        items = []
    for it in items or []:
        if isinstance(it, dict):
            t = it.get("content") or it.get("text") or it.get("memory") or it.get("fact")
            if isinstance(t, str) and t.strip():
                out.append(t.strip())
        elif isinstance(it, str) and it.strip():
            out.append(it.strip())
    return out


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_texts_from_lore`。
# 目的：封装内部步骤 `_texts_from_lore`，限制实现细节的可见范围
# 输入：`data`。
# 输出：返回类型声明为 `list[str]`。
# 副作用：函数体直接调用 `isinstance`、`data.get`、`it.get`、`t.strip`、`out.append`、`it.strip`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _texts_from_lore(data) -> list[str]:
    out: list[str] = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        # lore /v1/search 实测返回 {"hits":[{id,title,score,...}]}
        items = (data.get("hits") or data.get("results")
                 or data.get("memories") or data.get("items") or [])
    else:
        items = []
    for it in items or []:
        if isinstance(it, dict):
            # 内容字段是 title（lore 把记忆标题/正文放在 title）
            t = (it.get("title") or it.get("content") or it.get("text")
                 or it.get("memory") or it.get("snippet"))
            if isinstance(t, str) and t.strip():
                out.append(t.strip())
        elif isinstance(it, str) and it.strip():
            out.append(it.strip())
    return out


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_texts_from_mos`。
# 目的：封装内部步骤 `_texts_from_mos`，限制实现细节的可见范围
# 输入：`data`。
# 输出：返回类型声明为 `list[str]`。
# 副作用：函数体直接调用 `isinstance`、`data.get`、`collect`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _texts_from_mos(data) -> list[str]:
    out: list[str] = []

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `collect`。
    # 目的：从多个来源收集数据并汇总
    # 输入：`items`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `isinstance`、`it.get`、`t.strip`、`out.append`、`collect`、`it.strip`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：循环处理；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def collect(items):
        for it in items or []:
            if isinstance(it, dict):
                t = (it.get("memory") or it.get("content") or it.get("text")
                     or it.get("value") or it.get("fact"))
                if isinstance(t, str) and t.strip():
                    out.append(t.strip())
                # pref_mem/tool_mem 等是 [{cube_id, memories:[...]}]，递归下钻
                for key in ("memories", "text_mem", "act_mem", "para_mem", "items"):
                    sub = it.get(key)
                    if isinstance(sub, list):
                        collect(sub)
            elif isinstance(it, str) and it.strip():
                out.append(it.strip())

    if isinstance(data, dict):
        # MemOS /product/search 实测返回 {"code":200,"data":{"text_mem":[...],...}}
        payload = data.get("data", data)
        if isinstance(payload, dict):
            # 按优先级展开各记忆桶
            for key in ("text_mem", "act_mem", "para_mem", "memories",
                        "result", "results", "items"):
                if key in payload:
                    collect(payload[key])
    elif isinstance(data, list):
        collect(data)
    return out


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `EngineReader`。
# 目的：只读地从上三个引擎召回文本；默认全开，任何失败返回空。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `getattr`、`self._hindsight`、`self._lore`、`self._mos`、`self.cfg.hindsight_url.rstrip`、`_post`、`_texts_from_hindsight`、`self.cfg.lore_url.rstrip` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class EngineReader:
    """只读地从上三个引擎召回文本；默认全开，任何失败返回空。"""

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`cfg`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, cfg):
        self.cfg = cfg

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `recall_all`。
    # 目的：实现 `recall_all` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`query`（str）、`top_k`（int），默认 `5`。
    # 输出：返回类型声明为 `dict[str, list[str]]`。
    # 副作用：函数体直接调用 `getattr`、`self._hindsight`、`self._lore`、`self._mos`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def recall_all(self, query: str, top_k: int = 5) -> dict[str, list[str]]:
        result: dict[str, list[str]] = {}
        if getattr(self.cfg, "enable_hindsight", False):
            result["hindsight"] = self._hindsight(query, top_k)
        if getattr(self.cfg, "enable_lore", False):
            result["lore"] = self._lore(query, top_k)
        if getattr(self.cfg, "enable_mos", False):
            result["mos"] = self._mos(query, top_k)
        return result

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_hindsight`。
    # 目的：封装内部步骤 `_hindsight`，限制实现细节的可见范围
    # 输入：实例自身、`query`（str）、`top_k`（int）。
    # 输出：返回类型声明为 `list[str]`。
    # 副作用：函数体直接调用 `self.cfg.hindsight_url.rstrip`、`_post`、`_texts_from_hindsight`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _hindsight(self, query: str, top_k: int) -> list[str]:
        try:
            url = self.cfg.hindsight_url.rstrip("/") + "/v1/default/banks/default/memories/recall"
            data = _post(url, {"query": query, "max_tokens": 2048})
            return _texts_from_hindsight(data)[:top_k]
        except Exception:
            return []

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_lore`。
    # 目的：封装内部步骤 `_lore`，限制实现细节的可见范围
    # 输入：实例自身、`query`（str）、`top_k`（int）。
    # 输出：返回类型声明为 `list[str]`。
    # 副作用：函数体直接调用 `self.cfg.lore_url.rstrip`、`urllib.parse.urlencode`、`_get`、`_texts_from_lore`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _lore(self, query: str, top_k: int) -> list[str]:
        try:
            base = self.cfg.lore_url.rstrip("/")
            qs = urllib.parse.urlencode({"query": query, "limit": top_k, "scope": "all", "min_score": 0})
            data = _get(base + "/v1/search?" + qs,
                        headers={"Authorization": f"Bearer {self.cfg.lore_api_key}"})
            return _texts_from_lore(data)[:top_k]
        except Exception:
            return []

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_mos`。
    # 目的：封装内部步骤 `_mos`，限制实现细节的可见范围
    # 输入：实例自身、`query`（str）、`top_k`（int）。
    # 输出：返回类型声明为 `list[str]`。
    # 副作用：函数体直接调用 `self.cfg.mos_url.rstrip`、`_post`、`_texts_from_mos`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _mos(self, query: str, top_k: int) -> list[str]:
        try:
            url = self.cfg.mos_url.rstrip("/") + "/product/search"
            data = _post(url, {"query": query, "user_id": "default", "top_k": top_k})
            return _texts_from_mos(data)[:top_k]
        except Exception:
            return []
