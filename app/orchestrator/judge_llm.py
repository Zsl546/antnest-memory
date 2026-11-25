"""真实 LLM 判定器适配器（纯加法；语义判断由 LLM 原生完成，本模块不做规则裁决）。

契约：JudgeFn = Callable[[str, str], str]，(stable_prefix, variable_tail) -> "PASS|0.9"。
  - stable_prefix 由 judge.build_prompt 生成，本模块字节级原样放进 system message；
    variable_tail 原样放进 user message。换片段只改尾部 → 前缀缓存不失效。
  - 标准库 urllib 调 OpenAI 兼容 chat completions（默认 DeepSeek）。
  - 无 DEEPSEEK_API_KEY → 构造即抛 ValueError（明确失败，不静默）；
    低置信度 / 超时 / 异常 / 输出无法解析 → NEED_HUMAN|0.0（安全降级，不崩溃）。
  - 正则仅用于解析模型输出的"标签|置信度"格式，绝不冒充语义判定。
  - 真实 DeepSeek 未测（本环境无 Key）；协议与降级链由本地 mock 端点验证。
"""
from __future__ import annotations

import json
import os
import re
import warnings

from .judge import JudgeFn

_LABELS = {"PASS", "REJECT", "KEEP", "COMPRESS", "DELETE", "NEED_HUMAN"}
_VERDICT_RE = re.compile(
    r"\b(PASS|REJECT|KEEP|COMPRESS|DELETE|NEED_HUMAN)\b\s*[|:：]\s*(0(?:\.\d+)?|1(?:\.0+)?)\b",
    re.IGNORECASE,
)


def _extract_verdict(content) -> tuple[str, float, str] | None:
    """只做输出格式解析（标签|置信度），不做任何内容语义判断。"""
    m = _VERDICT_RE.search(str(content or ""))
    if not m:
        return None
    label, raw_conf = m.group(1).upper(), m.group(2)
    conf = float(raw_conf)
    if label not in _LABELS or not (0.0 <= conf <= 1.0):
        return None
    return label, conf, raw_conf


def _endpoint(base_url: str) -> str:
    # 官方 DeepSeek 端点为 https://api.deepseek.com/chat/completions（无 /v1）。
    # 主理人 2026-11-22 联网核实官方 curl 示例后修正：默认不再拼 /v1。
    base = str(base_url or "").rstrip("/")
    if base.endswith("/chat/completions"):
        return base  # 已是完整端点，原样返回（兼容自定义）
    if base.endswith("/v1"):
        return base + "/chat/completions"  # 用户显式带 /v1 的 OpenAI 兼容端点
    return base + "/chat/completions"  # 官方默认：https://api.deepseek.com + /chat/completions


class LlmJudge:
    """真实 LLM 判定器；凭证只从环境变量读取，不落代码/配置。"""

    def __init__(self, *, api_key: str | None = None, model: str = "deepseek-flash",
                 base_url: str = "https://api.deepseek.com", timeout: float = 10.0,
                 max_tokens: int = 16, min_confidence: float = 0.6, opener=None):
        key = api_key if api_key is not None else os.getenv("DEEPSEEK_API_KEY")
        if not str(key or "").strip():
            raise ValueError(
                "LlmJudge 缺少 DEEPSEEK_API_KEY：请设置环境变量 DEEPSEEK_API_KEY；"
                "无 Key 请改用 HumanJudge（NEED_HUMAN），绝不静默调用。")
        self.api_key = str(key)
        self.model = model or "deepseek-flash"
        self.base_url = base_url or "https://api.deepseek.com"
        self.timeout = float(timeout)
        self.max_tokens = int(max_tokens)
        self.min_confidence = float(min_confidence)
        self.opener = opener  # 可注入 opener（mock 测试禁代理用）；生产 None = 标准 urllib
        self.last_error: str | None = None

    def __call__(self, stable_prefix: str, variable_tail: str) -> str:
        self.last_error = None
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": stable_prefix},   # 字节级原样，前缀稳定
                {"role": "user", "content": variable_tail},      # 可变部分只在尾部
            ],
            "temperature": 0,
            "max_tokens": self.max_tokens,
            "stream": False,
        }
        try:
            import urllib.request
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(
                _endpoint(self.base_url), data=body, method="POST",
                headers={"Content-Type": "application/json",
                         "Authorization": "Bearer " + self.api_key})
            op = self.opener or urllib.request.build_opener()
            with op.open(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
            obj = json.loads(raw)
            content = obj["choices"][0]["message"]["content"]
        except Exception as e:
            self.last_error = f"{type(e).__name__}: {str(e)[:120]}"
            return "NEED_HUMAN|0.0"

        verdict = _extract_verdict(content)
        if verdict is None:
            self.last_error = "LLM 输出无法解析为 标签|置信度"
            return "NEED_HUMAN|0.0"
        label, conf, raw_conf = verdict
        if conf < self.min_confidence:
            self.last_error = f"低置信度 {conf:.2f} < {self.min_confidence:.2f}"
            return "NEED_HUMAN|0.0"
        return f"{label}|{raw_conf}"


class HumanJudge:
    """无 Key / judge=none 的安全默认：一律转人工，绝不冒充语义裁决。"""

    def __call__(self, stable_prefix: str, variable_tail: str) -> str:
        return "NEED_HUMAN|0.0"


def _cfg_get(config, key: str, default):
    value = config.get(key, default) if isinstance(config, dict) else getattr(config, key, default)
    return default if value is None else value


def make_judge(config) -> JudgeFn:
    """按 extensions.yaml 的 judge 选择返回 LlmJudge / HumanJudge。
    judge=none → HumanJudge；judge=llm 无 Key → 明确 warning + HumanJudge（安全降级）。"""
    kind = str(_cfg_get(config, "judge", "none") or "none").lower()
    if kind in ("none", "human"):
        return HumanJudge()
    if kind != "llm":
        raise ValueError(f"未知 judge 选择: {kind}（仅 none|llm）")
    try:
        return LlmJudge(
            model=str(_cfg_get(config, "judge_model", "deepseek-flash")),
            base_url=str(_cfg_get(config, "judge_base_url", "https://api.deepseek.com")),
            timeout=float(_cfg_get(config, "judge_timeout", 10.0)),
            max_tokens=int(_cfg_get(config, "judge_max_tokens", 16)),
            min_confidence=float(_cfg_get(config, "judge_min_confidence", 0.6)),
        )
    except ValueError as e:
        warnings.warn(f"[judge] LLM 不可用（{e}），降级 HumanJudge", RuntimeWarning)
        return HumanJudge()
