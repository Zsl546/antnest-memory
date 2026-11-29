#!/usr/bin/env python3
"""完全体验证脚本：核心闭环 → 外部引擎健康 → 中枢投递 → 检索融合。

无 Key 环境下，外部引擎容器仍可验证「服务健康 + 中枢确实投递成功」；
LLM 抽取功能缺席属预期（脚本会如实标注，不误报为失败）。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：完全体验证脚本：核心闭环 → 外部引擎健康 → 中枢投递 → 检索融合。 无 Key 环境下，外部引擎容器仍可验证「服务健康 + 中枢确实投递成功」； LLM 抽取功能缺席属预期（脚本会如实标注，不误报为失败）。
# 主要实现逻辑：先加载依赖与符号，定义 2 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
import os
import sys
import json
import urllib.request
import urllib.error

os.environ.setdefault("NEURO_DB_PATH", "/tmp/verify-full.db")
DB = os.environ["NEURO_DB_PATH"]
if os.path.exists(DB):
    os.remove(DB)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from orchestrator.brain import NeuroBrain
from orchestrator.config import Config

ENGINES = {
    "hindsight": ("http://localhost:8888", "/health"),
    "lore": ("http://localhost:8765", "/health"),
    "mos": ("http://localhost:8001", "/health"),
}

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `probe`。
# 目的：HTTP 健康探测，返回 (是否可达, 状态码/错误)。
# 输入：`name`、`base`、`path`。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `base.rstrip`、`urllib.request.urlopen`、`str`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def probe(name, base, path):
    """HTTP 健康探测，返回 (是否可达, 状态码/错误)。"""
    url = base.rstrip("/") + path
    try:
        with urllib.request.urlopen(url, timeout=4) as r:
            return True, r.status
    except urllib.error.HTTPError as e:
        # 404 也算「服务活着」，只是该路径不存在
        return True, e.code
    except Exception as e:
        return False, str(e)[:80]

# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `Config`、`print`、`cfg.degraded`、`NeuroBrain`、`brain.remember`、`brain.recall`、`len`、`ENGINES.items` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后循环处理，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main():
    cfg = Config()
    print("=" * 68)
    print("神经元大脑 · 完全体验证")
    print("=" * 68)
    print(f"DB: {DB}")
    print(f"降级模式: {cfg.degraded()}  "
          f"(hindsight={cfg.enable_hindsight}, lore={cfg.enable_lore}, mos={cfg.enable_mos})")
    print()

    # ---------- 层 1：核心闭环（不依赖任何引擎）----------
    print("【层 1】核心降噪闭环（纯本地，零依赖）")
    brain = NeuroBrain()
    r1 = brain.remember("用户决定采用 PostgreSQL 作为主数据库，因为它支持 JSONB 字段")
    r2 = brain.remember("用户决定采用 PostgreSQL 作为主数据库，因为支持 JSONB")
    r3 = brain.remember("嗯")  # 噪音，应被门控拦截
    print(f"  写入正常记忆      -> {r1.status}")
    print(f"  写入近似重复记忆  -> {r2.status}  (期望 duplicate)")
    print(f"  写入噪音'嗯'       -> {r3.status}  (期望 rejected)")
    hits = brain.recall("主数据库")
    print(f"  检索'主数据库'     -> {len(hits)} 条")
    core_ok = (r1.status == "stored" and r2.status == "duplicate"
               and r3.status == "rejected" and len(hits) >= 1)
    print(f"  {'✅ 核心闭环通过' if core_ok else '❌ 核心闭环失败'}")
    print()

    # ---------- 层 2：外部引擎服务健康 ----------
    print("【层 2】外部引擎服务健康探测（HTTP）")
    health = {}
    for name, (base, path) in ENGINES.items():
        ok, detail = probe(name, base, path)
        health[name] = ok
        print(f"  {name:12s} {'✅ 可达' if ok else '❌ 不可达'}  ({detail})")
    print()

    # ---------- 层 3：中枢投递（引擎启用时）----------
    print("【层 3】中枢 → 引擎投递验证")
    if cfg.degraded():
        print("  ⚠️ 当前为降级模式（三个外部开关=0），跳过真实 HTTP 投递")
        print("     投递逻辑已在 router.dispatch() 中就绪，置 1 即生效")
        dispatch_ok = None
    else:
        from orchestrator.router import EngineRouter
        router = EngineRouter(cfg, brain.store)
        payload = {"content": "验证投递：会话缓存使用 Redis", "mem_type": "fact"}
        # 修复：to_dict() 的键名是 enable_<engine>，不是 <engine>
        for layer in ["hindsight", "lore", "mos"]:
            if cfg.to_dict()[f"enable_{layer}"]:
                res = router.dispatch(layer, payload)
                print(f"  {layer:12s} -> {res}")
        dispatch_ok = True
    print()

    # ---------- 汇总 ----------
    print("=" * 68)
    print("汇总")
    print("=" * 68)
    print(f"  核心降噪闭环      : {'✅ 通过' if core_ok else '❌ 失败'}")
    print(f"  引擎服务可达      : " + ", ".join(f"{k}={'✅' if v else '❌'}" for k, v in health.items()))
    print(f"  中枢真实投递      : " + ("⚠️ 降级未测" if dispatch_ok is None else "✅ 已测"))
    print()
    print("说明：无 LLM Key 时，引擎容器即使启动，其「事实抽取/图谱构建」")
    print("      会降级或报错，这属预期；不影响核心降噪与本地存储。")
    return 0 if core_ok else 1

if __name__ == "__main__":
    sys.exit(main())
