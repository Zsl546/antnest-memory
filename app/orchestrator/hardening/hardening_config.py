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
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：强化配置单一来源（设计 §0.4 / §3.3 / §3.4）。 加载 `config/hardening.yaml` 到 `HardeningConfig` dataclass；这是所有 13 项 阈值的唯一入口。`load_config()` 默认读取仓库内 config/hardening.yaml； 文件缺失/解析异常时回退到"全关/保守"的默认值，行为与今天逐字一致。 零污染约定： - `resolve_db_path(override)`：优先用显式注入路径，其次
# 主要实现逻辑：先加载依赖与符号，定义 16 个类，定义 5 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field, asdict, fields

# 仓库根：orchestrator/hardening/hardening_config.py -> ../../ 为项目根
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_CONFIG_PATH = os.path.join(_ROOT, "config", "hardening.yaml")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `PathsConfig`。
# 目的：定义 `PathsConfig` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class PathsConfig:
    db_path: str = ""
    log_path: str = ""


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `SnapshotConfigYaml`。
# 目的：定义 `SnapshotConfigYaml` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class SnapshotConfigYaml:
    enabled: bool = False
    replay_on_init: bool = True
    max_events: int = 100_000
    keep_events_after_compact: int = 20_000


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `TtlSelfHealConfigYaml`。
# 目的：定义 `TtlSelfHealConfigYaml` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class TtlSelfHealConfigYaml:
    enabled: bool = False
    catch_up_after_days: float = 1.0
    first_run_baseline: bool = True
    max_catch_up_per_start: int = 1


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `FingerprintIndexConfigYaml`。
# 目的：定义 `FingerprintIndexConfigYaml` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class FingerprintIndexConfigYaml:
    enabled: bool = False
    bands: int = 8
    strict_recall: bool = True
    max_token_postings: int = 200


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `OutboxGuardConfigYaml`。
# 目的：定义 `OutboxGuardConfigYaml` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class OutboxGuardConfigYaml:
    enabled: bool = False
    max_pending: int = 10_000
    max_age_days: float = 30.0
    max_attempts: int = 12
    retain_done_days: float = 7.0
    prune_batch: int = 500


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `ProvenanceGcConfigYaml`。
# 目的：定义 `ProvenanceGcConfigYaml` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class ProvenanceGcConfigYaml:
    enabled: bool = False
    dry_run: bool = True
    stale_after_days: float = 90.0
    batch_size: int = 500


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `FeedbackConfigYaml`。
# 目的：定义 `FeedbackConfigYaml` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class FeedbackConfigYaml:
    enabled: bool = False


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `StaleScanConfigYaml`。
# 目的：定义 `StaleScanConfigYaml` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class StaleScanConfigYaml:
    enabled: bool = False
    dry_run: bool = True
    stale_age_days: float = 180.0


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `DedupConfigYaml`。
# 目的：定义 `DedupConfigYaml` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class DedupConfigYaml:
    jaccard_threshold: float = 0.6
    hamming_threshold: int = 5
    adaptive_enabled: bool = False


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `FusionConfigYaml`。
# 目的：定义 `FusionConfigYaml` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class FusionConfigYaml:
    strategy: str = "rrf"
    freshness_weight: float = 0.3
    longtail_weight: float = 0.2
    feedback_weight: float = 0.4
    half_life_days: float = 30.0


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `ReviewQueueConfigYaml`。
# 目的：定义 `ReviewQueueConfigYaml` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class ReviewQueueConfigYaml:
    enabled: bool = False
    max_pending: int = 5_000
    max_age_days: float = 30.0


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `JudgeAuditConfigYaml`。
# 目的：定义 `JudgeAuditConfigYaml` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class JudgeAuditConfigYaml:
    enabled: bool = False
    model_id: str = ""
    model_source: str = "config"


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `IngestSplitConfigYaml`。
# 目的：定义 `IngestSplitConfigYaml` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class IngestSplitConfigYaml:
    enabled: bool = False
    clause_split_chars: int = 1200


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `ContainerConfigYaml`。
# 目的：定义 `ContainerConfigYaml` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `field`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class ContainerConfigYaml:
    readiness_log: str = ""
    container_allowlist: list = field(default_factory=list)
    require_apply_flag: bool = True


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `DaemonConfigYaml`。
# 目的：定义 `DaemonConfigYaml` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class DaemonConfigYaml:
    interval_seconds: int = 3600


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `HardeningConfig`。
# 目的：全关/保守默认；未开启时系统行为与今天逐字一致。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `field`、`asdict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `to_dict`。
    # 目的：实现 `to_dict` 对应的单一职责，供模块内或外部调用
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `asdict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def to_dict(self) -> dict:
        return asdict(self)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_coerce`。
# 目的：按 dataclass 字段类型把 dict 转成实例；只接受已知键并做类型强制。
# 输入：`dataclass_type`、`data`（dict）。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `isinstance`、`dataclass_type`、`fields`、`data.items`、`known.get`、`type`、`bool`、`val.strip().lower` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_apply_overrides`。
# 目的：支持嵌套 dict 与点号扁平键两种覆盖形式（如 {"fusion.strategy": "longtail"}）。
# 输入：`cfg`（HardeningConfig）、`overrides`（dict | None）。
# 输出：返回类型声明为 `HardeningConfig`。
# 副作用：函数体直接调用 `overrides.items`、`key.split`、`flat.setdefault`、`isinstance`、`flat.setdefault(key, {}).update`、`setattr`、`flat.items`、`hasattr` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `load_config`。
# 目的：加载配置；缺失/异常回退全关默认。path=None 用仓库默认路径。
# 输入：`path`（str | None），默认 `None`、`overrides`（dict | None），默认 `None`。
# 输出：返回类型声明为 `HardeningConfig`。
# 副作用：函数体直接调用 `HardeningConfig`、`os.path.exists`、`open`、`yaml.safe_load`、`isinstance`、`setattr`、`type(getattr(cfg, key))`、`type` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `resolve_db_path`。
# 目的：零污染：显式注入 > 配置；皆空返回空串（调用方必须自注入连接）。
# 输入：`override`（str | None），默认 `None`、`cfg`（HardeningConfig | None），默认 `None`。
# 输出：返回类型声明为 `str`。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：调用或断言，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def resolve_db_path(override: str | None = None, cfg: HardeningConfig | None = None) -> str:
    """零污染：显式注入 > 配置；皆空返回空串（调用方必须自注入连接）。"""
    if override:
        return override
    if cfg is not None and cfg.paths.db_path:
        return cfg.paths.db_path
    return ""


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `clock`。
# 目的：返回时钟函数对象；本模块不调用它。
# 输入：`override`，默认 `None`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `callable`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def clock(override=None):
    """返回时钟函数对象；本模块不调用它。"""
    return override if callable(override) else time.time
