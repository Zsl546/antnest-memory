"""分层路由 + 外部引擎适配器。

核心降噪原则：一条记忆只投递给「真正需要它」的少数引擎，绝不广播到全部。
无 Key / 引擎未启用时自动降级为纯本地存储，系统仍完整可用。
"""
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


def classify_type(content: str) -> str:
    c = content.lower()
    for t, kws in TYPE_HINTS.items():
        if any(k in c for k in kws):
            return t
    return "fact"


def _is_success_message(data: dict) -> bool:
    """[R2·V4] 避免把 {'message':'ok'} 之类误判为 error；仅当 message 是纯成功短语时为 True。"""
    return str(data.get("message", "")).strip().lower() in {
        "ok", "success", "saved", "created", "accepted"}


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


class EngineRouter:
    def __init__(self, cfg: Config, store):
        self.cfg = cfg
        self.store = store
        self.enabled = {
            "hindsight": cfg.enable_hindsight,
            "lore": cfg.enable_lore,
            "lore_kb": True,   # 永远启用：纯本地 Markdown 外化
            "mos": cfg.enable_mos,
        }

    def target_layers(self, mem_type: str) -> list[str]:
        allowed = self.cfg.router.route_map.get(mem_type, ["hindsight"])
        return [layer for layer in allowed if self.enabled.get(layer, False)]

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

    def _to_lore_kb(self, payload: dict) -> dict:
        # lore-kb 外化为 Markdown，供 Obsidian 投影（在 brain.snapshot 中统一生成）
        return {"layer": "lore_kb", "status": "queued_markdown"}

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
