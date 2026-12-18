"""实时可视化监视器的独立验证入口。

# 语言与运行环境：Python 3.10+，先运行标准库单元测试，再执行一次当前机器的真实只读采样。
# 命名格式：函数使用 snake_case，常量使用 UPPER_SNAKE_CASE。
# 文件目的：在不修改蚁巢业务数据的前提下验证监控应用自身可用。
# 主要实现逻辑：加载测试目录执行 ``unittest``，成功后创建真实采集器并检查快照关键字段。
# 方案优势：验证既覆盖脱敏/只读边界，又确认当前部署路径、版本和实际遥测能形成有效快照。
"""

# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.10+ 标准库 ``unittest``，可在当前部署机器上直接运行。
# 命名格式：函数使用 snake_case，测试由 ``unittest`` 自动发现，常量使用 UPPER_SNAKE_CASE。
# 文件目的：为可视化监视器提供独立发布门，先跑隔离单元测试，再做一次真实只读现场冒烟校验。
# 主要实现逻辑：运行测试套件，成功后发现配置、采集快照并检查版本、字段、规模与只读标记。
# 方案优势：可在不触碰业务数据的情况下同时验证回归与当前部署；相比只看 HTTP 页面，更能发现路径发现和隐私边界退化。
# 输入与输出：输入为当前仓库与本机服务配置；输出为终端摘要与整数退出码；副作用仅限临时夹具和只读探测。
# --------------------

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from antnest_live.collector import TelemetryCollector
from antnest_live.config import discover_config


def run_live_smoke() -> dict[str, object]:
    """用当前机器配置生成一份真实快照并校验不可变契约。

    输入：无。
    输出：精炼摘要，便于命令行检查。
    副作用：执行一次只读端口、进程和文件元数据采样；不写业务数据。
    关键实现：若任何必填字段或版本不匹配则抛出异常，让验证进程返回非零退出码。
    """

    config = discover_config()
    expected_version = (config.repo_root / "VERSION").read_text(encoding="utf-8-sig").strip()
    if not expected_version or config.version != expected_version:
        raise AssertionError(f"版本发现异常：{config.version}")
    snapshot = TelemetryCollector(config).collect()
    required = {"schema", "health", "summary", "services", "processes", "storage", "nodes", "edges", "recent_events"}
    missing = sorted(required - set(snapshot))
    if missing:
        raise AssertionError(f"快照缺少字段：{missing}")
    if len(snapshot["nodes"]) < 20 or len(snapshot["edges"]) < 20:
        raise AssertionError("拓扑规模异常")
    if snapshot["monitor"]["read_only"] is not True:
        raise AssertionError("监视器必须保持只读标记")
    json.dumps(snapshot, ensure_ascii=False)
    return {
        "version": config.version,
        "runtime": str(config.runtime_root),
        "health": snapshot["health"]["label"],
        "services": f"{snapshot['summary']['services_healthy']}/{snapshot['summary']['services_total']} healthy",
        "leases": snapshot["summary"]["active_leases"],
        "nodes": len(snapshot["nodes"]),
        "edges": len(snapshot["edges"]),
        "events": len(snapshot["recent_events"]),
    }


def main() -> int:
    """运行全部单元测试和现场冒烟校验。

    输入：无。
    输出：成功返回 0，任何测试或断言失败返回非零。
    副作用：单元测试创建临时目录；现场校验执行只读采样。
    """

    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():
        return 1
    summary = run_live_smoke()
    print("\nANTNEST LIVE VERIFY PASS")
    for key, value in summary.items():
        print(f"  {key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
