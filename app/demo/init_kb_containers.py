"""初始化知识库物理常驻容器（幂等，可重复执行）。

用 LocalFSBackend(root=<项目内常驻根目录>) 落一条真实种子节点。
如实标注：种子是占位元数据；workbuddy 样例页需登录，本环境未抓全文。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：初始化知识库物理常驻容器（幂等，可重复执行）。 用 LocalFSBackend(root=<项目内常驻根目录>) 落一条真实种子节点。 如实标注：种子是占位元数据；workbuddy 样例页需登录，本环境未抓全文。
# 主要实现逻辑：先加载依赖与符号，定义 2 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from orchestrator import kb_container                              # noqa: E402
from orchestrator.library_bridge import LocalFSBackend, _safe_name  # noqa: E402

PROJECTS_YAML = PROJECT_ROOT / "config" / "projects.yaml"
SEED_MARK = "种子占位元数据（非联网全文）"
SEED_NOTE = ("workbuddy 样例页需登录，本环境未抓取全文；"
             "本节点仅登记来源 URL / 标题 / 抓取时间 / 来源标记，属占位元数据。")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `load_projects_cfg`。
# 目的：读取外部配置或数据并转换为程序内部结构
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `open`、`yaml.safe_load`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：上下文资源管理；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def load_projects_cfg() -> dict:
    import yaml
    with open(PROJECTS_YAML, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `load_projects_cfg`、`kb_container.ensure_kb_root`、`kb_container.init_kb_containers`、`LocalFSBackend`、`str`、`cfg.get`、`kb_container.project_folder`、`proj.get` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后循环处理，然后调用或断言，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    cfg = load_projects_cfg()
    root = kb_container.ensure_kb_root()
    summary = kb_container.init_kb_containers(cfg)
    backend = LocalFSBackend(root=str(root))
    written: list[dict] = []

    for proj in cfg.get("projects") or []:
        slug = kb_container.project_folder(str(proj.get("slug") or ""))
        if not slug:
            continue
        title = str(proj.get("title") or slug)
        subs = proj.get("subfolders") or {}
        raw_name = str(subs.get("raw") or kb_container.SUBFOLDER_DEFAULTS["raw"])
        for url in proj.get("source_seeds") or []:
            content = (f"[{SEED_MARK}] {title} | 来源: {url} | "
                       f"来源标记: source_seed | {SEED_NOTE}")
            node_id = backend._node_id("clip|" + url + "|" + slug)
            flat = root / _safe_name(slug) / (node_id + ".node.json")
            # 幂等：沿用已有时间戳，使重复执行文件内容字节级稳定
            old: dict = {}
            if flat.exists():
                try:
                    old = json.loads(flat.read_text(encoding="utf-8"))
                except Exception:
                    old = {}
            res = backend.clip(url, parent_node_id=slug, content=content)
            if not res.ok:
                print(f"[WARN] clip 失败: {url} -> {res.error}")
                continue
            now = datetime.now(timezone.utc).isoformat()
            seed = json.loads(flat.read_text(encoding="utf-8"))
            seed.update({
                "created_at": old.get("created_at", seed.get("created_at", now)),
                "title": title,
                "captured_at": old.get("captured_at", now),
                "source_mark": "source_seed",
                "subfolder": raw_name,
                "is_seed": True,
                "full_text_fetched": False,
                "seed_note": SEED_NOTE,
            })
            blob = json.dumps(seed, ensure_ascii=False, sort_keys=True, indent=2)
            flat.write_text(blob, encoding="utf-8")
            # 层级归位副本：真实落在 根/项目/原始剪藏/ 下，同一节点标识
            tier = (root / kb_container.ROOT_FOLDER / slug / raw_name
                    / (node_id + ".node.json"))
            tier.parent.mkdir(parents=True, exist_ok=True)
            tier.write_text(blob, encoding="utf-8")
            written.append({"node_id": node_id, "parent": slug,
                            "flat": str(flat), "tier": str(tier),
                            "is_seed": True, "full_text_fetched": False})

    print(json.dumps({"kb_root": str(root), "in_project": summary["in_project"],
                      "dirs": len(summary["dirs"]), "seeds": written},
                     ensure_ascii=False, indent=2))
    return 0 if written else 2


if __name__ == "__main__":
    raise SystemExit(main())
