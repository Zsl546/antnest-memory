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
from __future__ import annotations

import json
import urllib.parse
import urllib.request


def _post(url: str, body: dict, timeout: float = 5.0, headers: dict | None = None):
    data = json.dumps(body).encode()
    hdrs = {"Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _get(url: str, timeout: float = 5.0, headers: dict | None = None):
    req = urllib.request.Request(url, headers=headers or {}, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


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


def _texts_from_mos(data) -> list[str]:
    out: list[str] = []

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


class EngineReader:
    """只读地从上三个引擎召回文本；默认全开，任何失败返回空。"""

    def __init__(self, cfg):
        self.cfg = cfg

    def recall_all(self, query: str, top_k: int = 5) -> dict[str, list[str]]:
        result: dict[str, list[str]] = {}
        if getattr(self.cfg, "enable_hindsight", False):
            result["hindsight"] = self._hindsight(query, top_k)
        if getattr(self.cfg, "enable_lore", False):
            result["lore"] = self._lore(query, top_k)
        if getattr(self.cfg, "enable_mos", False):
            result["mos"] = self._mos(query, top_k)
        return result

    def _hindsight(self, query: str, top_k: int) -> list[str]:
        try:
            url = self.cfg.hindsight_url.rstrip("/") + "/v1/default/banks/default/memories/recall"
            data = _post(url, {"query": query, "max_tokens": 2048})
            return _texts_from_hindsight(data)[:top_k]
        except Exception:
            return []

    def _lore(self, query: str, top_k: int) -> list[str]:
        try:
            base = self.cfg.lore_url.rstrip("/")
            qs = urllib.parse.urlencode({"query": query, "limit": top_k, "scope": "all", "min_score": 0})
            data = _get(base + "/v1/search?" + qs,
                        headers={"Authorization": f"Bearer {self.cfg.lore_api_key}"})
            return _texts_from_lore(data)[:top_k]
        except Exception:
            return []

    def _mos(self, query: str, top_k: int) -> list[str]:
        try:
            url = self.cfg.mos_url.rstrip("/") + "/product/search"
            data = _post(url, {"query": query, "user_id": "default", "top_k": top_k})
            return _texts_from_mos(data)[:top_k]
        except Exception:
            return []
