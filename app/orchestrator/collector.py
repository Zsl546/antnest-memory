"""网络采集：白名单 / robots / 指数退避抓取（纯加法，urllib 标准库）。

确定性边界（白名单/robots/限速/重试）用规则；内容是否入库的语义判断交 judge。
所有网络 I/O 可注入 opener/fetcher，便于离线自检且不影响生产路径。
"""
from __future__ import annotations

import os
import time
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlparse

DEFAULT_UA = "neuro-brain-collector/1.0"


@dataclass
class FetchResult:
    url: str
    status: int
    html: str
    etag: str | None
    last_modified: str | None
    fetched_at: float
    error: str | None


def _load_whitelist() -> dict:
    try:
        import yaml
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "config", "whitelist.yaml")
        with open(path, encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except Exception:
        return {}


def check_allowlist(url: str, whitelist: dict) -> bool:
    """白名单精确 host + 受控 path_prefix；denied_path_patterns 优先级更高（纵深禁止）。"""
    try:
        p = urlparse(url)
        host = (p.hostname or "").lower()
        path = p.path or "/"
        full = path + (("?" + p.query) if p.query else "")
        for pat in whitelist.get("denied_path_patterns", []) or []:
            if pat and str(pat) in full:
                return False
        for rule in whitelist.get("allowed", []) or []:
            if (host == str(rule.get("host", "")).lower()
                    and path.startswith(str(rule.get("path_prefix", "/")))):
                return True
        return False
    except Exception:
        return False


def _robots_allows(robots_txt: str, path: str, user_agent: str = DEFAULT_UA) -> bool:
    """解析 robots.txt：仅应用 User-agent=本采集器 或 * 的 Disallow 组。"""
    applicable_agents: list[str] = []
    disallows: list[str] = []
    ua = user_agent.lower()
    for raw in (robots_txt or "").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, val = [x.strip() for x in line.split(":", 1)]
        key_l = key.lower()
        if key_l == "user-agent":
            applicable_agents.append(val.lower())
        elif key_l in ("disallow", "allow"):
            if any(a == "*" or a in ua or ua in a for a in applicable_agents):
                if key_l == "disallow" and val:
                    disallows.append(val)
            applicable_agents = []
    for prefix in disallows:
        if path.startswith(prefix):
            return False
    return True


def check_robots(url: str, timeout: float = 8.0, *, opener=None,
                 respect: bool | None = None) -> bool:
    """抓取并解析 robots.txt；抓不到按惯例放行（技术层约束，非法律授权）。"""
    if respect is False:
        return True
    try:
        p = urlparse(url)
        robots_url = f"{p.scheme}://{p.netloc}/robots.txt"
        op = opener or urllib.request.urlopen
        resp = op(urllib.request.Request(robots_url, headers={"User-Agent": DEFAULT_UA}),
                  timeout=timeout)
        try:
            body = resp.read()
        finally:
            close = getattr(resp, "close", None)
            if callable(close):
                close()
        return _robots_allows(body.decode("utf-8", "replace"), p.path or "/")
    except Exception:
        return True  # 无法获取 robots.txt → 不阻断（降级链）


def fetch(url: str, *, timeout: float = 8.0, max_retries: int = 3,
          opener=None, backoff_base: float = 5.0,
          sleep_fn=None, user_agent: str | None = None) -> FetchResult:
    """urllib 抓取；指数退避 backoff_base×2^i（默认 5s/10s/20s）。
    注入 opener/sleep_fn 可在离线环境真实测试重试与退避，不依赖外网。"""
    op = opener or urllib.request.urlopen
    sleeper = sleep_fn or time.sleep
    ua = user_agent or (_load_whitelist().get("user_agent") or DEFAULT_UA)
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "text/html,*/*"})
    backoffs = [backoff_base * (2 ** i) for i in range(max(0, max_retries))]
    last_err: str | None = None
    for attempt in range(max_retries + 1):
        resp = None
        try:
            resp = op(req, timeout=timeout)
            body = resp.read()
            html = body.decode("utf-8", "replace") if isinstance(body, bytes) else str(body)
            status = getattr(resp, "status", None)
            if status is None:
                getcode = getattr(resp, "getcode", None)
                status = getcode() if callable(getcode) else 200
            etag = last_modified = None
            headers = getattr(resp, "headers", None)
            get = getattr(headers, "get", None)
            if callable(get):
                etag = get("ETag")
                last_modified = get("Last-Modified")
            return FetchResult(url, int(status or 200), html, etag, last_modified,
                               time.time(), None)
        except Exception as e:
            last_err = str(e)[:200]
            if attempt < len(backoffs):
                sleeper(backoffs[attempt])
        finally:
            close = getattr(resp, "close", None) if resp is not None else None
            if callable(close):
                try:
                    close()
                except Exception:
                    pass
    return FetchResult(url, 0, "", None, None, time.time(), last_err)


def run_once(seeds: list[str], *, whitelist: dict | None = None,
             fetcher=None, timeout: float = 8.0) -> list[dict]:
    """采集流水线入口（单步）：白名单校验 → 抓取；清洗/暂存/判定由上层串联。"""
    wl = whitelist if whitelist is not None else _load_whitelist()
    ft = fetcher or fetch
    out: list[dict] = []
    for url in seeds or []:
        if not check_allowlist(url, wl):
            out.append({"url": url, "ok": False, "stage": "ALLOWLIST",
                        "error": "不在白名单或命中禁止路径"})
            continue
        fr = ft(url, timeout=timeout)
        out.append({"url": url, "stage": "FETCH",
                    "ok": (fr.error is None and fr.status < 400),
                    "status": fr.status, "html": fr.html, "error": fr.error})
    return out
