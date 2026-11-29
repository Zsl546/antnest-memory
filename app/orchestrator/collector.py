"""网络采集：白名单 / robots / 指数退避抓取（纯加法，urllib 标准库）。

确定性边界（白名单/robots/限速/重试）用规则；内容是否入库的语义判断交 judge。
所有网络 I/O 可注入 opener/fetcher，便于离线自检且不影响生产路径。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：网络采集：白名单 / robots / 指数退避抓取（纯加法，urllib 标准库）。 确定性边界（白名单/robots/限速/重试）用规则；内容是否入库的语义判断交 judge。 所有网络 I/O 可注入 opener/fetcher，便于离线自检且不影响生产路径。
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 6 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import os
import time
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlparse

DEFAULT_UA = "neuro-brain-collector/1.0"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `FetchResult`。
# 目的：定义 `FetchResult` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class FetchResult:
    url: str
    status: int
    html: str
    etag: str | None
    last_modified: str | None
    fetched_at: float
    error: str | None


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_load_whitelist`。
# 目的：封装内部步骤 `_load_whitelist`，限制实现细节的可见范围
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `os.path.join`、`os.path.dirname`、`os.path.abspath`、`open`、`yaml.safe_load`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：异常处理或降级；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _load_whitelist() -> dict:
    try:
        import yaml
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "config", "whitelist.yaml")
        with open(path, encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except Exception:
        return {}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check_allowlist`。
# 目的：白名单精确 host + 受控 path_prefix；denied_path_patterns 优先级更高（纵深禁止）。
# 输入：`url`（str）、`whitelist`（dict）。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `urlparse`、`(p.hostname or '').lower`、`whitelist.get`、`str`、`str(rule.get('host', '')).lower`、`rule.get`、`path.startswith`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_robots_allows`。
# 目的：解析 robots.txt：仅应用 User-agent=本采集器 或 * 的 Disallow 组。
# 输入：`robots_txt`（str）、`path`（str）、`user_agent`（str），默认 `DEFAULT_UA`。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `user_agent.lower`、`(robots_txt or '').splitlines`、`raw.split('#', 1)[0].strip`、`raw.split`、`x.strip`、`line.split`、`key.lower`、`applicable_agents.append` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check_robots`。
# 目的：抓取并解析 robots.txt；抓不到按惯例放行（技术层约束，非法律授权）。
# 输入：`url`（str）、`timeout`（float），默认 `8.0`、关键字参数 `opener`，默认 `None`、关键字参数 `respect`（bool | None），默认 `None`。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `urlparse`、`op`、`urllib.request.Request`、`resp.read`、`getattr`、`callable`、`close`、`_robots_allows` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `fetch`。
# 目的：urllib 抓取；指数退避 backoff_base×2^i（默认 5s/10s/20s）。 注入 opener/sleep_fn 可在离线环境真实测试重试与退避，不依赖外网。
# 输入：`url`（str）、关键字参数 `timeout`（float），默认 `8.0`、关键字参数 `max_retries`（int），默认 `3`、关键字参数 `opener`，默认 `None`、关键字参数 `backoff_base`（float），默认 `5.0`、关键字参数 `sleep_fn`，默认 `None`、关键字参数 `user_agent`（str | None），默认 `None`。
# 输出：返回类型声明为 `FetchResult`。
# 副作用：函数体直接调用 `_load_whitelist().get`、`_load_whitelist`、`urllib.request.Request`、`range`、`max`、`op`、`resp.read`、`isinstance` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `run_once`。
# 目的：采集流水线入口（单步）：白名单校验 → 抓取；清洗/暂存/判定由上层串联。
# 输入：`seeds`（list[str]）、关键字参数 `whitelist`（dict | None），默认 `None`、关键字参数 `fetcher`，默认 `None`、关键字参数 `timeout`（float），默认 `8.0`。
# 输出：返回类型声明为 `list[dict]`。
# 副作用：函数体直接调用 `_load_whitelist`、`check_allowlist`、`out.append`、`ft`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
