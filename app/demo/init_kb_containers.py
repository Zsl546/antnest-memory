"""初始化知识库物理常驻容器（幂等，可重复执行）。

用 LocalFSBackend(root=<项目内常驻根目录>) 落一条真实种子节点。
如实标注：种子是占位元数据；workbuddy 样例页需登录，本环境未抓全文。
"""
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


def load_projects_cfg() -> dict:
    import yaml
    with open(PROJECTS_YAML, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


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
