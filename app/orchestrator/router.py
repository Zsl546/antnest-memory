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
import re
import urllib.request

from .config import Config


# 规则分类只用于确定性路由。每条规则有权重，最终取最高分；同分时按
# ``TYPE_PRIORITY`` 选择更具体的类型，避免 fact 成为所有内容的兜底垃圾桶。
# 正则使用 IGNORECASE，既覆盖中文也覆盖常见英文工作流词汇。
TYPE_RULES: dict[str, tuple[tuple[int, str], ...]] = {
    "feedback": (
        (5, r"^(不要|别再|禁止|不允许|不得|务必|请勿)"),
        (5, r"(用户|屋主|以后|从现在起|所有任务|所有第一方源码|长期要求)"
            r".{0,24}(必须|不要|不得|一律|都)"),
        (3, r"(纠正|改为|而不是|错误做法|不允许再次|重复发生|踩坑)"),
    ),
    "decision": (
        (5, r"(决定|决策|最终选择|正式名|确定为|定为|采用|选用)"),
        (2, r"(方案|路线|版本|命名|契约).{0,12}(确定|固定|统一)"),
        (2, r"(必须|应当|需要).{0,12}(遵循|跟随|保持一致|停止|关闭)"),
        (4, r"(后续|今后|应当|应).{0,12}(改为|采用|迁移|停止|保留|切换)"),
    ),
    "preference": (
        (4, r"(喜欢|偏好|倾向于|优先选择|更愿意|更喜欢)"),
        (3, r"(用户|我|我们|屋主).{0,12}(希望|倾向|习惯|默认|优先)"),
    ),
    "summary": (
        (5, r"(总结|摘要|总之|汇总|结论是|tldr|summary)"),
    ),
    "entity": (
        (4, r"[\u4e00-\u9fffA-Za-z0-9_.-]{2,30}(位于|属于|隶属于|就职于)"),
        (3, r"(人物|角色|实体|公司|组织|项目).{0,8}(是|名为|叫作|位于|属于)"),
    ),
    "temporal": (
        (4, r"(时间|日期|截止|截至|有效期|开始于|结束于).{0,16}"
            r"(20\d{2}|昨天|今天|明天|上周|下周|去年|今年)"),
        (3, r"^(在|于)?\s*(20\d{2}年|昨天|今天|明天|上周|下周)"),
        (2, r"20\d{2}[-年]\d{1,2}[-月]\d{1,2}日?"),
    ),
    "skill": (
        (4, r"(步骤|流程|工作流|操作指南|如何|怎么做|命令|安装步骤)"),
        (2, r"(配置|实现|调用|部署|验证|修复).{0,8}(方法|方式|步骤)"),
    ),
}

TYPE_PRIORITY = {
    "feedback": 8,
    "decision": 7,
    "preference": 6,
    "summary": 5,
    "entity": 4,
    "temporal": 3,
    "skill": 2,
    "fact": 1,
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
    """按加权规则返回单一记忆类型。

    输入：待分类正文。
    输出：八类之一；无规则命中时为 fact。
    副作用：纯计算。
    实现：调用带置信度的分类函数并丢弃诊断字段，保持既有调用契约不变。
    """
    return classify_type_with_confidence(content)["type"]


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `classify_type_with_confidence`。
# 目的：返回分类结果、置信度和命中依据。 语言与运行环境：Python 3.11 标准库。 命名格式：返回字典字段使用 snake_case。 文件目的：让迁移脚本和测试能区分“强规则命中”和“仅靠默认事实兜底”。 主要实现逻辑：对每种类型累计命中权重，取最高分；同分按业务优先级裁决。 方案优势：相比按字典顺序短路，多个弱信号可以共同支持一个类型， 同时强规则（禁止
# 输入：`content`（str）。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `str`、`TYPE_RULES.items`、`re.search`、`matched.append`、`len`、`max`、`scores.get`、`scores.items` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def classify_type_with_confidence(content: str) -> dict:
    """返回分类结果、置信度和命中依据。

    语言与运行环境：Python 3.11 标准库。
    命名格式：返回字典字段使用 snake_case。
    文件目的：让迁移脚本和测试能区分“强规则命中”和“仅靠默认事实兜底”。
    主要实现逻辑：对每种类型累计命中权重，取最高分；同分按业务优先级裁决。
    方案优势：相比按字典顺序短路，多个弱信号可以共同支持一个类型，
    同时强规则（禁止、决定、总结）不会被后续常见词覆盖。
    输入：正文文本。
    输出：``type``、``confidence``、``matched_rules`` 和 ``scores``。
    副作用：无。
    """
    text = str(content or "")
    scores = {name: 0 for name in TYPE_PRIORITY}
    matched: list[str] = []
    for mem_type, rules in TYPE_RULES.items():
        for weight, pattern in rules:
            if re.search(pattern, text, flags=re.IGNORECASE):
                scores[mem_type] += weight
                matched.append(f"{mem_type}:{pattern}")
    # 长文中出现“截至某日”通常只是事实的上下文，不等于整条记忆是时间型。
    # 对时间类型做一个与长度相关的降权，短通知仍可正常分类为 temporal。
    if len(text) > 160:
        scores["temporal"] = max(0, scores["temporal"] - 3)
    winner = max(
        TYPE_PRIORITY,
        key=lambda name: (scores.get(name, 0), TYPE_PRIORITY[name]))
    if scores.get(winner, 0) <= 0:
        winner = "fact"
    top = scores.get(winner, 0)
    second = max((v for k, v in scores.items() if k != winner), default=0)
    confidence = 0.5 if winner == "fact" else min(
        1.0, 0.55 + top / 20.0 + max(0, top - second) / 20.0)
    return {
        "type": winner,
        "confidence": round(confidence, 4),
        "matched_rules": matched,
        "scores": scores,
    }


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
