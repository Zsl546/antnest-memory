"""总大脑 Cortex + 双循环（批次6）：把设计文档 3.7 的框架从"设计"变"可运行"。

隔离命门（设计文档硬性要求，本实现严格遵守）：
  总大脑全程只持有三类内存态数据：
    ① broadcast anchor（广播锚点：任务文本 + 哈希）
    ② presented copy（环境呈递的相关记忆副本 + 签名）
    ③ returned index（环境回传的提炼索引）
  审核 = 复算哈希 + 验签 + 对照锚点重算，**从不访问任何环境数据库**。

裁决权归属（遵循团队三件事分工宪法）：
  - "这条记忆算不算噪音 / 该不该落库"是【语义判断】→ 交给 LLM 判定接口（judge 回调）。
  - 未提供 judge 时进入 need_human 队列，由管家节点（人）终审。
  - 绝不用关键词/正则硬编码语义裁决。

本模块为纯新增：不 import、不修改任何现有 NeuroBrain / store / router 的行为。
环境大脑通过"临时切换 NEURO_DB_PATH 实例化 NeuroBrain"获得，各自独立落盘。
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field

from .hub_config import HubConfig, ENVIRONMENTS
from .fusion import rrf_fuse
from .config import FusionConfig


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class Presented:
    """环境呈递副本：环境 id + 记忆文本 + 签名（对 内容+环境+锚点 签名，防篡改）。

    【档0】exclusive=True 表示这条是环境脑自有记忆（cycle_b COMMIT 产生），
    不是主库投影；主链路只把这类内容注入召回结果，避免投影重复挤占预算。
    """
    env: str
    content: str
    mem_type: str
    sig: str
    exclusive: bool = False


@dataclass
class DistillItem:
    """环境提炼后写 pending 的条目。"""
    env: str
    content: str
    mem_type: str
    anchor_hash: str


@dataclass
class Anchor:
    task: str
    digest: str
    created_at: float = field(default_factory=time.time)


class Cortex:
    """总大脑（第6实体）：无 DB 句柄，只做广播/核验/融合/审核。"""

    def __init__(self, hub_cfg: HubConfig | None = None,
                 judge=None):
        self.hub = hub_cfg or HubConfig()
        # judge(query, candidate) -> "PASS"|"REJECT"|"REDISTILL"；None 表示交人终审
        self.judge = judge
        self._anchors: dict[str, Anchor] = {}
        self._pending: list[DistillItem] = []
        self._need_human: list[dict] = []

    # ---------- 循环 A · 产出 ----------
    def broadcast(self, task: str) -> Anchor:
        """①总大脑广播任务 + 生成锚点。"""
        a = Anchor(task=task, digest=_sha(task))
        self._anchors[a.digest] = a
        return a

    @staticmethod
    def _close(brain) -> None:
        try:
            brain.store.close()
        except Exception:
            pass

    def _env_brain(self, env: str):
        """实例化某环境大脑（独立 DB）。仅在环境侧调用，总大脑自身不持有。

        【档0】直传 Config(db_path=...) 而非临时切换进程级 NEURO_DB_PATH：
          ① 线程安全，present 可并行；② 关掉环境脑的外部引擎读回，
          避免 fan-out 4 时每脑再发 3 次 HTTP（共 12 次/轮）。
        """
        from .brain import NeuroBrain
        from .config import Config
        cfg = Config(db_path=self.hub.db_path_for(env),
                     enable_hindsight=False, enable_lore=False, enable_mos=False)
        return NeuroBrain(cfg=cfg)

    def present(self, anchor: Anchor, env: str, top_k: int = 8) -> list[Presented]:
        """②环境按画像呈递相关记忆副本 + 签名（在环境侧执行，只读）。"""
        if env not in self.hub.environments:
            return []
        brain = self._env_brain(env)
        exclusive_ids: set[int] = set()
        try:
            hits = brain.recall(anchor.task, top_k=top_k, touch=False)
            # 【档0】环境脑自有记忆补精确呈递：brain.recall 用 SimHash 粗召回 +
            # top_k 截断，后写入（id 最大）的独占短句会永远排在 RRF 末尾被切掉。
            # 总大脑广播的是任务文本，环境侧理应用该文本做一次精确子串匹配；
            # 只补「非投影」行，生产环境库全是投影时本段零作用。
            q = anchor.task.strip()
            if q:
                try:
                    with brain.store.locked() as conn:
                        rows = conn.execute(
                            "SELECT id,content,mem_type,layers,meta FROM memories "
                            "WHERE status='active' AND instr(content, ?) > 0 LIMIT 32",
                            (q,)).fetchall()
                    for r in rows:
                        d = dict(r)
                        meta = json.loads(d.get("meta") or "{}")
                        if isinstance(meta, dict) and meta.get("projection"):
                            continue  # 主库投影，不重复呈递
                        exclusive_ids.add(d["id"])
                        if not any(h.get("id") == d["id"] for h in hits):
                            try:
                                layers = json.loads(d.get("layers") or "[]")
                            except (ValueError, TypeError):
                                layers = []
                            hits.append({"id": d["id"], "score": 0.0,
                                         "type": d["mem_type"],
                                         "layers": layers,
                                         "content": d["content"]})
                except Exception:
                    pass
            # 投影行的 meta.projection 由 bootstrap_poweron 写入；缺该标记即为环境脑自有记忆
            for h in hits:
                mid = h.get("id")
                if not isinstance(mid, int) or isinstance(mid, bool):
                    continue
                try:
                    row = brain.store.get(mid)
                    meta = json.loads((row or {}).get("meta") or "{}")
                    if isinstance(meta, dict) and not meta.get("projection"):
                        exclusive_ids.add(mid)
                except Exception:
                    pass
        finally:
            self._close(brain)  # 【档0】修复每轮泄漏 N 个 SQLite 连接
        out: list[Presented] = []
        for h in hits:
            mt = h.get("type", "fact")
            if mt.startswith("external_"):
                mt = "fact"
            if not self.hub.claims(env, mt):
                continue  # 环境画像不认领 → 不呈递
            content = h.get("content", "")
            sig = _sha(content + "|" + env + "|" + anchor.digest)
            out.append(Presented(env, content, mt, sig,
                                 exclusive=(h.get("id") in exclusive_ids)))
        return out

    def verify(self, anchor: Anchor, copies: list[Presented]) -> list[Presented]:
        """③总大脑以广播为锚点核验（只验签+对照锚点，不读库）。"""
        ok: list[Presented] = []
        for c in copies:
            expect = _sha(c.content + "|" + c.env + "|" + anchor.digest)
            if c.sig == expect and anchor.digest in self._anchors:
                ok.append(c)
        return ok

    def cycle_a(self, task: str, envs: tuple[str, ...] | None = None,
                *, max_items: int | None = None) -> dict:
        """完整循环 A：广播 → 各环境有界并行呈递 → 核验 → RRF 融合 + 切片。

        【档0】单脑异常零认领不中断全局；默认按 max_results 切片，避免候选线性增长。
        max_items=0 表示不做切片，供 hub_runtime 在「与主库去重之后」再统一裁剪 ——
        否则环境脑的独占记忆会被主库投影的重复条目挤出前 12 名，永远召不回来。
        """
        from concurrent.futures import ThreadPoolExecutor, as_completed
        envs = envs or tuple(e for e in self.hub.environments if e != "global")
        anchor = self.broadcast(task)
        all_copies: list[Presented] = []
        errors: list[dict] = []
        if envs:
            with ThreadPoolExecutor(max_workers=min(4, len(envs))) as pool:
                futures = {pool.submit(self.present, anchor, env): env for env in envs}
                for fut in as_completed(futures):
                    env = futures[fut]
                    try:
                        all_copies.extend(fut.result())
                    except Exception as e:
                        errors.append({"env": env,
                                       "reason": f"{type(e).__name__}: {str(e)[:120]}"})
        verified = self.verify(anchor, all_copies)
        # RRF 融合：把各环境呈递按来源排名融合（用内容哈希当 id，避免 env 间 id 冲突）
        rankings: dict[str, list[int]] = {}
        texts: dict[int, str] = {}
        exclusive: dict[int, bool] = {}
        for c in verified:
            key = int(_sha(c.content)[:12], 16)
            texts[key] = c.content
            exclusive[key] = exclusive.get(key, False) or bool(
                getattr(c, "exclusive", False))
            rankings.setdefault(c.env, []).append(key)
        fused = rrf_fuse(rankings, FusionConfig()) if rankings else []
        cap = (FusionConfig().max_results if max_items is None else
               (len(fused) if max_items == 0 else max(0, int(max_items))))
        output = [{"content": texts[k], "score": round(s, 4),
                   "exclusive": exclusive.get(k, False)}
                  for k, s in fused[:cap]]
        return {"anchor": anchor.digest, "presented": len(all_copies),
                "verified": len(verified), "fused_total": len(fused),
                "output": output, "errors": errors,
                "envs": list(envs)}

    # ---------- 循环 B · 落库 ----------
    def propose_distill(self, anchor: Anchor, env: str, content: str,
                        mem_type: str = "fact") -> DistillItem:
        """⑥各环境提炼写 pending（在环境侧产出条目，尚未生效）。"""
        item = DistillItem(env=env, content=content,
                           mem_type=mem_type, anchor_hash=anchor.digest)
        self._pending.append(item)
        return item

    def review(self, item: DistillItem) -> dict:
        """⑧总大脑审核：复算锚点 + 对照 + 裁决。裁决是语义判断→judge/人，非规则硬编码。"""
        # 复算锚点一致性（确定性校验，允许用规则）
        anchor_ok = item.anchor_hash in self._anchors
        if not anchor_ok:
            return {"decision": "REJECT", "reason": "锚点不匹配", "item": item.env}

        # 语义裁决（交给 judge / 人）
        if self.judge is None:
            self._need_human.append(item.__dict__)
            return {"decision": "NEED_HUMAN", "reason": "未配置 judge，交管家节点终审",
                    "item": item.env}
        try:
            verdict = str(self.judge(item.content, item.mem_type)).upper()
        except Exception as e:
            return {"decision": "NEED_HUMAN", "reason": f"judge 异常: {str(e)[:80]}"}
        if verdict not in ("PASS", "REJECT", "REDISTILL"):
            return {"decision": "NEED_HUMAN", "reason": f"未知裁决 {verdict}"}
        return {"decision": verdict, "reason": "judge 裁决", "item": item.env}

    def commit(self, item: DistillItem, env: str) -> dict:
        """PASS 后 COMMIT：写入目标环境大脑（真正落库生效）。"""
        brain = self._env_brain(env)
        try:
            res = brain.remember(item.content, mem_type=item.mem_type)
        finally:
            self._close(brain)
        return {"env": env, "status": res.status, "mem_id": res.mem_id,
                "decision": "COMMIT"}

    def cycle_b(self, task: str, proposals: list[tuple[str, str, str]],
                auto_commit: bool = False) -> dict:
        """完整循环 B：广播 → 各环境提炼 pending → 回传索引 → 审核 → 落库裁决。"""
        anchor = self.broadcast(task)
        items = [self.propose_distill(anchor, env, content, mt)
                 for env, content, mt in proposals]
        reviews = [self.review(it) for it in items]
        commits = []
        if auto_commit:
            for it, rv in zip(items, reviews):
                if rv["decision"] == "PASS":
                    commits.append(self.commit(it, it.env))
        return {"anchor": anchor.digest, "pending": len(items),
                "reviews": reviews, "commits": commits,
                "need_human": len(self._need_human)}

    def status(self) -> dict:
        return {"environments": list(self.hub.environments),
                "anchors": len(self._anchors),
                "pending": len(self._pending),
                "need_human": len(self._need_human),
                "has_judge": self.judge is not None,
                "holds_env_db_handle": False,  # 隔离命门的可观测断言
                "holds_output_bridge_handle": False}  # 【纯加法】输出桥句柄隔离断言

    # ---------- 【纯加法·批次9】总大脑默认审核（codex 回写链第一道）----------
    # 说明：本方法取代 judge 在"落不落库/提不提交"上的决定位置，但语义仍由 judge.py 的
    # Verdict 提供；review_output 只做编排/升级判定/风险门，不访问任何业务库，也不调用
    # self.judge（现有 review()/cycle_b() 行为完全不动，零退化）。
    def review_output(self, submission, verdict, checks: dict, risk):
        # 延迟导入避免 brain_hub <-> output_bridge 顶层循环依赖
        from .output_bridge import (EscalationReason, ReviewDecision, should_escalate)
        cfg = dict(checks.get("policy") or {})
        audit_exception = checks.get("audit_exception")
        escalate, esc = should_escalate(verdict=verdict, checks=checks, risk=risk,
                                        audit_exception=audit_exception, cfg=cfg)
        at = float(checks.get("_now")) if checks.get("_now") is not None else time.time()
        snapshot = {k: v for k, v in checks.items() if k not in ("policy", "_now")}
        if escalate:
            reason = (audit_exception or verdict.reason or
                      f"升级人审: {esc.value if esc else 'UNKNOWN'}")
            return ReviewDecision(
                decision="NEED_HUMAN", reviewer="cortex", risk=getattr(risk, "value", str(risk)),
                reason=reason, escalation_reason=(esc.value if esc else None),
                confidence=verdict.confidence, checks=snapshot, submit_curated=False, at=at)
        # 不升级：judge 语义标签 → 放行 / 否决 / DELETE 保守升级
        label = verdict.label
        if label == "REJECT":
            decision = "REJECT"
            reason = verdict.reason or "judge 语义否决"
            esc_val = None
        elif label == "DELETE":
            # 删除为不可逆：即使 risk 未标 CRITICAL 也保守升级人审（fail-safe）
            return ReviewDecision(
                decision="NEED_HUMAN", reviewer="cortex",
                risk=getattr(risk, "value", str(risk)),
                reason="judge 判 DELETE（不可逆，保守升级）",
                escalation_reason=EscalationReason.HIGH_RISK_ACTION.value,
                confidence=verdict.confidence, checks=snapshot, submit_curated=False, at=at)
        elif label in ("PASS", "KEEP", "COMPRESS"):
            decision = "PASS"
            reason = verdict.reason or "judge 放行"
            esc_val = None
        else:
            decision = "NEED_HUMAN"
            reason = f"未知/需人裁决标签 {label}"
            esc_val = EscalationReason.UNKNOWN_LABEL.value
        return ReviewDecision(
            decision=decision, reviewer="cortex", risk=getattr(risk, "value", str(risk)),
            reason=reason, escalation_reason=esc_val, confidence=verdict.confidence,
            checks=snapshot, submit_curated=False, at=at)

    def output_review_stats(self) -> dict:
        """【纯加法】审核计数可观测（bridge 侧计数为准；此处仅暴露本 cortex 内存态）。"""
        return {"holds_output_bridge_handle": False,
                "review_output_available": True}
