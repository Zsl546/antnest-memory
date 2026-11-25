"""先查后答 · 审计器

扫描 Codex 会话记录（~/.codex/sessions/**/rollout-*.jsonl），逐轮检查：
这一轮任务在动手前，是否调过记忆检索（neuro_recall / neuro_get_guidance）。

只读，不改任何会话数据。

用法：
    python recall_audit.py              # 最近 3 天
    python recall_audit.py --days 7     # 指定天数
    python recall_audit.py --all        # 全部
    python recall_audit.py --verbose    # 打印违规轮次的任务摘要

退出码：0 全合规；1 存在违规；2 没有可审计的会话。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

SESSIONS_ROOT = Path.home() / ".codex" / "sessions"

# 视为"查过"的调用（MCP 工具名各版本前缀不同，用子串匹配）
RECALL_HINTS = ("neuro_recall", "neuro-brain", "neuro_brain", "neuro_get_guidance")

# 纯寒暄，不要求检索
CHITCHAT = ("在吗", "谢谢", "好的", "嗯嗯", "收到", "hi", "hello", "thanks")

# 系统注入的伪用户消息，不是真实任务
INJECTED_PREFIX = ("# AGENTS.md", "<INSTRUCTIONS>", "<environment_context>", "<user_instructions>")

# 这些工具本身属于"查"的范畴，不算动手
READONLY_TOOLS = ("exec_command", "shell", "read_file", "list_dir", "grep", "glob", "search")


def is_recall(name: str, raw: str) -> bool:
    low = (name or "").lower()
    if any(h in low for h in RECALL_HINTS):
        return True
    return any(h in raw.lower() for h in RECALL_HINTS)


def user_text(payload: dict) -> str:
    parts = []
    for item in payload.get("content") or []:
        if isinstance(item, dict) and item.get("type") in ("input_text", "text"):
            parts.append(item.get("text") or "")
    return "\n".join(parts).strip()


def audit_file(path: Path) -> dict:
    turns: list[dict] = []
    current: dict | None = None
    cwd = ""

    try:
        fh = path.open(encoding="utf-8")
    except OSError:
        return {"error": "unreadable"}

    with fh:
        for line in fh:
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue

            payload = obj.get("payload") or {}
            kind = obj.get("type")

            if kind == "session_meta":
                cwd = payload.get("cwd") or cwd
                continue

            if kind != "response_item":
                continue

            ptype = payload.get("type")

            if ptype == "message" and payload.get("role") == "user":
                text = user_text(payload)
                if text.lstrip().startswith(INJECTED_PREFIX):
                    continue
                current = {"task": text, "tools": [], "recall_at": [], "text": text}
                turns.append(current)
                continue

            if ptype in ("function_call", "custom_tool_call") and current is not None:
                name = payload.get("name") or ""
                raw = json.dumps(payload, ensure_ascii=False)
                is_rec = is_recall(name, raw)
                current["tools"].append(name)
                if is_rec:
                    current["recall_at"].append(len(current["tools"]) - 1)

    violations = []
    checked = 0
    for idx, t in enumerate(turns, 1):
        text = (t["task"] or "").strip()
        if not text or text.lower() in CHITCHAT or len(text) < 8:
            continue
        if text.lstrip().startswith(INJECTED_PREFIX):
            continue
        checked += 1
        if t["recall_at"]:
            continue
        # 整轮没有任何工具调用 = 纯回答，也算没查
        violations.append({
            "turn": idx,
            "task": text[:80].replace("\n", " "),
            "tools": t["tools"][:6],
        })

    return {
        "file": path.name,
        "cwd": cwd,
        "turns": len(turns),
        "checked": checked,
        "violations": violations,
    }


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    if not SESSIONS_ROOT.exists():
        print(f"未找到会话目录：{SESSIONS_ROOT}")
        return 2

    files = sorted(SESSIONS_ROOT.rglob("rollout-*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not args.all:
        cutoff = time.time() - args.days * 86400
        files = [f for f in files if f.stat().st_mtime >= cutoff]

    if not files:
        print("没有可审计的会话记录。")
        return 2

    total_checked = total_bad = 0
    bad_files = 0

    for f in files:
        r = audit_file(f)
        if r.get("error"):
            continue
        total_checked += r["checked"]
        total_bad += len(r["violations"])
        flag = "OK  " if not r["violations"] else "FAIL"
        if r["violations"]:
            bad_files += 1
        print(f"[{flag}] {r['file'][:52]:<52} 轮次 {r['turns']:>2}  待查 {r['checked']:>2}  违规 {len(r['violations']):>2}")
        if r["violations"] and args.verbose:
            for v in r["violations"]:
                print(f"        · 第{v['turn']}轮 {v['task']}")
                if v["tools"]:
                    print(f"          动手前工具：{', '.join(v['tools'])}")

    rate = (total_checked - total_bad) / total_checked * 100 if total_checked else 100.0
    print("-" * 78)
    print(f"合规率 {rate:.1f}%   待查轮次 {total_checked}   违规 {total_bad}   涉及会话 {bad_files}/{len(files)}")

    if total_bad:
        print("提示：违规说明该轮没有先检索记忆。全局规则见 ~/.codex/AGENTS.md 第 2.2 节。")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
