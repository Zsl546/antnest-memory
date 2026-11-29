"""知识库物理常驻容器验证（五条硬判据）。

① 常驻根目录存在且在项目内（非 /tmp）
② 目录结构齐全（根 / 项目 / 3 子目录 / 全局精选）
③ 种子 .node.json 真实落盘，search(targets=[项目]) 命中、[其它项目] 不命中
④ 重复执行 init 幂等（不产生重复节点）
⑤ 新进程（模拟进程删除/重启）解析同一路径且数据仍在
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：知识库物理常驻容器验证（五条硬判据）。 ① 常驻根目录存在且在项目内（非 /tmp） ② 目录结构齐全（根 / 项目 / 3 子目录 / 全局精选） ③ 种子 .node.json 真实落盘，search(targets=[项目]) 命中、[其它项目] 不命中 ④ 重复执行 init 幂等（不产生重复节点） ⑤ 新进程（模拟进程删除/重启）解析同一路径且数据仍在
# 主要实现逻辑：先加载依赖与符号，定义 3 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator import kb_container                              # noqa: E402
from orchestrator.library_bridge import LocalFSBackend, _safe_name  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `check`。
# 目的：检查给定对象或状态是否满足约束
# 输入：`name`（str）、`ok`（bool）、`detail`（str），默认 `''`。
# 输出：返回类型声明为 `None`。
# 副作用：函数体直接调用 `RESULTS.append`、`bool`、`print`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def check(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'} | {name}" + (f" | {detail}" if detail else ""))


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `load_cfg`。
# 目的：读取外部配置或数据并转换为程序内部结构
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `open`、`yaml.safe_load`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：上下文资源管理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def load_cfg() -> dict:
    import yaml
    with open(PROJECT_ROOT / "config" / "projects.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `load_cfg`、`kb_container.ensure_kb_root`、`LocalFSBackend`、`str`、`check`、`root.is_dir`、`rs.startswith`、`p.is_dir` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    cfg = load_cfg()
    root = kb_container.ensure_kb_root()
    backend = LocalFSBackend(root=str(root))
    slug = "api-microsaas-chrome"
    other = "__no_such_project__"
    query = "API微SaaS Chrome插件"
    rs = str(root)

    # ① 常驻根目录存在、在项目内、非 /tmp
    check("① 常驻根目录存在、在项目内、非 /tmp",
          root.is_dir() and rs.startswith(str(PROJECT_ROOT))
          and not rs.startswith("/tmp"), rs)

    # ② 目录结构齐全
    proj_base = root / kb_container.ROOT_FOLDER / slug
    required = [
        root / kb_container.ROOT_FOLDER,
        proj_base,
        proj_base / "原始剪藏",
        proj_base / "提炼摘要",
        proj_base / "溯源清单",
        root / kb_container.ROOT_FOLDER / kb_container.GLOBAL_CURATED_FOLDER,
    ]
    missing = [str(p) for p in required if not p.is_dir()]
    check("② 目录结构齐全（根/项目/3子目录/全局精选）", not missing,
          f"missing={missing}" if missing else f"{len(required)} 个目录均存在")

    # ③ 种子落盘 + 命中 + 隔离
    flat = root / _safe_name(slug)
    nodes = sorted(flat.glob("*.node.json")) if flat.is_dir() else []
    check("③a 种子 .node.json 真实落在 data/knowledge-base 内", len(nodes) >= 1,
          f"count={len(nodes)}")
    seed = json.loads(nodes[0].read_text(encoding="utf-8")) if nodes else {}
    check("③b 种子如实标注为占位元数据（非全文）",
          seed.get("is_seed") is True and seed.get("full_text_fetched") is False,
          f"is_seed={seed.get('is_seed')}, full_text_fetched={seed.get('full_text_fetched')}")
    hits = backend.search(query, targets=[slug])
    miss = backend.search(query, targets=[other])
    check("③c search(targets=[项目]) 命中", len(hits) >= 1,
          f"hits={len(hits)}, top={hits[0].get('node_id') if hits else None}")
    check("③d search(targets=[其它项目]) 不命中（隔离）", len(miss) == 0,
          f"miss_hits={len(miss)}")
    tier_seed = proj_base / "原始剪藏" / (seed.get("node_id", "") + ".node.json")
    check("③e 种子在层级「原始剪藏」目录有真实副本", tier_seed.is_file(),
          str(tier_seed))

    # ④ 幂等：重复执行 init 脚本，节点集合不变
    before = {p.name for p in flat.glob("*.node.json")}
    script = PROJECT_ROOT / "demo" / "init_kb_containers.py"
    proc = subprocess.run([sys.executable, str(script)], capture_output=True, text=True)
    after = {p.name for p in flat.glob("*.node.json")}
    check("④ 重复执行 init 幂等（节点集合不变）",
          proc.returncode == 0 and before == after and len(before) >= 1,
          f"before={sorted(before)}, after={sorted(after)}")

    # ⑤ 新进程（模拟进程删除/重启）：路径固定 + 数据可见
    code = (
        "import json,sys;"
        "sys.path.insert(0,%r);"
        "from orchestrator import kb_container;"
        "from orchestrator.library_bridge import LocalFSBackend;"
        "r=kb_container.ensure_kb_root();"
        "h=LocalFSBackend(root=str(r)).search(%r,targets=[%r]);"
        "print(json.dumps({'root':str(r),'hits':len(h)}))"
    ) % (str(PROJECT_ROOT), query, slug)
    p2 = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    try:
        info = json.loads(p2.stdout.strip().splitlines()[-1])
    except Exception:
        info = {"root": "", "hits": -1, "err": p2.stderr[-200:]}
    check("⑤ 新进程（模拟重启）解析同一常驻路径且数据仍在",
          info.get("root") == rs and info.get("hits", 0) >= 1,
          json.dumps(info, ensure_ascii=False))

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n=== KB 容器验证：{passed}/{len(RESULTS)} PASS ===")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
