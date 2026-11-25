"""守护配置单一来源（R1 设计 §3.5 / §4.2）。

加载 `config/guardian.yaml` 到 `GuardianConfig` dataclass；这是所有检测开关、
阈值、安全参数的唯一入口。R1 默认「激进全开」：所有检测/探活/锁探测/心跳
默认开、阈值调灵敏；但保留 §3.6 七条误报抑制防线（连续性/抑制窗口/白名单/
容量上限等均作为独立字段存在）。

零污染约定（镜像 hardening_config）：
  - `resolve_db_path(override)`：显式注入 > 配置；皆空返回空串（调用方必须
    自行注入连接），本模块绝不默认写 data/ 或 ~/.neuro-brain。
  - `clock(override)`：只返回时钟函数对象，本模块绝不自行调用时钟。

「未装守护 = 逐字不变」由惰性加载保证：不切换入口 → install() 不执行 →
mcp_server._guardian_hub 恒为 None → 本配置根本不会被读取（§2.5）。
本模块可被单独 import 做纯函数测试，import 期无任何副作用。
"""
from __future__ import annotations

import os
import time
from dataclasses import MISSING, dataclass, field, fields, asdict, is_dataclass

# 仓库根：orchestrator/guardian/guardian_config.py -> ../../.. 为项目根
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_CONFIG_PATH = os.path.join(_ROOT, "config", "guardian.yaml")


# ---------------- 子配置 dataclass（R1 激进默认值）----------------

@dataclass
class PathsConfig:
    db_path: str = ""            # 空=复用注入 conn；禁止默认写 data/ 或 ~/.neuro-brain


@dataclass
class ObserverCfg:
    enabled: bool = True
    sample_rate: float = 1.0
    max_call_log: int = 2000
    redact: bool = True


@dataclass
class ErrorCfg:
    enabled: bool = True
    suppress_window_s: int = 300
    max_message_chars: int = 160
    max_incidents: int = 500


@dataclass
class ActiveProbeCfg:
    enabled: bool = True         # R1：引擎主动探活开（只读 GET）
    timeout_ms: int = 1500


@dataclass
class HeartbeatCfg:
    enabled: bool = True         # R1：心跳开
    interval_s: int = 10
    miss_factor: float = 2.0


@dataclass
class BlockCfg:
    enabled: bool = True         # R1：整体开
    sample_interval_s: int = 10
    call_timeout_ms: int = 3000  # R1：5000 -> 3000
    consecutive: int = 2         # 保留连续性抑制
    lock_probe: bool = True      # R1：开
    lock_hold_s: int = 20        # R1：30 -> 20
    lock_consecutive: int = 2    # R1：3 -> 2
    outbox_max_pending: int = 60 # R1：100 -> 60
    outbox_stale_s: int = 180    # R1：300 -> 180
    review_backlog_max: int = 30 # R1：50 -> 30
    review_consecutive: int = 2  # 保留跨周期抑制
    active_probe: ActiveProbeCfg = field(default_factory=ActiveProbeCfg)
    heartbeat: HeartbeatCfg = field(default_factory=HeartbeatCfg)


@dataclass
class ToolRepeatCfg:             # L1
    enabled: bool = True
    window_s: int = 60
    threshold: int = 6           # R1：12 -> 6
    same_args_ratio: float = 0.5 # 保留最小样本抑制


@dataclass
class CountWindowCfg:            # L2 / L3 / L4 通用「窗口内计数」配置
    enabled: bool = True
    window_s: int = 300
    threshold: int = 2


@dataclass
class CallCycleCfg:              # L5
    enabled: bool = True
    seq_len: int = 6             # R1：8 -> 6
    min_repeats: int = 3         # 保留「连续样本」抑制（不降到 2）


