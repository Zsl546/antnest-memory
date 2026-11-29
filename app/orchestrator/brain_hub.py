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
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：总大脑 Cortex + 双循环（批次6）：把设计文档 3.7 的框架从"设计"变"可运行"。 隔离命门（设计文档硬性要求，本实现严格遵守）： 总大脑全程只持有三类内存态数据： ① broadcast anchor（广播锚点：任务文本 + 哈希） ② presented copy（环境呈递的相关记忆副本 + 签名） ③ returned index（环境回传的提炼索引） 审核 = 复算哈希 + 验签 + 对照锚点重算，**从不访问任何环境数据库**。 裁决权归属（遵循团队三件
# 主要实现逻辑：先加载依赖与符号，定义 4 个类，定义 1 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field

from .hub_config import HubConfig, ENVIRONMENTS
from .fusion import rrf_fuse
from .config import FusionConfig


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_sha`。
# 目的：封装内部步骤 `_sha`，限制实现细节的可见范围
# 输入：`text`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `hashlib.sha256(text.encode('utf-8')).hexdigest`、`hashlib.sha256`、`text.encode`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `Presented`。
# 目的：环境呈递副本：环境 id + 记忆文本 + 签名（对 内容+环境+锚点 签名，防篡改）。 【档0】exclusive=True 表示这条是环境脑自有记忆（cycle_b COMMIT 产生）， 不是主库投影；主链路只把这类内容注入召回结果，避免投影重复挤占预算。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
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


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `DistillItem`。
# 目的：环境提炼后写 pending 的条目。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class DistillItem:
    """环境提炼后写 pending 的条目。"""
    env: str
    content: str
    mem_type: str
    anchor_hash: str


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `Anchor`。
# 目的：定义 `Anchor` 的数据结构、服务边界或对象行为
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `field`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
@dataclass
class Anchor:
    task: str
    digest: str
    created_at: float = field(default_factory=time.time)


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：类 `Cortex`。
# 目的：总大脑（第6实体）：无 DB 句柄，只做广播/核验/融合/审核。
# 输入：类定义本身无参数；实例化输入由构造方法声明。
# 输出：类的构造结果、状态和方法返回值由各成员方法定义。
# 副作用：函数体直接调用 `HubConfig`、`Anchor`、`_sha`、`brain.store.close`、`Config`、`self.hub.db_path_for`、`NeuroBrain`、`self._env_brain` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：集中定义类属性、方法和对象契约；关键分支和回退以函数体为准。
# 优势：用类集中相关状态与行为，避免多个松散函数重复传递同一组参数；同时保留明确对象边界，便于替换实现和隔离测试。
class Cortex:
    """总大脑（第6实体）：无 DB 句柄，只做广播/核验/融合/审核。"""

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `__init__`。
    # 目的：初始化对象依赖、内部状态和运行所需资源
    # 输入：实例自身、`hub_cfg`（HubConfig | None），默认 `None`、`judge`，默认 `None`。
    # 输出：通常返回 `None`，结果主要通过状态或副作用体现。
    # 副作用：函数体直接调用 `HubConfig`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备；关键分支和回退以函数体为准。
    # 优势：把依赖装配集中在初始化阶段，调用方无需重复构造内部对象；相比在每次方法调用时临时创建，生命周期更容易控制。
    def __init__(self, hub_cfg: HubConfig | None = None,
                 judge=None):
        self.hub = hub_cfg or HubConfig()
        # judge(query, candidate) -> "PASS"|"REJECT"|"REDISTILL"；None 表示交人终审
        self.judge = judge
        self._anchors: dict[str, Anchor] = {}
        self._pending: list[DistillItem] = []
        self._need_human: list[dict] = []

    # ---------- 循环 A · 产出 ----------
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `broadcast`。
    # 目的：①总大脑广播任务 + 生成锚点。
    # 输入：实例自身、`task`（str）。
    # 输出：返回类型声明为 `Anchor`。
    # 副作用：函数体直接调用 `Anchor`、`_sha`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def broadcast(self, task: str) -> Anchor:
        """①总大脑广播任务 + 生成锚点。"""
        a = Anchor(task=task, digest=_sha(task))
        self._anchors[a.digest] = a
        return a

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_close`。
    # 目的：封装内部步骤 `_close`，限制实现细节的可见范围
    # 输入：`brain`。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `brain.store.close`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
    @staticmethod
    def _close(brain) -> None:
        try:
            brain.store.close()
        except Exception:
            pass

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `_env_brain`。
    # 目的：实例化某环境大脑（独立 DB）。仅在环境侧调用，总大脑自身不持有。 【档0】直传 Config(db_path=...) 而非临时切换进程级 NEURO_DB_PATH： ① 线程安全，present 可并行；② 关掉环境脑的外部引擎读回， 避免 fan-out 4 时每脑再发 3 次 HTTP（共 12 次/轮）。
    # 输入：实例自身、`env`（str）。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `Config`、`self.hub.db_path_for`、`NeuroBrain`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `present`。
    # 目的：②环境按画像呈递相关记忆副本 + 签名（在环境侧执行，只读）。
    # 输入：实例自身、`anchor`（Anchor）、`env`（str）、`top_k`（int），默认 `8`。
    # 输出：返回类型声明为 `list[Presented]`。
    # 副作用：函数体直接调用 `self._env_brain`、`set`、`brain.recall`、`anchor.task.strip`、`brain.store.locked`、`conn.execute("SELECT id,content,mem_type,layers,meta FROM memories WHERE status='active' AND instr(content, ?) > 0 LIMIT 32", (q,)).fetchall`、`conn.execute`、`dict` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后条件分支，然后状态准备，然后异常处理或降级，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `verify`。
    # 目的：③总大脑以广播为锚点核验（只验签+对照锚点，不读库）。
    # 输入：实例自身、`anchor`（Anchor）、`copies`（list[Presented]）。
    # 输出：返回类型声明为 `list[Presented]`。
    # 副作用：函数体直接调用 `_sha`、`ok.append`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def verify(self, anchor: Anchor, copies: list[Presented]) -> list[Presented]:
        """③总大脑以广播为锚点核验（只验签+对照锚点，不读库）。"""
        ok: list[Presented] = []
        for c in copies:
            expect = _sha(c.content + "|" + c.env + "|" + anchor.digest)
            if c.sig == expect and anchor.digest in self._anchors:
                ok.append(c)
        return ok

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `cycle_a`。
    # 目的：完整循环 A：广播 → 各环境有界并行呈递 → 核验 → RRF 融合 + 切片。 【档0】单脑异常零认领不中断全局；默认按 max_results 切片，避免候选线性增长。 max_items=0 表示不做切片，供 hub_runtime 在「与主库去重之后」再统一裁剪 —— 否则环境脑的独占记忆会被主库投影的重复条目挤出前 12 名，永远召不回来。
    # 输入：实例自身、`task`（str）、`envs`（tuple[str, ...] | None），默认 `None`、关键字参数 `max_items`（int | None），默认 `None`。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `tuple`、`self.broadcast`、`ThreadPoolExecutor`、`min`、`len`、`pool.submit`、`as_completed`、`all_copies.extend` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后条件分支，然后循环处理，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `propose_distill`。
    # 目的：⑥各环境提炼写 pending（在环境侧产出条目，尚未生效）。
    # 输入：实例自身、`anchor`（Anchor）、`env`（str）、`content`（str）、`mem_type`（str），默认 `'fact'`。
    # 输出：返回类型声明为 `DistillItem`。
    # 副作用：函数体直接调用 `DistillItem`、`self._pending.append`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def propose_distill(self, anchor: Anchor, env: str, content: str,
                        mem_type: str = "fact") -> DistillItem:
        """⑥各环境提炼写 pending（在环境侧产出条目，尚未生效）。"""
        item = DistillItem(env=env, content=content,
                           mem_type=mem_type, anchor_hash=anchor.digest)
        self._pending.append(item)
        return item

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `review`。
    # 目的：⑧总大脑审核：复算锚点 + 对照 + 裁决。裁决是语义判断→judge/人，非规则硬编码。
    # 输入：实例自身、`item`（DistillItem）。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `self._need_human.append`、`str(self.judge(item.content, item.mem_type)).upper`、`str`、`self.judge`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后条件分支，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `commit`。
    # 目的：PASS 后 COMMIT：写入目标环境大脑（真正落库生效）。
    # 输入：实例自身、`item`（DistillItem）、`env`（str）。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `self._env_brain`、`brain.remember`、`self._close`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def commit(self, item: DistillItem, env: str) -> dict:
        """PASS 后 COMMIT：写入目标环境大脑（真正落库生效）。"""
        brain = self._env_brain(env)
        try:
            res = brain.remember(item.content, mem_type=item.mem_type)
        finally:
            self._close(brain)
        return {"env": env, "status": res.status, "mem_id": res.mem_id,
                "decision": "COMMIT"}

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `cycle_b`。
    # 目的：完整循环 B：广播 → 各环境提炼 pending → 回传索引 → 审核 → 落库裁决。
    # 输入：实例自身、`task`（str）、`proposals`（list[tuple[str, str, str]]）、`auto_commit`（bool），默认 `False`。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `self.broadcast`、`self.propose_distill`、`self.review`、`zip`、`commits.append`、`self.commit`、`len`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：调用或断言，然后状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `status`。
    # 目的：汇总当前运行状态与统计
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体直接调用 `list`、`len`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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
    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `review_output`。
    # 目的：根据规则和证据生成审核结论
    # 输入：实例自身、`submission`、`verdict`、`checks`（dict）、`risk`。
    # 输出：无显式返回注解；具体结果由 `return` 语句决定。
    # 副作用：函数体直接调用 `dict`、`checks.get`、`should_escalate`、`float`、`time.time`、`checks.items`、`ReviewDecision`、`getattr` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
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

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `output_review_stats`。
    # 目的：【纯加法】审核计数可观测（bridge 侧计数为准；此处仅暴露本 cortex 内存态）。
    # 输入：实例自身。
    # 输出：返回类型声明为 `dict`。
    # 副作用：函数体未发现显式函数调用；若存在属性赋值，也只影响当前对象或局部状态。
    # 实现：调用或断言，然后返回结果；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def output_review_stats(self) -> dict:
        """【纯加法】审核计数可观测（bridge 侧计数为准；此处仅暴露本 cortex 内存态）。"""
        return {"holds_output_bridge_handle": False,
                "review_output_available": True}
