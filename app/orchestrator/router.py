"""分层路由 + 外部引擎适配器。

核心降噪原则：一条记忆只投递给「真正需要它」的少数引擎，绝不广播到全部。
无 Key / 引擎未启用时自动降级为纯本地存储，系统仍完整可用。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：分层路由 + 外部引擎适配器。 核心降噪原则：一条记忆只投递给「真正需要它」的少数引擎，绝不广播到全部。 无 Key / 引擎未启用时自动降级为纯本地存储，系统仍完整可用。
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 3 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import json
import urllib.request

from .config import Config


# 关键词 → 记忆类型（规则分类只用于路由，不用于语义理解，符合确定性边界）
TYPE_HINTS = {
    "decision": ("决定", "选择", "采用", "决策", "decided", "chose"),
    "preference": ("喜欢", "偏好", "倾向于", "prefer", "like", "always"),
    "skill": ("技能", "学会", "方法", "步骤", "how to", "workflow"),
    "entity": ("是", "位于", "属于", "works at", "located in"),
    "temporal": ("去年", "上周", "202", "六月", "last", "yesterday"),
    "summary": ("总结", "摘要", "总之", "summary", "tldr"),
    "feedback": ("不要", "别再", "纠正", "wrong", "instead"),
}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `classify_type`。
# 目的：实现 `classify_type` 对应的单一职责，供模块内或外部调用
# 输入：`content`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `content.lower`、`TYPE_HINTS.items`、`any`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def classify_type(content: str) -> str:
    c = content.lower()
    for t, kws in TYPE_HINTS.items():
        if any(k in c for k in kws):
            return t
    return "fact"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_is_success_message`。
# 目的：[R2·V4] 避免把 {'message':'ok'} 之类误判为 error；仅当 message 是纯成功短语时为 True。
# 输入：`data`（dict）。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `str(data.get('message', '')).strip().lower`、`str(data.get('message', '')).strip`、`str`、`data.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _is_success_message(data: dict) -> bool:
    """[R2·V4] 避免把 {'message':'ok'} 之类误判为 error；仅当 message 是纯成功短语时为 True。"""
    return str(data.get("message", "")).strip().lower() in {
        "ok", "success", "saved", "created", "accepted"}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_body_verdict`。
# 目的：[R2·V4] 返回 (is_success, error_msg)。保守：只否决明确失败信号，不误伤正常 200/201。
# 输入：`raw`（bytes）、`code`（int）。
# 输出：返回类型声明为 `tuple[bool, str]`。
# 副作用：函数体直接调用 `raw.decode('utf-8', 'replace').strip`、`raw.decode`、`json.loads`、`isinstance`、`data.get`、`str`、`str(data.get('status', '')).lower`、`type`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后条件分支，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _body_verdict(raw: bytes, code: int) -> tuple[bool, str]:
    """[R2·V4] 返回 (is_success, error_msg)。保守：只否决明确失败信号，不误伤正常 200/201。"""
    text = raw.decode("utf-8", "replace").strip()
    if not text:                       # 201/204 常见空 body → 判成功，避免误伤
        return True, ""
    try:
        data = json.loads(text)
    except Exception:                  # 非空且非 JSON（HTML/纯文本）→ 业务层异常
        return False, f"non-JSON body (HTTP {code}): {text[:80]}"
    if isinstance(data, dict):
        # [R2·V4 实测校正] error/detail 是明确的错误字段语义（error 通用、detail 为
        # RFC7807/FastAPI 标准错误字段），保留为失败信号。message 是通用信息字段：
        # 真实 mos 成功响应为 200+{"code":200,"message":"Memory added successfully","data":[]}，
        # 若把 message 当错误信号会误伤真实成功投递（已实测复现）。故 message 不参与
        # 失败判定——这也契合设计 §1 V4 §2「不硬编码引擎专属成功字段」的原则。
        # _is_success_message 保留为兼容守卫（无需再用于 message 白名单）。
        err = data.get("error") or data.get("detail")
        if err:                        # 明确 error 字段（含报告 422 用例）
            return False, f"engine business error: {str(err)[:120]}"
        c = data.get("code")
        if isinstance(c, int) and not isinstance(c, bool) and (c < 200 or c >= 300):
            return False, f"engine business code {c} (HTTP {code})"
        status = str(data.get("status", "")).lower()
        if status in {"error", "failed", "rejected", "false"}:
            return False, f"engine status={status} (HTTP {code})"
        if data.get("success") is False:
            return False, f"engine success=false (HTTP {code})"
        # {"ok":true} / {} / {"code":200,"data":...} / {"hits":...} → 成功
        return True, ""
    if isinstance(data, list):         # hindsight 可能直返 list
        return True, ""
    return False, f"unexpected body type {type(data).__name__} (HTTP {code})"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `EngineRouter`。
# 目的：定义 `EngineRouter` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `self.cfg.router.route_map.get`、`self.enabled.get`、`self._to_lore_kb`、`self._http`、`str`、`{'hindsight': self.cfg.hindsight_url, 'lore': self.cfg.lore_url, 'mos': self.cfg.mos_url}[engine].rstrip`、`json.dumps(body).encode`、`json.dumps` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class EngineRouter:
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`cfg`（Config）、`store`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, cfg: Config, store):
        self.cfg = cfg
        self.store = store
        self.enabled = {
            "hindsight": cfg.enable_hindsight,
            "lore": cfg.enable_lore,
            "lore_kb": True,   # 永远启用：纯本地 Markdown 外化
            "mos": cfg.enable_mos,
        }

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `target_layers`。
    # 目的：实现 `target_layers` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身、`mem_type`（str）。
    # 输出：返回类型声明为 `list[str]`。
    # 副作用：函数体直接调用 `self.cfg.router.route_map.get`、`self.enabled.get`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def target_layers(self, mem_type: str) -> list[str]:
        allowed = self.cfg.router.route_map.get(mem_type, ["hindsight"])
        return [layer for layer in allowed if self.enabled.get(layer, False)]

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `dispatch`。
    # 目的：把记忆投递到指定引擎；未启用则记录为 local_only。
    # 输入：实例自身、`layer`（str）、`payload`（dict）。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `self.enabled.get`、`self._to_lore_kb`、`self._http`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后条件分支，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def dispatch(self, layer: str, payload: dict) -> dict:
        """把记忆投递到指定引擎；未启用则记录为 local_only。"""
        if not self.enabled.get(layer):
            return {"layer": layer, "status": "disabled"}
        try:
            if layer == "lore_kb":
                return self._to_lore_kb(payload)
            if layer == "hindsight":
                # 真实 Hindsight API：先确保 bank 存在（PUT 幂等），再 POST items
                self._http("hindsight", "/v1/default/banks/default", {}, method="PUT")
                return self._http("hindsight", "/v1/default/banks/default/memories", {
                    "items": [{"content": payload["content"]}]})
            if layer == "lore":
                # 真实 lore API 要求 Bearer Token
                return self._http("lore", "/v1/memories", {
                    "content": payload["content"], "tags": [payload["mem_type"]]},
                    headers={"Authorization": f"Bearer {self.cfg.lore_api_key}"})
            if layer == "mos":
                return self._http("mos", "/product/add", {
                    "user_id": "default", "content": payload["content"]})
        except Exception as e:  # 引擎临时不可用不阻断主流程（本地记忆已落盘）
            return {"layer": layer, "status": "error", "error": str(e)[:120]}
        return {"layer": layer, "status": "unknown"}

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_to_lore_kb`。
    # 目的：封装内部步骤 `_to_lore_kb`，限制实现细节的可见范围
    # 输入：实例自身、`payload`（dict）。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _to_lore_kb(self, payload: dict) -> dict:
        # lore-kb 外化为 Markdown，供 Obsidian 投影（在 brain.snapshot 中统一生成）
        return {"layer": "lore_kb", "status": "queued_markdown"}

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_http`。
    # 目的：封装内部步骤 `_http`，限制实现细节的可见范围
    # 输入：实例自身、`engine`（str）、`path`（str）、`body`（dict）、关键字参数 `method`（str），默认 `'POST'`、关键字参数 `headers`（dict | None），默认 `None`。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `{'hindsight': self.cfg.hindsight_url, 'lore': self.cfg.lore_url, 'mos': self.cfg.mos_url}[engine].rstrip`、`json.dumps(body).encode`、`json.dumps`、`hdrs.update`、`urllib.request.Request`、`urllib.request.urlopen`、`r.read`、`_body_verdict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支，然后上下文资源管理；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    def _http(self, engine: str, path: str, body: dict, *,
              method: str = "POST", headers: dict | None = None) -> dict:
        url = {"hindsight": self.cfg.hindsight_url,
               "lore": self.cfg.lore_url,
               "mos": self.cfg.mos_url}[engine].rstrip("/") + path
        data = json.dumps(body).encode()
        hdrs = {"Content-Type": "application/json"}
        if headers:
            hdrs.update(headers)
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        with urllib.request.urlopen(req, timeout=8) as r:
            raw = r.read()
            ok, err = _body_verdict(raw, r.status)
            if not ok:
                return {"layer": engine, "status": "error", "code": r.status, "error": err}
            return {"layer": engine, "status": "ok", "code": r.status}
