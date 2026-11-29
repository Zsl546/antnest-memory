"""知识库独立管理者配置（纯加法）。

默认值锁定用户 2026-11-22 拍板的三条概念边界：
  - 精简提炼 = 独立功能：入库后自动提炼（默认开）+ 随时手动调用；生成摘要入提炼区，
    原节点保持 active 仍在主检索里。
  - 90 天未访问 → **纯归档待审**：state=compressed + pending_review，退出主检索；
    **不生成摘要**（若此前已 distill 则关联引用其 summary_node_id）。
  - 120 天未访问 → delete_candidate（删除候选），**必须人终审**才删除，默认只标记可恢复

默认全关自动调度：本模块只提供参数，不注册任何 cron / 后台线程。
语义判断不在此处裁决——这里只做声明式配置解析（确定性操作）。

读 config/kb_manager.yaml（新增文件）；文件缺失/格式错误 → 返回安全默认值。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：知识库独立管理者配置（纯加法）。 默认值锁定用户 2026-11-22 拍板的三条概念边界： - 精简提炼 = 独立功能：入库后自动提炼（默认开）+ 随时手动调用；生成摘要入提炼区， 原节点保持 active 仍在主检索里。 - 90 天未访问 → **纯归档待审**：state=compressed + pending_review，退出主检索； **不生成摘要**（若此前已 distill 则关联引用其 summary_node_id）。 - 120 天未访问 → del
# 主要实现逻辑：先加载依赖与符号，定义 1 个类，定义 1 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field

_DEFAULT_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "config", "kb_manager.yaml")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `KBManagerConfig`。
# 目的：定义 `KBManagerConfig` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `asdict`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class KBManagerConfig:
    # TTL 阈值（天）
    compress_after_days: float = 90.0     # 未访问 ≥90d → 自动压缩（后审抽检）
    delete_after_days: float = 120.0      # 未访问 ≥120d → delete_candidate（人终审）
    delete_erase_text: bool = False       # 默认 false：删除仅标记可恢复，正文保留

    # 精简提炼（独立功能，与 TTL 解耦）
    auto_distill_enabled: bool = True     # 默认开：入库后自动批量提炼（CLI --tick 接线）
    distill_batch_limit: int = 20         # 单次自动提炼上限（有界，防 token 爆炸）

    # 审计与调度
    audit_enabled: bool = True            # compress/delete/reject 写 JSONL 审计
    auto_schedule_enabled: bool = False   # 默认 false：不注册任何自动调度
    compress_interval_seconds: float = 3600.0   # --forever 显式启动时：压缩每小时
    expire_interval_seconds: float = 86400.0    # --forever 显式启动时：过期每天

    # 结构（确定性目录命名，非内容语义）
    distilled_subfolder: str = "提炼摘要"   # 摘要写入的子目录名
    audit_dir: str = "_kb_audit"            # 审计目录（非 .node.json 节点）
    audit_filename: str = "audit.jsonl"
    skip_global_curated: bool = True        # 全局精选层长期复用 → 跳过 TTL
    skip_summary_nodes: bool = True         # 摘要节点自身不再参与 TTL（防压缩链）

    # 摘要算法参数（仅抽取式降级用；无语义判断）
    extractive_max_sentences: int = 3
    extractive_max_chars: int = 240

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
# 类型：函数 `load_config`。
# 目的：读取配置；文件缺失/异常一律回退安全默认值（不影响现有行为）。
# 输入：`config_path`（str | None），默认 `None`。
# 输出：返回类型声明为 `KBManagerConfig`。
# 副作用：函数体直接调用 `KBManagerConfig`、`open`、`yaml.safe_load`、`d.items`、`hasattr`、`getattr`、`isinstance`、`setattr` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def load_config(config_path: str | None = None) -> KBManagerConfig:
    """读取配置；文件缺失/异常一律回退安全默认值（不影响现有行为）。"""
    cfg = KBManagerConfig()
    path = config_path or _DEFAULT_PATH
    try:
        import yaml
        with open(path, encoding="utf-8") as f:
            d = yaml.safe_load(f) or {}
        for key, value in d.items():
            if key == "version" or not hasattr(cfg, key):
                continue
            current = getattr(cfg, key)
            if isinstance(current, bool):
                setattr(cfg, key, str(value).strip().lower() in ("1", "true", "yes", "on"))
            elif isinstance(current, float):
                setattr(cfg, key, float(value))
            elif isinstance(current, int):
                setattr(cfg, key, int(value))
            else:
                setattr(cfg, key, str(value))
    except Exception:
        return KBManagerConfig()
    return cfg