@dataclass
class LoopCfg:
    enabled: bool = True         # R1：整体开
    tool_repeat: ToolRepeatCfg = field(default_factory=ToolRepeatCfg)
    redistill: CountWindowCfg = field(default_factory=lambda: CountWindowCfg(threshold=2))
    need_human: CountWindowCfg = field(default_factory=lambda: CountWindowCfg(threshold=2))
    duplicate_retry: CountWindowCfg = field(
        default_factory=lambda: CountWindowCfg(threshold=3))  # R1：5 -> 3
    call_cycle: CallCycleCfg = field(default_factory=CallCycleCfg)
    suppress_window_s: int = 600


@dataclass
class SecurityCfg:
    require_reason: bool = True
    confirm_ttl_s: int = 120


@dataclass
class WhitelistCfg:
    tools: list = field(default_factory=lambda: [
        "neuro_guard_status", "neuro_guard_incidents",
        "neuro_guard_action", "neuro_guard_config"])
    loop_exempt: list = field(default_factory=lambda: [
        "neuro_status", "neuro_recall"])


@dataclass
class GuardianConfig:
    """R1 激进全开默认；顶层 enabled=true 仅表示「守护入口启用后检测全开」。

    真正的惰性由「未装守护 → _guardian_hub=None → 埋点 fast-path 直返」保证，
    与本开关无关（§3.5 澄清）。
    """
    version: int = 1
    enabled: bool = True
    paths: PathsConfig = field(default_factory=PathsConfig)
    observer: ObserverCfg = field(default_factory=ObserverCfg)
    error: ErrorCfg = field(default_factory=ErrorCfg)
    block: BlockCfg = field(default_factory=BlockCfg)
    loop: LoopCfg = field(default_factory=LoopCfg)
    security: SecurityCfg = field(default_factory=SecurityCfg)
    whitelist: WhitelistCfg = field(default_factory=WhitelistCfg)

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------- 阈值安全边界（R1 §4.2，下限均 >= 安全值，绝不为 0）----------------

BOUNDS: dict[str, tuple] = {
    "loop.tool_repeat.threshold": (2, 1000),
    "loop.duplicate_retry.threshold": (2, 1000),
    "loop.redistill.threshold": (2, 100),
    "loop.need_human.threshold": (2, 100),
    "loop.call_cycle.seq_len": (4, 64),
    "loop.call_cycle.min_repeats": (2, 10),
    "block.call_timeout_ms": (500, 60000),
    "block.consecutive": (2, 20),
    "block.lock_consecutive": (2, 20),
    "block.review_consecutive": (2, 20),
    "block.lock_hold_s": (5, 300),
    "block.outbox_max_pending": (5, 10000),
    "block.outbox_stale_s": (30, 86400),
    "block.review_backlog_max": (5, 10000),
    "error.suppress_window_s": (30, 86400),
    "loop.suppress_window_s": (30, 86400),
    "observer.sample_rate": (0.01, 1.0),
}

# 二次确认可调整的「开关型」阈值键（布尔，无 bounds，走独立校验）
BOOL_KEYS: frozenset[str] = frozenset({
    "block.active_probe.enabled", "block.heartbeat.enabled",
    "observer.enabled", "error.enabled", "block.enabled", "loop.enabled",
    "block.lock_probe",
})


def get_by_path(cfg: GuardianConfig, dotted: str):
    """按点号路径读取生效配置值；不存在返回 None。"""
    obj = cfg
    for part in dotted.split("."):
        if not hasattr(obj, part):
            return None
        obj = getattr(obj, part)
    return obj


def set_by_path(cfg: GuardianConfig, dotted: str, value) -> bool:
    """按点号路径写入生效配置值（仅用于合法 set_threshold 的运行时覆盖）。"""
    parts = dotted.split(".")
    obj = cfg
    for part in parts[:-1]:
        if not hasattr(obj, part):
            return False
        obj = getattr(obj, part)
    if not hasattr(obj, parts[-1]):
        return False
    setattr(obj, parts[-1], value)
    return True


