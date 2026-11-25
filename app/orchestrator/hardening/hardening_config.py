"""强化配置单一来源（设计 §0.4 / §3.3 / §3.4）。

加载 `config/hardening.yaml` 到 `HardeningConfig` dataclass；这是所有 13 项
阈值的唯一入口。`load_config()` 默认读取仓库内 config/hardening.yaml；
文件缺失/解析异常时回退到"全关/保守"的默认值，行为与今天逐字一致。

零污染约定：
  - `resolve_db_path(override)`：优先用显式注入路径，其次用配置 paths.db_path；
    两者皆空则返回空串（表示"调用方必须自行注入连接"，本模块绝不默认写
    data/ 或 ~/.neuro-brain）。
  - `clock(override)`：返回注入时钟函数，缺省返回 time.time；本模块只提供
    函数对象，绝不自行调用时钟（写函数一律收 now_fn/at）。
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field, asdict, fields

# 仓库根：orchestrator/hardening/hardening_config.py -> ../../ 为项目根
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_CONFIG_PATH = os.path.join(_ROOT, "config", "hardening.yaml")


@dataclass
class PathsConfig:
    db_path: str = ""
    log_path: str = ""


@dataclass
class SnapshotConfigYaml:
    enabled: bool = False
    replay_on_init: bool = True
    max_events: int = 100_000
    keep_events_after_compact: int = 20_000


@dataclass
class TtlSelfHealConfigYaml:
    enabled: bool = False
    catch_up_after_days: float = 1.0
    first_run_baseline: bool = True
    max_catch_up_per_start: int = 1


@dataclass
class FingerprintIndexConfigYaml:
    enabled: bool = False
    bands: int = 8
    strict_recall: bool = True
    max_token_postings: int = 200


@dataclass
class OutboxGuardConfigYaml:
    enabled: bool = False
    max_pending: int = 10_000
    max_age_days: float = 30.0
    max_attempts: int = 12
    retain_done_days: float = 7.0
    prune_batch: int = 500


@dataclass
class ProvenanceGcConfigYaml:
    enabled: bool = False
    dry_run: bool = True
    stale_after_days: float = 90.0
    batch_size: int = 500


@dataclass
class FeedbackConfigYaml:
    enabled: bool = False


@dataclass
class StaleScanConfigYaml:
    enabled: bool = False
    dry_run: bool = True
    stale_age_days: float = 180.0


@dataclass
class DedupConfigYaml:
    jaccard_threshold: float = 0.6
    hamming_threshold: int = 5
    adaptive_enabled: bool = False


@dataclass
class FusionConfigYaml:
    strategy: str = "rrf"
    freshness_weight: float = 0.3
    longtail_weight: float = 0.2
    feedback_weight: float = 0.4
    half_life_days: float = 30.0


@dataclass
class ReviewQueueConfigYaml:
    enabled: bool = False
    max_pending: int = 5_000
    max_age_days: float = 30.0


@dataclass
class JudgeAuditConfigYaml:
    enabled: bool = False
    model_id: str = ""
    model_source: str = "config"


@dataclass
class IngestSplitConfigYaml:
    enabled: bool = False
    clause_split_chars: int = 1200


@dataclass
class ContainerConfigYaml:
    readiness_log: str = ""
    container_allowlist: list = field(default_factory=list)
    require_apply_flag: bool = True


@dataclass
class DaemonConfigYaml:
    interval_seconds: int = 3600


@dataclass
class HardeningConfig:
    """全关/保守默认；未开启时系统行为与今天逐字一致。"""
    version: int = 1
    enabled: bool = False
    paths: PathsConfig = field(default_factory=PathsConfig)
    snapshot: SnapshotConfigYaml = field(default_factory=SnapshotConfigYaml)
    ttl_selfheal: TtlSelfHealConfigYaml = field(default_factory=TtlSelfHealConfigYaml)
    fingerprint_index: FingerprintIndexConfigYaml = field(default_factory=FingerprintIndexConfigYaml)
    outbox_guard: OutboxGuardConfigYaml = field(default_factory=OutboxGuardConfigYaml)
    provenance_gc: ProvenanceGcConfigYaml = field(default_factory=ProvenanceGcConfigYaml)
    feedback: FeedbackConfigYaml = field(default_factory=FeedbackConfigYaml)
    stale_scan: StaleScanConfigYaml = field(default_factory=StaleScanConfigYaml)
    dedup: DedupConfigYaml = field(default_factory=DedupConfigYaml)
    fusion: FusionConfigYaml = field(default_factory=FusionConfigYaml)
    review_queue: ReviewQueueConfigYaml = field(default_factory=ReviewQueueConfigYaml)
    judge_audit: JudgeAuditConfigYaml = field(default_factory=JudgeAuditConfigYaml)
    ingest_split: IngestSplitConfigYaml = field(default_factory=IngestSplitConfigYaml)
    container: ContainerConfigYaml = field(default_factory=ContainerConfigYaml)
    daemon: DaemonConfigYaml = field(default_factory=DaemonConfigYaml)

    def to_dict(self) -> dict:
        return asdict(self)


def _coerce(dataclass_type, data: dict):
    """按 dataclass 字段类型把 dict 转成实例；只接受已知键并做类型强制。"""
    if not isinstance(data, dict):
        return dataclass_type()
    known = {f.name: f for f in fields(dataclass_type)}
    kwargs = {}
    for key, val in data.items():
        f = known.get(key)
        if f is None:
            continue  # 未知键忽略，防配置漂移
        default = f.default if f.default is not None else None
        if isinstance(val, type(default)) and not isinstance(val, bool):
            kwargs[key] = val
        elif isinstance(default, bool):
            kwargs[key] = bool(val) if not isinstance(val, str) else val.strip().lower() in ("1", "true", "yes", "on")
        elif isinstance(default, int):
            try:
                kwargs[key] = int(val)
            except (ValueError, TypeError):
                kwargs[key] = default
        elif isinstance(default, float):
            try:
                kwargs[key] = float(val)
            except (ValueError, TypeError):
                kwargs[key] = default
        elif isinstance(default, str):
            kwargs[key] = "" if val is None else str(val)
        elif isinstance(default, list):
            kwargs[key] = list(val) if isinstance(val, (list, tuple)) else []
        else:
            kwargs[key] = val
    return dataclass_type(**kwargs)


def _apply_overrides(cfg: HardeningConfig, overrides: dict | None) -> HardeningConfig:
    """支持嵌套 dict 与点号扁平键两种覆盖形式（如 {"fusion.strategy": "longtail"}）。"""
    if not overrides:
        return cfg
    flat: dict[str, dict] = {}
    for key, val in overrides.items():
        if "." in key:
            section, leaf = key.split(".", 1)
            flat.setdefault(section, {})[leaf] = val
        elif isinstance(val, dict):
            flat.setdefault(key, {}).update(val)
        else:
            setattr(cfg, key, val)
    for section, data in flat.items():
        if hasattr(cfg, section) and isinstance(data, dict):
            setattr(cfg, section, _coerce(type(getattr(cfg, section)), data))
    return cfg


def load_config(path: str | None = None, overrides: dict | None = None) -> HardeningConfig:
    """加载配置；缺失/异常回退全关默认。path=None 用仓库默认路径。"""
    cfg = HardeningConfig()  # 全关/保守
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
    # 顶层标量
    for key in ("version", "enabled"):
        if key in raw:
            setattr(cfg, key, type(getattr(cfg, key))(raw[key]))
    # 子段
    for f in fields(cfg):
        if f.name in ("version", "enabled"):
            continue
        if f.name in raw and isinstance(raw[f.name], dict):
            setattr(cfg, f.name, _coerce(type(getattr(cfg, f.name)), raw[f.name]))
    return _apply_overrides(cfg, overrides)


def resolve_db_path(override: str | None = None, cfg: HardeningConfig | None = None) -> str:
    """零污染：显式注入 > 配置；皆空返回空串（调用方必须自注入连接）。"""
    if override:
        return override
    if cfg is not None and cfg.paths.db_path:
        return cfg.paths.db_path
    return ""


def clock(override=None):
    """返回时钟函数对象；本模块不调用它。"""
    return override if callable(override) else time.time