# ---------------- 配置加载 / 覆盖（镜像 hardening_config 范式）----------------

def _coerce_value(default, val):
    if isinstance(default, bool):
        if isinstance(val, bool):
            return val
        if isinstance(val, str):
            return val.strip().lower() in ("1", "true", "yes", "on")
        return bool(val)
    if isinstance(default, int) and not isinstance(default, bool):
        try:
            return int(val)
        except (ValueError, TypeError):
            return default
    if isinstance(default, float):
        try:
            return float(val)
        except (ValueError, TypeError):
            return default
    if isinstance(default, str):
        return "" if val is None else str(val)
    if isinstance(default, list):
        return list(val) if isinstance(val, (list, tuple)) else []
    return val


def _coerce(dc_type, data: dict):
    """按 dataclass 字段默认值类型把 dict 转成实例；支持嵌套 dataclass；未知键忽略。"""
    if not isinstance(data, dict):
        return dc_type()
    known = {f.name: f for f in fields(dc_type)}
    kwargs = {}
    for key, val in data.items():
        f = known.get(key)
        if f is None:
            continue  # 未知键忽略，防配置漂移
        # 嵌套 dataclass（由 default_factory 提供默认实例）
        if f.default_factory is not MISSING:
            default = f.default_factory()
            if is_dataclass(default) and isinstance(val, dict):
                kwargs[key] = _coerce(type(default), val)
                continue
            kwargs[key] = _coerce_value(default, val)
        elif f.default is not MISSING:
            kwargs[key] = _coerce_value(f.default, val)
        elif isinstance(val, dict):
            kwargs[key] = val
    return dc_type(**kwargs)


def _apply_overrides(cfg: GuardianConfig, overrides: dict | None) -> GuardianConfig:
    """支持嵌套 dict 与点号扁平键两种覆盖（如 {"loop.tool_repeat.threshold": 6}）。"""
    if not overrides:
        return cfg
    for key, val in overrides.items():
        if "." in key:
            # 运行时覆盖直接落到字段（调用方负责 bounds 校验；load 阶段信任调用方）
            set_by_path(cfg, key, val)
        elif isinstance(val, dict) and hasattr(cfg, key):
            cur = getattr(cfg, key)
            setattr(cfg, key, _coerce(type(cur), val))
        else:
            setattr(cfg, key, val)
    return cfg


def load_config(path: str | None = None, overrides: dict | None = None) -> GuardianConfig:
    """加载配置；文件缺失/解析异常时回退到 R1 激进默认 dataclass。path=None 用默认路径。"""
    cfg = GuardianConfig()  # R1 激进全开
    target = path if path is not None else DEFAULT_CONFIG_PATH
    raw: dict = {}
    try:
        if target and os.path.exists(target):
            import yaml
            with open(target, encoding="utf-8") as fh:
                raw = yaml.safe_load(fh) or {}
            if not isinstance(raw, dict):
                raw = {}
    except Exception:
        raw = {}
    for key in ("version", "enabled"):
        if key in raw:
            try:
                setattr(cfg, key, type(getattr(cfg, key))(raw[key]))
            except (ValueError, TypeError):
                pass
    for f in fields(cfg):
        if f.name in ("version", "enabled"):
            continue
        if f.name in raw and isinstance(raw[f.name], dict):
            cur = getattr(cfg, f.name)
            setattr(cfg, f.name, _coerce(type(cur), raw[f.name]))
    return _apply_overrides(cfg, overrides)


def resolve_db_path(override: str | None = None, cfg: GuardianConfig | None = None) -> str:
    """零污染：显式注入 > 配置；皆空返回空串（调用方必须自注入连接）。"""
    if override:
        return override
    if cfg is not None and cfg.paths.db_path:
        return cfg.paths.db_path
    return ""


def clock(override=None):
    """返回时钟函数对象；本模块不调用它。"""
    return override if callable(override) else time.time
