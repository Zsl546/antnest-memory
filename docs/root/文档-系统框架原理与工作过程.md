# 年轮：完整系统框架、原理与工作过程

> **文档名称**：完整系统框架·原理·工作过程说明
> **生成时间**：2026-11-23
> **数据来源声明**：本文基于本仓库真实源码（`orchestrator/` 及其 `guardian/`、`hardening/` 子包）、真实配置（`config/*.yaml`）、真实设计文档（`AGENTS.md`、`ARCHITECTURE.md`、`PRINCIPLES.md`、`02-design/`、`神经元大脑-融合统一完整文档.md`、`神经元大脑B版-现有功能完整讲解.md`）与真实验证报告（`04-test/从0全量验证报告-20261123.md`、`04-test/内部守护系统-独立对抗测试报告.md`）撰写。**每一处机制、阈值、函数名、工具名、数字均来自上述真实文件，并在关键结论后以 `（来源：<文件路径>）` 标注出处**；凡源码未见明确实现或配置未定义者，均如实标注"源码中未见明确实现"或"配置未定义"，不做常识性填补。技术细节以源码为准。
> **一句话定位**：年轮（工程标识 `neuro-brain`）是一套把五个异构记忆引擎收口到单一 `Neuro-Orchestrator` 中枢、用确定性降噪流水线与多层审核闭环把"记忆/资料/输出"治理成可审计、可隔离、可恢复的长期记忆系统。

---

## 目录

1. 系统定位与设计哲学
2. 总体架构
3. 核心数据结构
4. 工作原理（核心）
5. 内部守护系统 Guardian
6. MCP 工具层
7. 部署形态
8. 真实验证结论摘要（验证证据）
9. 文档与源码不一致 / 源码可疑之处（如实列出）

---

## 1. 系统定位与设计哲学

### 1.1 要解决的三个根本问题

系统把 Hindsight、lore(lore-sdk)、MemOS、lore-kb、Obsidian 五个记忆工具直接暴露给 Codex 时，会同时踩三个坑（来源：`ARCHITECTURE.md` §一、`神经元大脑-融合统一完整文档.md` §1.2）：

| 问题 | 表现 | 后果 |
|---|---|---|
| 功能重叠（overlap） | 五者都在做"存记忆 + 检索"，粒度与口径不同 | 同一事实在 5 处各存一份；一次会话注入 5 套互相矛盾的片段，token（词元）爆炸 |
| 噪音污染（noise pollution） | 闲聊、临时信息、旧事实、重复内容进长期记忆 | 检索结果被低价值内容稀释，越用越脏 |
| 硬冲突（hard conflict） | `lore` 与 `lore-kb` 的命令名与 Python 包名完全相同 | 同环境安装直接互相覆盖，系统崩溃 |

**核心命题**：不能"并联"五个工具，必须"串联"进一条带治理的流水线；Codex 只与中枢对话（来源：`ARCHITECTURE.md` §一、`AGENTS.md` 开头）。

### 1.2 设计支点

三条铁律贯穿全部扩展（来源：`神经元大脑-融合统一完整文档.md` §1.4、`神经元大脑B版-现有功能完整讲解.md` §3.3）：

1. **零改动（zero modification）**：现有函数签名、返回值、阈值、工具名、端点不改。
2. **纯加法（additive only）**：新能力以新文件 / 新表 / 新配置 / 可选参数挂载；新表一律 `CREATE TABLE IF NOT EXISTS`。
3. **数据平滑（smooth migration）**：老库零迁移、一条不丢；追加调用用 `try/except + 开关`，关闭即回到原行为（来源：`orchestrator/store_kb.py` 模块 docstring、`orchestrator/guardian/guardian_config.py` 模块 docstring）。

四个设计支点（来源：`神经元大脑-融合统一完整文档.md` §1.3）：

- **一个中枢**：唯一入口，对外暴露工具；所有治理（门控/去重/路由/衰减/融合）集中执行。
- **分层分工**：每段记忆按类型只投向 1~2 个引擎，绝不广播到全部。
- **六道降噪防线**：门控 → 去重 → 路由 → 纠错 → 衰减 → 融合，全部为本地确定性算法（deterministic algorithm，输入相同输出相同），0 token 成本。
- **纯加法扩展**：项目级向量知识库、TTL（Time-To-Live，生存时间）生命周期、总大脑裁决链、守护系统等均为新增模块 + 新增表 + 新增配置。

图书馆类比（来源：`PRINCIPLES.md` 引子）：五个外部引擎是五个专业分馆，`Neuro-Orchestrator` 是总馆长 + 安检 + 编目台，一段记忆是一本书，Codex 是唯一来借书的读者。读者不进分馆，只与总馆长打交道。

### 1.3 诚实边界（系统自带声明）

- **零 LLM Key 是真实且预期的降级状态**：三活引擎的高级语义功能（事实抽取 / 图谱构建 / LLM 生成）缺席，但不影响存储、检索、去重、路由、投递（来源：`神经元大脑B版-现有功能完整讲解.md` §9.1、`AGENTS.md` 硬约束）。
- **语义裁决不硬编码**：是否噪音、是否落库属于语义判断，交由可注入 `judge` 回调；无 judge 时进 `NEED_HUMAN`（需人工）队列由人终审，绝不用关键词 / 正则硬编码（来源：`orchestrator/brain_hub.py` 模块 docstring、`orchestrator/judge.py` 模块 docstring）。
- **"完美去噪"不存在**：五层可量化闸门 + 人终审兜底，judge 可能误判（来源：`神经元大脑-融合统一完整文档.md` §6.1）。
- **库侧淘汰不是物理删除**：资料库（Library）无删除节点接口，库侧只能"归档 + 标 stale（失效）"（来源：`02-design/项目级向量知识库与记忆生命周期设计.md` 结论摘要、`orchestrator/store_kb.py:177-182`）。

---

## 2. 总体架构

### 2.1 全景分层图

```
                       Codex（AI 编程助手，体系外唯一调用方）
                         │  只挂 1 个 MCP（Model Context Protocol，模型上下文协议）服务
                         │  基础 7 工具 +（切换守护入口后）4 个 neuro_guard_* 工具
                         ▼
   ┌───────────────────────────────────────────────────────────────┐
   │ 入口层：mcp_server.py / mcp_server_guardian.py（stdio）          │
   │  dispatch() 七分支 + 观测装饰器；守护入口 install 装配 + 4 工具  │
   ├───────────────────────────────────────────────────────────────┤
   │ 门面层：brain.py :: NeuroBrain（Facade 外观模式）                │
   │  remember / recall / correct / maintain / snapshot / status     │
   ├───────────────────────────────────────────────────────────────┤
   │ 治理层（六道降噪 + 补丁）：gate → dedup → router → supersede    │
   │  → temporal_weight → rrf_fuse；engine_reader/outbox/budget/... │
   ├───────────────────────────────────────────────────────────────┤
   │ 审核/编排层：brain_hub.py::Cortex（总大脑，第6实体，无DB句柄）   │
   │  output_bridge.py::OutputBridge（三级裁决）/ project_cortex.py │
   ├───────────────────────────────────────────────────────────────┤
   │ 存储层：store.py（SQLite + WAL，4 表 + FTS5 虚表）/ store_kb.py │
   │  lifecycle.py / ingest_provenance.py / guardian_store.py        │
   ├───────────────────────────────────────────────────────────────┤
   │ 引擎层：Hindsight / lore / MemOS / lore-kb / Obsidian（Docker） │
   └───────────────────────────────────────────────────────────────┘
   旁路：Guardian 守护层（与记忆写入两条路，只读/只写 guard_* 表）
```
（来源：`ARCHITECTURE.md` §二、`神经元大脑B版-现有功能完整讲解.md` §3.1、`orchestrator/mcp_server.py`、`orchestrator/brain.py`、`orchestrator/mcp_server_guardian.py`）

### 2.2 五大引擎的唯一职责（职责不重叠是关键）

| 层 | 引擎 | 只做这一件事 | 不做什么 |
|---|---|---|---|
| 巩固层 | **Hindsight**（海马体） | 事实 / 经历 → 观察 → 心智模型的巩固与反思 | 不做人工可视化、不做会话编译 |
| 图谱层 | **lore**（lore-sdk，语义图谱） | 实体关系 + 双时态（bitemporal）事实 | 不做记忆调度 |
| 调度层 | **MemOS**（MemoryOS，前额叶） | 多类型记忆统一管理 + 技能结晶 | 不做前端展示 |
| 外化层 | **lore-kb** | 把会话知识离线编译成 Markdown 摘要 | 不做实时检索 |
| 表现层 | **Obsidian**（黑曜石） | 人工浏览、校对、知识图谱可视化 | 不参与记忆产生 / 检索 |
| 中枢层 | **Orchestrator** | 门控 / 去重 / 路由 / 衰减 / 融合 | 不替代任何引擎的能力 |

（来源：`ARCHITECTURE.md` §二、`神经元大脑-融合统一完整文档.md` §2.2）

记忆按类型**只投给需要的少数引擎**，绝不广播；这是消除重叠噪音的核心手段（来源：`ARCHITECTURE.md` §二注）。

### 2.3 编排层：NeuroBrain 门面与 Cortex 总大脑

- **NeuroBrain**（`brain.py`）是门面（Facade）模式：对外方法为 `remember`（写）、`recall`（读）、`correct`（纠错）、`maintain`（维护）、`snapshot_to_vault`（投影）、`status`（状态）（来源：`orchestrator/brain.py:27-209`）。MCP Server 把它们包装成工具，Codex 配置里只挂这一个 MCP；所有治理逻辑在入口处统一执行。
- **Cortex**（`brain_hub.py`）是第 6 个控制实体，总大脑：**不持有任何环境数据库句柄**，只持有三类内存态数据——广播锚点 `Anchor(task, digest, created_at)`、环境呈递副本 `Presented(env, content, mem_type, sig)`、回传提炼索引 `DistillItem(env, content, mem_type, anchor_hash)`；审核 = 复算哈希 + 验签 + 对照锚点，从不读库（来源：`orchestrator/brain_hub.py:35-60`、`module docstring`）。STATUS 中 `holds_env_db_handle=False` 是隔离命门的可观测断言（来源：`orchestrator/brain_hub.py:192-199`）。

总大脑形态按管家节点拍板 D1 为**逻辑独立实体**（纯 Python 类，非独立进程 / 无 HTTP 服务）（来源：`02-design/总大脑与codex职责边界-输出回写契约设计.md` §0/D1）。

### 2.4 五环境大脑 + 项目大脑

- **5 个环境大脑**（各自独立 DB，通过切换 `NEURO_DB_PATH` 实例化独立 `NeuroBrain`）：`chat`（聊天）/ `decision`（决策）/ `exec`（执行）/ `collect`（信息收集）/ `global`（共享，认领全部类型）（来源：`orchestrator/hub_config.py:15-24`、`orchestrator/brain_hub.py:79-90`）。
- **项目向量库大脑**：ProjectBrainRegistry 以 `projects.yaml` 为单一事实源，每项目绑定独立 `KnowledgeBaseManager`，身份编码为 `env="kb:{slug}"`、`mem_type=project_knowledge`，是 codex 决策的**项目专业支撑**（来源：`02-design/项目向量库大脑接入总脑-架构设计.md` §0、`orchestrator/project_cortex.py`）。`ProjectAwareCortex` 不持 KBM / backend 实例，临时构造、用完即弃；`status()` 断言 `holds_env_db_handle=False` 且 `holds_project_kb_handle=False`（来源：`orchestrator/project_cortex.py`）。

### 2.5 MCP 接入层

`mcp_server.py` 用 MCP SDK 2.3.0 的 `Server` + `stdio_server` + `add_request_handler("tools/list"/"tools/call")` 实现 stdio 接入；`initialize` 握手由 `Server.run()` 内部 runner 拥有，本项目不注册（来源：`orchestrator/mcp_server.py:249-272`、`04-test/从0全量验证报告-20261123.md` §五）。守护入口 `mcp_server_guardian.py` 仅 import 原入口 → `guardian_runtime.install()` → 委托原 `serve()`；hardening 入口 `mcp_server_hardened.py` 同构（来源：`orchestrator/mcp_server_guardian.py`、`orchestrator/mcp_server_hardened.py`）。

---

## 3. 核心数据结构

### 3.1 记忆条目 schema（主表 `memories`）

`store.py::SCHEMA` 的真实 DDL（来源：`orchestrator/store.py:15-64`）：

| 列 | 类型 | 含义 |
|---|---|---|
| `id` | INTEGER PRIMARY KEY AUTOINCREMENT | 记忆 id |
| `exact_hash` | TEXT UNIQUE NOT NULL | SHA-256 精确指纹（判重 + 幂等插入键） |
| `simhash` | TEXT NOT NULL | 64 位无符号 SimHash 存文本（规避 SQLite 有符号溢出） |
| `content` / `mem_type` / `layers` | TEXT NOT NULL | 正文 / 类型 / 实际写入引擎层的 JSON 数组 |
| `quality` / `importance` | REAL | 质量分（门控产出）/ 重要性（默认 1.0） |
| `status` | TEXT NOT NULL DEFAULT 'active' | `active` / `superseded` / `archived`（另由 store_kb 写入 `compressed` / `deleted`） |
| `superseded_by` | INTEGER | 被哪条新记忆取代 |
| `created_at` / `last_access` | REAL | 创建 / 最后访问时间（衰减用"距上次访问"） |
| `access_count` | INTEGER NOT NULL DEFAULT 0 | 访问次数（加成与去重命中提升） |
| `meta` | TEXT NOT NULL DEFAULT '{}' | 扩展元数据 JSON（用户提供 provenance 显式键等） |

`mem_type` 取 8 类标注：`fact / decision / preference / skill / entity / temporal / summary / feedback`（来源：`AGENTS.md` 写入纪律、`orchestrator/mcp_server.py:52`）。

### 3.2 SQLite 表结构汇总（真实 DDL 提取）

| 模块 | 表 | 关键列 / 约束 | 来源 |
|---|---|---|---|
| `store.py` | `memories` + 索引 `idx_hash/idx_simhash/idx_status/idx_type` | 见 3.1；`exact_hash UNIQUE` | `orchestrator/store.py:16-35` |
| `store.py` | `access_log` | `id, mem_id, query, at` | `orchestrator/store.py:37-42` |
| `store.py` | `supersede_log` | `id, old_id, new_id, reason, at`（纠错审计链，不删） | `orchestrator/store.py:44-50` |
| `store.py` | `outbox` | `id, layer, payload, status(pending/done/failed), attempts, last_error, created_at, next_retry` | `orchestrator/store.py:52-63` |
| `store.py` | `memories_fts`（FTS5 虚表 + 3 触发器） | `content='memories', content_rowid='id'`；建表失败静默回退 SimHash 路径 | `orchestrator/store.py:79-98` |
| `store_kb.py` | `lifecycle_review` | `mem_id, state, verdict, judge_conf, reviewer, last_access_at, created_at, updated_at` | `orchestrator/store_kb.py:21-33` |
| `store_kb.py` | `kb_staging` | `project, source_url, content_hash, clean_text, state, UNIQUE(project, content_hash)`（幂等键） | `orchestrator/store_kb.py:35-45` |
| `store_kb.py` | `kb_provenance` | `entry_id, project, source_url, source_kind, space_id, node_id, content_sha256, fetched_at, judge_verdict, reviewer, node_state` | `orchestrator/store_kb.py:47-62` |
| `store_kb.py` | `tombstone` | `mem_id, reason, action(compress/delete), project_node_id, deleted_at, reviewer` | `orchestrator/store_kb.py:64-74` |
| `ingest_provenance.py` | `ingest_provenance` | `mem_id, source, project, kb_node_id, sync_status, at`；**无 UNIQUE、append-only 审计链** | `orchestrator/ingest_provenance.py:22-34` |
| `guardian_store.py` | `guard_call_log` | `tool, args_digest, args_bytes, outcome, latency_ms, error_type, error_hash, source, at`（args 原文永不入库） | `orchestrator/guardian/guardian_store.py:24-36` |
| `guardian_store.py` | `guard_incident` | `kind, subtype, severity, tool, fingerprint, title, detail, first_at, last_at, occurrences, state, suppressed_until` | `orchestrator/guardian/guardian_store.py:38-54` |
| `guardian_store.py` | `guard_action_log` | `action, target, reason, params, result, confirm, at` | `orchestrator/guardian/guardian_store.py:56-65` |
| `guardian_store.py` / `hardening_store.py` | `op_state` | `key PRIMARY KEY, value, updated_at`（共享表，guardian.* / hardening 覆盖键） | `orchestrator/guardian/guardian_store.py:69-75` |

所有新表均为独立 DDL 常量，不并入 `store.SCHEMA`；`IF NOT EXISTS` 保证老库零迁移、一条不丢（来源：`orchestrator/store_kb.py:1-12`、`orchestrator/ingest_provenance.py:1-14`、`orchestrator/guardian/guardian_store.py:1-13`）。

### 3.3 向量库与知识底座

- **引擎侧向量库**：lore 用 pgvector 0.8.7（`pgvector/pgvector:pg16`），MemOS 用 Neo4j 5.26 + Qdrant，Hindsight 用 ONNX 本地量化 MiniLM（384 维），全部通过 Docker 卷物理隔离（来源：`docker/docker-compose.full.yml`、`神经元大脑B版-现有功能完整讲解.md` §6）。
- **项目库知识底座**：`library_bridge.py` 按 `targets`（space / 节点范围）限定检索范围实现项目隔离；本地 `LocalFSBackend` 以 `data/knowledge-base/` 为根、`.node.json` 为节点元数据（来源：`02-design/新增功能工作原理说明.md` 模块5、`orchestrator/kb_manager.py`、`config/projects.yaml`）。`projects.yaml` 声明每个项目的 `folder_node_id`（隔离键）、`space_id`、`subfolders(raw/distilled/meta)`、`write_acl`；全局精选层 `_全局精选` 独立建库、只读回灌、对项目库无写权（来源：`config/projects.yaml`）。

---

## 4. 工作原理（核心）

### 4.1 双循环机制（总大脑 + 5 环境大脑）

#### 循环 A · 产出（广播 → 呈递 → 验签 → RRF 融合）

1. **广播**：总大脑 `broadcast(task)` 生成锚点 `Anchor(task, digest=SHA256(task))`，存入 `self._anchors`（来源：`orchestrator/brain_hub.py:31-32, 73-77`）。
2. **呈递**（环境侧）：`present(anchor, env, top_k=8)` 临时实例化该环境 `NeuroBrain`，`brain.recall(anchor.task)` 本地召回；按环境画像 `ENV_PROFILE` 判断 `hub.claims(env, mem_type)`，不认领的类型不呈递；每条内容签名 `sig = SHA256(content + "|" + env + "|" + anchor.digest)`（来源：`orchestrator/brain_hub.py:79-108`、`orchestrator/hub_config.py:18-24`）。
3. **核验**（总大脑侧）：`verify(anchor, copies)` 复算 `SHA256(content|env|anchor.digest)` 并对照锚点，只验签 + 对照，**不读任何环境库**（来源：`orchestrator/brain_hub.py:110-117`）。
4. **融合**：`cycle_a()` 以内容哈希前 12 位为 id（`int(_sha(c.content)[:12], 16)`）避免跨环境 id 冲突，按环境构造 rankings，`rrf_fuse()` 产出干净结果；返回 `{"anchor", "presented", "verified", "output"}`（来源：`orchestrator/brain_hub.py:119-138`）。

> 说明：设计文档 v3.0 规划呈递用 HMAC 签名（来源：`02-design/架构设计文档.md` §0、§4.5），但当前 `brain_hub.py` 实际实现为普通 SHA256 拼接签名，源码中未见 HMAC 密钥参与（见第 9 节）。

#### 循环 B · 落库（提炼 → 回传 → 审核 → 落库）

1. **提炼暂存**：各环境 `propose_distill(anchor, env, content, mem_type)` 生成 `DistillItem` 写入内存 `_pending`（尚未生效）（来源：`orchestrator/brain_hub.py:141-147`）。
2. **审核**：`review(item)` 先做确定性校验——`anchor_hash in self._anchors`，不匹配直接 `REJECT`；再做语义裁决——无 `judge` 时进 `NEED_HUMAN`（`_need_human` 队列交人终审）；有 judge 时调用 `judge(content, mem_type)`，仅接受 `PASS / REJECT / REDISTILL`，未知值进 `NEED_HUMAN`（来源：`orchestrator/brain_hub.py:149-167`）。
3. **落库**：`auto_commit=True` 时，`commit(item, env)` 只对 PASS 条目调 `brain.remember()` 真正写入目标环境库（来源：`orchestrator/brain_hub.py:169-190`）。

#### 隔离命门

`status()` 返回 `holds_env_db_handle=False`（总大脑从不读环境库）、`holds_output_bridge_handle=False`（不持输出桥句柄）（来源：`orchestrator/brain_hub.py:192-199`）。环境大脑通过临时切换 `NEURO_DB_PATH` 实例化，各自独立落盘。

### 4.2 六道降噪防线（全部本地、0 token 成本）

#### 第 1 道 · 写入门控 `gate.py`

四关串联，**任一关不过短路拒收**（来源：`orchestrator/gate.py:27-48`、`orchestrator/config.py:8-20`）：

| 检查 | 真实代码逻辑 | 真实阈值（config.py） |
|---|---|---|
| ① 长度 | `len(text.strip()) < min_chars` → 拒收 | `min_chars=8`（另 `max_chars=8000`） |
| ② 噪音模式 | 4 条编译正则匹配：裸 URL / 纯符号 / 寒暄词（嗯/哦/好的/收到/ok/test/测试/hello/hi）/ 纯 JSON 括号残留 | `block_patterns` 4 条 |
| ③ 信息密度 | `len(set(t))/len(t) < min_info_density` → 拒收 | `min_info_density=0.18` |
| ④ 停用词占比 | 中文单字 + 英文词在 `STOPWORDS` 中占比 `> stopword_ratio_max` → 拒收 | `stopword_ratio_max=0.55` |

质量分 `score = min(1, 0.5×density + 0.3×min(1, n/60) + 0.2×structure)`，其中 `structure = min(1, (数字个数 + 中英文逗号数)/n × 5)`（来源：`orchestrator/gate.py:45-48`）。返回 `GateResult(passed, score, reason)`。

#### 第 2 道 · 语义去重 `dedup.py`

三层递进判据，命中任一即返回旧 id（来源：`orchestrator/dedup.py:70-87`、`orchestrator/config.py:23-30`）：

1. **SHA-256 精确层**：`exact_hash(text)` 一字不差 O(1) 判重。
2. **SimHash 近似层**：`simhash(text, bits=64, mode="bigram")`——中文连续串按 bigram（相邻两字）切分、英文按整词；词频加权；每个 token 的 MD5 前 8 字节成 64 位数，第 i 位为 1 则向量第 i 位 `+权重`、为 0 则 `-权重`；取符号得 64 位指纹。`hamming(a,b) = (a^b).bit_count()`；`hamming ≤ hamming_threshold=5` 判重。
3. **Jaccard 后备层**：`jaccard(a,b) = |token集A∩B| / |A∪B| ≥ jaccard_threshold=0.6` 判重（对中文短句更稳）。

命中重复后**不新增**，而是 `store.touch(dup)` 使 `access_count += 1`、刷新 `last_access` 并写 `access_log`（来源：`orchestrator/brain.py:47-58`、`orchestrator/store.py:165-171`）。`correct()` 刻意 `skip_dedup=True`，避免"用 Redis" vs "改用 Memcached"被误判为重复、无法建立纠正链（来源：`orchestrator/brain.py:76`）。

#### 第 3 道 · 分层路由 `router.py`

`classify_type(content)` 用 7 组关键词规则：`decision`(决定/选择/采用/决策/decided/chose)、`preference`、`skill`、`entity`、`temporal`、`summary`、`feedback`；都不命中返回 `fact`（来源：`orchestrator/router.py:14-31`）。查 `route_map` 按类型投递 1~2 个引擎（来源：`orchestrator/config.py:55-70`）：

```
fact→[hindsight, lore]   experience→[hindsight]   decision→[hindsight, lore_kb]
entity→[lore]            temporal→[lore]          preference→[hindsight, mos]
skill→[mos, hindsight]   summary→[lore_kb]        reference→[lore_kb]   feedback→[hindsight]
```

`target_layers()` 过滤未启用引擎；无 Key 时只剩本地存储（`lore_kb` 恒启）。真实 HTTP 适配器：`hindsight` 先 `PUT /v1/default/banks/default` 幂等建库再 `POST .../memories {"items":[...]}`；`lore` 用 `POST /v1/memories` + `Authorization: Bearer <LORE_API_KEY>`；`mos` 用 `POST /product/add`；超时 8 秒；`_body_verdict()` 保守判成功（空 body / `{"ok":true}` / `{}` / `code` 在 2xx 为成功，`error`/`detail`/非 2xx `code`/`status∈{error,failed,rejected,false}`/`success:false` 为失败）（来源：`orchestrator/router.py:34-132`）。

#### 第 4 道 · 冲突消解 `store.supersede()`

`correct(old_id, new_content, reason)`：**前置存在性校验**（不存在则 `not_found`，不写新记忆 / 审计链）；新内容以 `mem_type="fact", importance=1.2, skip_dedup=True` 写入；旧记忆 `status='superseded'` + `superseded_by=新id`；`supersede_log` 写审计链，**绝不物理删除**（来源：`orchestrator/brain.py:70-79`、`orchestrator/store.py:156-163`）。读回时引擎中被否定旧版本由幽灵过滤剔除：`jaccard(text, ghost) ≥ 0.8` 或完全相同即丢弃（来源：`orchestrator/brain.py:112-119`）。

#### 第 5 道 · 陈旧衰减 `fusion.temporal_weight()`

```
权重 = importance × exp(−λ × 距上次访问天数) × (1 + 0.15 × ln(1 + access_count))
λ = ln2 / half_life_days，half_life_days=30.0，access_boost=0.15
```
（来源：`orchestrator/fusion.py:11-16`、`orchestrator/config.py:33-44`）

30 天没访问权重减半、60 天剩 1/4、90 天剩 1/8（遗忘曲线工程化）；`maintain()` 把权重 `< archive_below=0.05` 的 active 记忆标 `archived`，并顺带 `prune_logs(keep_days=90)` 清理过期 access_log（来源：`orchestrator/brain.py:155-171`、`orchestrator/store.py:202-208`）。衰减用"距上次访问"而非创建时间——老记忆最近被用到仍新鲜。

#### 第 6 道 · RRF 检索融合 `fusion.rrf_fuse()`

```
融合分(m) = Σ_源  1 / (rrf_k + rank_源(m))，  rrf_k=60
若提供 score_provider：fused[m] = fused[m] × 0.7 + local × 0.3
```
（来源：`orchestrator/fusion.py:19-31`、`orchestrator/config.py:46-52`）

排名无量纲，消除跨引擎分数尺度不可比问题。本地召回阶段：`sim = max(0, 1 - hamming/64)`，`combined = sim×0.6 + tw×0.4`，`sim > 0.5` 或 query 命中正文为粗召回候选（来源：`orchestrator/brain.py:87-102`）。最终滤掉 `score < score_threshold=0.05`、按 `max_results=12` 取条；MCP 出口再由 `budget.cap_results` 按 `token_budget=1800` 裁剪，估算公式中文≈1.5 token/字、英文≈0.3 token/字符（来源：`orchestrator/brain.py:139-153`、`orchestrator/budget.py:11-29`）。

> 实现现状：无 Key 模式下融合只有 `local` 一路 + 引擎读回影子条目；多源排名融合框架已就位（`rankings` 可传多路），逻辑无需改动（来源：`神经元大脑B版-现有功能完整讲解.md` §4.7、`orchestrator/brain.py:104-137`）。

#### 第 7 道 · 单向投影 `brain.snapshot_to_vault()`

`active` 记忆按类型投影为 Markdown 到 Obsidian 三个子目录 `01-海马体-事实 / 02-皮层-心智模型 / 03-索引`，文件头写"本文件由 Neuro-Orchestrator 自动生成，人工修改将在下次快照被覆盖"；SQLite 是权威数据源，Obsidian 只读（来源：`orchestrator/brain.py:173-198`）。

### 4.3 生命周期 TTL（90 / 120 两级）

真实配置（来源：`config/lifecycle.yaml`、`config/kb_manager.yaml`）：`compress_after_days=90`、`delete_after_days=120`、`judge_confidence_min=0.6`、`judge_daily_token_cap=200000`、`max_redisistill=2`、`delete_erase_text=false`、`require_human_for=["DELETE","PROMOTE"]`。

`lifecycle.py::review_once(brain, ...)` 单步审核（来源：`orchestrator/lifecycle.py:231-271`）：

- **90 天级（时间触发 + 后审）**：扫 `status='active' AND last_access ≤ now−90d`，逐条 `dispose(..., "compress")`：摘要入项目库、`status='compressed'`、`lifecycle_review.state='pending_review'`、写墓碑 `action=compress`，reviewer=`system_ttl`。**不调用 judge 前置判定**。人抽检（`confirm_review`）：通过定稿 `state=keep`；驳回恢复 `active` + 写墓碑。
- **120 天级（人终审）**：扫 `status IN ('active','compressed') AND last_access ≤ now−120d`，**只写 `state='delete_candidate'`（verdict=PENDING_HUMAN）**，幂等跳过已在候选者；**只进删除候选，不删除**。人终审 `confirm_review(approve=True)` 才调 `dispose(...,"delete")`：`status='deleted'`、库侧 provenance 标 stale、`delete_erase_text=false` 时仅标记可恢复；驳回则刷新 `last_access` 时钟。

`confirm_review` 的重判上限：`len(reviews) > max_redisistill + 2` 时拒绝（2 = 压缩记录 + 候选记录基础数）（来源：`orchestrator/lifecycle.py:274-320`）。

**重要边界澄清（两套 TTL 实现并存）**：

- `lifecycle.py`（通用记忆库 TTL）：90 天压缩时**会生成摘要**——`_summary_for_mem()` 用注入的 `summary_fn` 或确定性截断（非 LLM），`_upload_summary()` 上传到项目库 distilled（来源：`orchestrator/lifecycle.py:93-123, 195-209`）。
- `kb_manager.py`（知识库独立管理者，节点级 TTL）：90 天是**纯归档待审**——`state=compressed + review_state=pending_review`，退出主检索，**此时不生成摘要**；节点此前已 distill 过则仅用 `compress_summary_ref` 关联引用已有摘要，没有就不生成（来源：`orchestrator/kb_manager.py` 模块 docstring、`config/kb_manager.yaml:6` 注释）。
- 本文遵循用户裁决口径：**90 天只压缩归档待审、不新增摘要生成，120 天只进删除候选，删除须人终审**；与此同时如实标注 `lifecycle.py` 仍保留生成摘要的历史路径（见第 9 节）。

TTL 与 `brain.maintain()` 的 `archive()`（权重 `<0.05`）状态空间不重叠、互不调用（来源：`orchestrator/lifecycle.py` 模块 docstring）。

### 4.4 总大脑裁决链 + OutputBridge 三级裁决 + 风险分级

设计依据：`02-design/总大脑与codex职责边界-输出回写契约设计.md`；Codex 是体系外执行者、无裁决权，输出先完整落库再经审核（来源：同文档 §0 职责边界表）。

`OutputBridge.submit(sub)` 固定管线（来源：`orchestrator/output_bridge.py:203-477`）：

1. **幂等**：`submit_id = SHA256(project|content|task_ref)[:16]`，命中 `_acks` 直接返回原回执。
2. **确定性门**：`QualityGate(GateConfig()).evaluate(sub.content)`；不过 → `storage.status=rejected`、短路返回（不进审核）。`_deterministic_checks()` 对项目库现有节点做 dedup 判重；命中且无语义冲突 → `storage.status=duplicate`，不重复落库。
3. **落完整输出 + 摘要**：`kb_factory(project)` 临时构造 `ProjectBrain` → `promote(content, target_folder=spec.folder_node_id, source_url="project-kb://{project}/output-{submit_id}")` → `manager.distill(node_id)` 生成摘要（无 judge 时抽取式降级）；`finally` 置 `brain=None`。
4. **语义裁决**：`_judge_verdict()` 在 `ThreadPoolExecutor` 中调用 `judge`，`judge_timeout_s=8` 超时 / 异常折叠为 `NEED_HUMAN`；`criteria = OUTPUT_REVIEW_CRITERIA + 原始任务上下文（稳定前缀）`，输出正文作为 untrusted tail。
5. **总大脑审核**：`cortex.review_output(sub, verdict, checks, risk)`——只做编排 / 升级判定，不调 `self.judge`、不访问业务库（来源：`orchestrator/brain_hub.py:201-246`）。
6. **按裁决分派**：`_apply_review()` PASS 按 risk 决定是否提交精选；NEED_HUMAN 入 `PendingReview` 待审队列；REJECT 丢弃 + 审计；DEFERRED（总开关关闭）不提交精选、不进队列。
7. **三向回执**：`SubmitAck(submit_id, storage, summary, review, pending_id, errors, ok, degraded)`。

**风险分级**（来源：`orchestrator/output_bridge.py:73-77, 155-164`、`config/lifecycle.yaml::output_review`）：

| 级别 | 触发 | 动作 |
|---|---|---|
| `ROUTINE` | `process_log / code_artifact / fact` | `auto_commit_routine=true` 时可自动提交 |
| `DECISION` | `decision / conclusion` | 进审核链，按 verdict 决定 |
| `CRITICAL` | `commitment` / `submit_to_curated=true` / `mem_type∈{commitment,delete,promote}` | **一律升级人审**（`should_escalate` 返回 `HIGH_RISK_ACTION`） |

**升级人审的 fail-safe 判定** `should_escalate()`（任一命中即升级，来源：`orchestrator/output_bridge.py:167-198`）：`AUDIT_EXCEPTION` / `HIGH_RISK_ACTION` / `SEMANTIC_CONFLICT` / `JUDGE_EXCEPTION`（reason 以"judge 异常"开头）/ `UNKNOWN_LABEL` / `NO_JUDGE`（`NEED_HUMAN`）/ `LOW_CONFIDENCE`（`confidence < min_conf=0.6`）/ `IRREVERSIBLE_CONTENT`（高置信 REJECT）。`cortex.review_output()` 对 `DELETE` 标签无条件保守升级人审（来源：`orchestrator/brain_hub.py:227-234`）。

`config/lifecycle.yaml::output_review.enabled` 是总开关：`false` 时跳过语义审核，仅落库 + 摘要、审核标记 `DEFERRED`（来源：`orchestrator/output_bridge.py:376-388`）。

### 4.5 用户资料入库 `neuro_ingest` 链路

设计依据：`02-design/用户资料入库功能-设计-R1修订.md`（Q1-Q4 拍板）。三段编排（来源：`orchestrator/user_ingest.py` 模块 docstring）：

1. **确定性保守拆条**（`split_conservative`）：空行分段；段内每行均为编号 / 项目符号（`[-*•]` 或 `1.`、`1)` 等）→ 逐行成条并去前缀；否则按中文句号 / 分号 / 叹问号、英文句点切句；过短（`<min_chars=8`）向后合并，超长（`>max_chars=8000`）保留单条不硬切，尾部过短保留交 QualityGate 判 rejected（来源：`orchestrator/user_ingest.py:33-83`）。
2. **逐条写入通用库**：`brain.remember(text, mem_type, importance)` 完整复用门控 → 去重 → 分类 → 分层 → 落库主链，**永不传 `skip_dedup=True`**；统计 `stored / duplicate / rejected`（来源：`orchestrator/user_ingest.py:177-206`）。
3. **项目本地向**：有 `project` 且有 `kb_factory` → `kb_factory(project)` 临时构造 `ProjectBrain`，`source_url = f"user://ingest/{source}/{project}/{_sha16(text)}"`，`promote()` 落项目库、可选 `distill()` 摘要；无 project → `deferred` 并提示指定 slug；用完即弃（来源：`orchestrator/user_ingest.py:208-259`）。
4. **溯源向**：`ingest_provenance.write(conn, mem_id=r.mem_id, source, project, kb_node_id, sync_status, at)`——`duplicate` 记被合并的原 id，`rejected` 无 mem_id 不写计 skipped；append-only、不设 UNIQUE（来源：`orchestrator/user_ingest.py:265-276`、`orchestrator/ingest_provenance.py`）。
5. **免审**：`review` 段确定性标注 `ACCEPTED_DIRECT / user_authoritative`，**不调 judge、不入待审队列**，全局精选层永不自动进（来源：`orchestrator/user_ingest.py:314-318`、`AGENTS.md` 用户资料入库纪律）。

批次级回执 `IngestAck` 的三向字段 `project_sync / summary / review` 与 `provenance` 在循环外初始化、逐条累加（来源：`orchestrator/user_ingest.py:91-118, 165-169`）。上限：`max_items` 默认 200、硬上限 500（来源：`orchestrator/user_ingest.py:124-140`、`AGENTS.md`）。

### 4.6 项目向量库大脑与 KB 独立管理者

- **ProjectAwareCortex**：`present_project()` 按 `env="kb:{slug}"` 认领项目库命中；`submit_project()` 产 `DistillItem(env=kb:slug)` 走 `review`；`commit_project()` **独立实现、绝不调用父类 `commit()`**（否则写 `envs/kb:slug.db` 污染），提交目标白名单 `{self, global_curated}`、默认落全局精选层；`cycle_a_with_projects / cycle_b_with_projects` 有界并行（`max_workers=4`，同 slug 串行）；`project_cortex.yaml` 中 `relevance_judge_enabled=false`（无真实 LLM 不伪造语义）、`top_k=8`、`max_output_items=12`、`max_redistill=2`（来源：`orchestrator/project_cortex.py`、`config/project_cortex.yaml`、`02-design/项目向量库大脑接入总脑-架构设计.md` §0）。
- **KB 独立管理者**（`KnowledgeBaseManager`，`kb_manager.py`）：提供 `touch / search / distill / distill_pending / compress_once / expire_once`；`auto_distill_enabled=true`、`distill_batch_limit=20`、`skip_global_curated=true`、`skip_summary_nodes=true`（摘要不参与 TTL，防压缩链）；90 天纯归档待审、120 天删除候选（来源：`orchestrator/kb_manager.py`、`config/kb_manager.yaml`）。

### 4.7 hardening 补强模块（S1-S6 / A1-A7）

设计针对 **13 项长期隐患**（稳定性 S1–S6 六项 + 准确性 A1–A7 七项），以新增 `orchestrator/hardening/` 包 + 新配置 + 运维脚本 + 组合根装配完成，**不改任何既有源文件**（来源：`02-design/长期隐患根治与缓解-补强设计.md` 结论摘要、`orchestrator/hardening/hardening_config.py:1-5`）。每项职责（来源：`config/hardening.yaml`、`orchestrator/hardening/` 各文件）：

| 编号 | 配置段 | 职责 |
|---|---|---|
| S1 | `snapshot` | Cortex 内存态（anchors/pending/need_human）WAL 事件日志 + 启动回放（`cortex_snapshot.py`） |
| S2 | `ttl_selfheal` | TTL 启动补跑（`catch_up_after_days=1.0`)（`ttl_selfheal.py`） |
| S3 | `fingerprint_index` | LSH 指纹预筛（`bands=8`, `max_token_postings=200`）（`fingerprint_index.py`） |
| S4 | `container` | 运维脚本安全阀（`require_apply_flag=true`、容器白名单） |
| S5 | `outbox_guard` | outbox 容量 / 老化 / 清理（`max_pending=10000`, `max_age_days=30`）（`outbox_guard.py`） |
| S6 | `provenance_gc` | 孤儿 provenance 扫描（`dry_run=true`, `stale_after_days=90`）（`provenance_gc.py`） |
| A1 | `feedback` | 反馈采集通道（默认关闭）（`feedback.py`） |
| A2 | `stale_scan` | 确定性陈旧候选扫描（`dry_run=true`, `stale_age_days=180`，绝不自动纠错）（`stale_scan.py`） |
| A3 | `dedup` | 去重阈值配置化（`jaccard=0.6`, `hamming=5`，自适应默认关）（`dedup_policy.py`） |
| A4 | `fusion` | 融合后重排（`strategy=rrf`，可选 freshness/longtail/feedback）（`fusion_strategy.py`） |
| A5 | `review_queue` | 人审队列容量 / 老化 / 归档（`max_pending=5000`）（`review_queue.py`） |
| A6 | `judge_audit` | 判定审计（无 Key 记 `model_id=none`）（`judge_audit.py`） |
| A7 | `ingest_split` | 保守拆条增强（`clause_split_chars=1200`）（`ingest_split.py`） |

`hardening.yaml` 顶层 `enabled=false`、各子模块默认 false / 保守；`hardened_runtime.install()` 通过运行时装配替换 brain / bridge 单例，异常 fail-safe 回退；`hardening_daemon.py` 提供 `--forever` 离线周期治理（默认 `interval_seconds=3600`），`run_once()` 按开关调用 ttl_selfheal / outbox_guard / provenance_gc / stale_scan / review_queue（来源：`config/hardening.yaml`、`orchestrator/hardening/hardened_runtime.py`、`orchestrator/hardening/hardening_daemon.py`）。

> 口径说明：验证报告与部分设计文档写"hardening 17 模块"，实际是 **13 项隐患**（S1-S6/A1-A7），17 是新增源码 / 脚本文件数；`hardening_config.py` 明确"13 项阈值"（见第 9 节）。

---

## 5. 内部守护系统 Guardian

设计权威：`02-design/内部守护系统-设计-R1修订.md`（888 行、43 条 AC-G*）。Guardian 与记忆写入是两条路：只读观测或调整守护配置，绝不写记忆、改门控、绕过去重（来源：`AGENTS.md` 内部守护系统段）。

### 5.1 运行时装配 + 源码埋点双保险

用户拍板"两者都要"（来源：`02-design/内部守护系统-设计-R1修订.md` §1.1）：

- **源码埋点**：`mcp_server.py` 的 `_guard_observed` 装饰器（P3）贴在 `dispatch()` 上（P4）；未装守护时 `_guardian_hub=None` 判空直返、逐字等价原函数；观测代码异常全吞（来源：`orchestrator/mcp_server.py:27-42, 171-203`）。
- **运行时装配**：`mcp_server_guardian.py` 启动时调 `guardian_runtime.install(mcp_module=_mcp)`——① 建唯一 hub；② 注入同一 hub 到源码埋点 `set_observer(hub)` 并置 `runtime_observer_active=True`（运行时成为权威观察者，埋点让位）；③ 追加 4 个 TOOLS；④ 最外层装饰 `dispatch`；⑤ 启后台线程（来源：`orchestrator/guardian/guardian_runtime.py:84-168`）。装配结论打印到 stderr，不污染 MCP stdio 协议流（来源：`orchestrator/mcp_server_guardian.py:20-24`）。
- **仲裁**：`observe()` 中 `if not hub.runtime_observer_active` 时才由埋点记录（source=`instrumented`），运行时记录 source=`runtime`，保证一次调用一条观测（来源：`orchestrator/mcp_server.py:189-195`、`orchestrator/guardian/guardian_runtime.py:141-148`）。

### 5.2 observe 幂等

`GuardianHub.observe()` 是统一幂等入口（来源：`orchestrator/guardian/guardian_core.py:154-215`）：

- `enter_call()` 用 `contextvars.ContextVar("guardian_call_id")` 贯穿同一次逻辑调用；`observe()` 对无 ctx 的独立调用自分配 cid 并在 finally 中 reset，避免 cid 泄漏误杀。
- 幂等 ledger `_seen: OrderedDict[cid, ts]`（有界 `seen_max=256` LRU）：同 cid 已存在则 `move_to_end` 并直接 return，只落一条观测。
- 降采样 `sample_rate=1.0`（R1 全开）；`_build_record` 只存 `args_digest`（SHA256 前 16 位）+ `args_bytes`，args 原文永不入库；`redact()` 脱敏 `sk-*` / `Bearer` / `token|password|secret|api_key=<redacted>` / 长 hex。
- 观测异常全吞，只置 `_observer_degraded=True`，绝不改变业务返回与异常传播。

### 5.3 检测矩阵：error(E) / block(B1-B5) / loop(L1-L5)

热路径检测 `_evaluate_on_observation()`（来源：`orchestrator/guardian/guardian_core.py:307-415`）：

| 类别 | 触发条件（真实代码） | 抑制 |
|---|---|---|
| Error（E1/E2/unknown_tool） | `outcome∈{error, unknown_tool}` → `kind=error` incident；同指纹抑制窗口内累加 occurrences；≥5 次升 critical | `error.suppress_window_s=300` |
| **B1 调用超时** | `latency_ms > call_timeout_ms=3000` 且连续 `consecutive=2` 次 → incident | 连续性 + 抑制窗口 |
| **L1 同工具高频重复** | 窗口 `60s` 内同工具 `≥threshold=6` 次且同 digest 占比 `≥same_args_ratio=0.5` | `loop_exempt=[neuro_status, neuro_recall]` + 抑制 600s |
| **L4 重复 duplicate** | `neuro_remember` 同 digest 且非 error，窗口 `300s` 内 `≥threshold=3` | 抑制窗口 |
| **L5 调用成环** | 最近 `seq_len=6` 中周期 p∈{2,3} 连续重复 `min_repeats=3` 次 → `call_cycle` | exempt 工具不参与 |

采样信号检测 `sample_signals()`（来源：`orchestrator/guardian/guardian_core.py:417-524`）：

| 类别 | 触发条件（真实代码） |
|---|---|
| B2 锁持续占用 | `_probe_lock_once()`：`store._lock.acquire(False)` 连续 `lock_consecutive=2` 次失败且跨度 `≥lock_hold_s=20s` |
| B3 outbox 积压 / 停滞 | `pending ≥ outbox_max_pending=60` 或（最旧 `>outbox_stale_s=180s` 且近 180s 无 done） |
| B4 心跳缺失 | `now − last_heartbeat > miss_factor=2.0 × interval_s=10` |
| B5 待审积压 | `need_human ≥ review_backlog_max=30`，跨 `review_consecutive=2` 个采样周期 |
| L2 REDISTILL / L3 NEED_HUMAN | 从 `judge_audit_log` + `cortex_event_log` 读 anchor 计数，窗口 300s 内 `≥threshold=2`；**无审计数据标 `insufficient_signal`，不伪造 incident** |

引擎主动探活 `_probe_engines_once()`：只读 HTTP GET，未启用的引擎标 `not_enabled`，不发请求（来源：`orchestrator/guardian/guardian_core.py:563-586`）。

### 5.4 激进阈值（config/guardian.yaml 真实值）

R1 默认"激进全开"= 打开检测 + 调低阈值，但**保留全部七条误报抑制防线**（连续性 / 抑制窗口 / 白名单 / 容量上限 / 分位 / 最小样本比 / 跨周期）（来源：`02-design/内部守护系统-设计-R1修订.md` §0.3、`config/guardian.yaml`）。真实值（来源：`config/guardian.yaml`）：

```
observer: sample_rate=1.0, max_call_log=2000, redact=true
error:    suppress_window_s=300, max_message_chars=160, max_incidents=500
block:    sample_interval_s=10, call_timeout_ms=3000（原5000）, consecutive=2,
          lock_probe=true, lock_hold_s=20（原30）, lock_consecutive=2（原3）,
          outbox_max_pending=60（原100）, outbox_stale_s=180（原300）,
          review_backlog_max=30（原50）, review_consecutive=2
          active_probe.enabled=true, timeout_ms=1500
          heartbeat.enabled=true, interval_s=10, miss_factor=2.0
loop:     tool_repeat{60s, threshold=6（原12）, same_args_ratio=0.5}
          redistill{300s, 2（原3）}, need_human{300s, 2（原3）}
          duplicate_retry{300s, 3（原5）}, call_cycle{seq_len=6（原8）, min_repeats=3}
          suppress_window_s=600
security: require_reason=true, confirm_ttl_s=120
whitelist: tools=[4 个守护工具], loop_exempt=[neuro_status, neuro_recall]
```

阈值安全边界 `BOUNDS` 下限均 ≥ 安全值、绝不为 0：如 `tool_repeat.threshold ∈ [2,1000]`、`call_timeout_ms ∈ [500,60000]`、`lock_hold_s ∈ [5,300]`、`sample_rate ∈ [0.01,1.0]`（来源：`orchestrator/guardian/guardian_config.py:151-178`）。

### 5.5 RLock 串行化 SQLite

`GuardianHub._db_lock = threading.RLock()`（G8-1 根因修复）：后台守护线程（heartbeat / sample_loop / probe）与主线程 observe 共用同一 conn，单连接并发 execute/commit 会破坏事务状态并被 fail-safe 吞成漏观测；所有 conn 访问必须持此锁（来源：`orchestrator/guardian/guardian_core.py:111-116`）。覆盖点：observe 落库 + prune、_raise_incident upsert/find/prune/severity 升级、sample_signals 整段、heartbeat 写、incidents 查询、dispatch_guardian 工具分派（来源：`04-test/内部守护系统-独立对抗测试报告.md` §A3）。

### 5.6 四个守护工具：白名单 + 二次确认 + 审计

动作白名单三级（来源：`orchestrator/guardian/guardian_tools.py:19-34`）：

- 🟢 免确认（仍要 reason）：`ack_incident / resolve_incident / refresh / clear_counters`。
- 🟡 二次确认：`suppress_tool / pause_detector / resume_detector / set_threshold / set_heartbeat_enabled`。
- 🔴 一律拒绝并记审计：`purge_memories / delete_memory / write_memory / bypass_gate / drop_outbox / edit_obsidian / set_db_path / run_arbitrary_code / disable_judge_globally`。

`handle_action()` 流程（来源：`orchestrator/guardian/guardian_tools.py:254-312`）：RED / 未知动作 → `rejected: action_not_in_whitelist`；reason 缺失 → `reason_required`；🟢 直接执行；🟡 第一次 `confirm=false` 发 token（`secrets.token_hex(16)`，TTL=120s，一次性），第二次带 token 校验 action/target/params 一致且未过期后执行；`confirm=true`（布尔）非法，必须走 token。所有动作（含拒绝 / 待确认）写 `guard_action_log`，`_audit()` 返回 `audit_id`（来源：`orchestrator/guardian/guardian_core.py:789-825`、`guardian_tools.py:43-54`）。

### 5.7 fail-safe 与安全边界

- **装配 fail-safe**：install 任一异常 → 逐字还原 dispatch / TOOLS / observer，hub.install=`fail_safe`，保留 observer 且标志 False 让源码埋点兜底观测，业务返回不变（来源：`orchestrator/guardian/guardian_runtime.py:169-200`）。
- **uninstall 幂等**：还原 dispatch / TOOLS 对象身份、停线程、清 observer（来源：`orchestrator/guardian/guardian_runtime.py:203-223`）。
- **零污染**：`paths.db_path=""` 时复用注入的 `brain.store.conn`，绝不默认写 `data/` 或 `~/.neuro-brain`（来源：`config/guardian.yaml:9-10`、`orchestrator/guardian/guardian_config.py:300-306`）。
- **安全边界（硬保证）**：守护工具只写 `guard_*` 三表与 `op_state.guardian.*` 键；**绝不写 `memories / outbox / supersede_log / access_log / obsidian-vault`**；不中断业务调用（只检测 / 记录 / 报告，不 kill / abort / 回滚）；无 LLM Key 时如实标 `diagnosis_mode=mechanical_rules_only, llm_assisted=false`（来源：`orchestrator/guardian/guardian_tools.py` 模块 docstring、`guardian_tools.py:138-251`、`AGENTS.md` 红线）。

---

## 6. MCP 工具层

### 6.1 七个基础工具（mcp_server.py TOOLS 真实定义）

来源：`orchestrator/mcp_server.py:44-128`。

| 工具 | 关键入参 | 用途 | 返回（dispatch 真实行为，来源同文件 203-246） |
|---|---|---|---|
| `neuro_remember` | `content`(必填), `mem_type`(可选 8 类), `importance`(0~2,默认1.0) | 写入一条记忆，自动门控/去重/分类/分层 | `RememberResult` JSON：`status=stored/duplicate/rejected`、`mem_id`、`reason`、`mem_type`、`layers`；可选 `warning`（软钩子默认关） |
| `neuro_recall` | `query`(必填), `top_k`(默认12) | 检索记忆，RRF 融合 + 衰减 + 低分过滤 | 结果数组（id/score/type/layers/content），MCP 出口按 `token_budget=1800` 裁剪 |
| `neuro_correct` | `old_id`(必填整数), `new_content`(必填), `reason`(可选) | 用新事实修正旧记忆，保留审计链 | `RememberResult`；不存在时 `status=not_found` |
| `neuro_status` | 无 | 大脑状态与统计 | `degraded_mode` / `engines` / `db_path` + `store.stats()` |
| `neuro_submit_output` | `content`(必填), `project`, `mem_type`, `submit_to_curated`, `task_ref` | codex 完整输出回写：落库+摘要+总大脑审核+升级人审 | `SubmitAck` JSON（storage/summary/review/pending_id/errors/ok/degraded） |
| `neuro_get_guidance` | `task`(必填) | 正向拉取决策支撑（无推送） | `cycle_a_with_projects` 结果 + `source` + `push=false` |
| `neuro_ingest` | `items` 或 `content`(二选一), `mem_type`, `importance`, `project`, `source`, `max_items` | 用户资料入库：保守拆条→逐条主链→项目库→provenance，免审 | `IngestAck` JSON：stored/duplicate/rejected 计数 + 三向回执 + provenance，不回传全文 |

`neuro_remember` 返回含义：`stored`=已存入；`duplicate`=语义重复已合并并提升权重；`rejected`=噪音已拦截（来源：`AGENTS.md`）。

### 6.2 四个守护工具（guardian_runtime 装配追加）

来源：`orchestrator/guardian/guardian_runtime.py:29-67`、`AGENTS.md` 守护工具表。

| 工具 | 关键入参 | 用途 | 返回 |
|---|---|---|---|
| `neuro_guard_status` | `detail`(可选), `since`(可选) | 健康总览：health / install / observer_degraded / detector_coverage / threads / signals / incidents | `handle_status()`；`detail=true` 附最近 3 条 incident；诊断模式 `mechanical_rules_only` |
| `neuro_guard_incidents` | `kind`(error/block/loop/all), `state`(open/ack/resolved/suppressed/all), `severity_min`, `limit`(默认20上限100), `since` | 查错误/阻塞/循环事件（查询不改状态） | `{total, items, truncated}` |
| `neuro_guard_action` | `action`、`reason`(必填)、`confirm`、`target`、`params` | 守护处置唯一写入口（白名单+二次确认+全程审计） | `{applied|confirm_required|rejected, ..., audit_id}` |
| `neuro_guard_config` | `section`(可选) | 查看生效配置与阈值安全边界（只读） | `{version, sections, bounds, note}`；内嵌写键被 `rejected: read_only_tool` |

### 6.3 双入口

- 原入口 `python -m orchestrator.mcp_server`：暴露 7 基础工具；守护工具不暴露，系统行为逐字不变（来源：`AGENTS.md`、`mcp_server.py`）。
- 守护入口 `python -m orchestrator.mcp_server_guardian`：install 装配后暴露 **11 工具（旧 7 + 守护 4）**；真实 stdio 握手中 `tools/list` 顺序与调用已验证（来源：`orchestrator/mcp_server_guardian.py`、`04-test/从0全量验证报告-20261123.md` §三#10）。
- hardening 入口 `python -m orchestrator.mcp_server_hardened`：`enabled=true` 时替换 brain/bridge 单例，否则行为一致（来源：`orchestrator/mcp_server_hardened.py`）。

---

## 7. 部署形态

### 7.1 六容器拓扑（docker/docker-compose.full.yml）

```
                    宿主端口映射
  hindsight ── 8888(API)/9999(UI) ── neuro-hindsight（ONNX 本地，LLM=none）
       │                              volumes: hindsight-data
  lore-db（pgvector/pgvector:pg16）—— volumes: lore-db-data，healthcheck pg_isready
       │ depends_on: service_healthy
  lore ── 8765 ── neuro-lore（uvicorn lore.server.app:app，LLM/抽取/图谱全关）
       │
  mos-neo4j（neo4j:5.26-community）—— volumes: mos-neo4j-data，healthcheck cypher-shell
  mos-qdrant（qdrant/qdrant:latest）—— volumes: mos-qdrant-data（无健康探测；注释提及 start_period，但服务定义未实际配置）
       │ depends_on: neo4j=healthy, qdrant=started
  mos ── 8001 ── neuro-mos（uvicorn memos.api.server_api:app，Neo4j+Qdrant）
  
  网络：neuro-net（由 compose 自动创建，name: neuro-net，不再 external）
```
（来源：`docker/docker-compose.full.yml` 全文）

### 7.2 端口 / 卷 / 网络汇总

| 容器 | 镜像 | 宿主端口 | 数据卷 | 健康探测 |
|---|---|---|---|---|
| neuro-hindsight | `neuro-hindsight-full:latest` | 8888, 9999 | hindsight-data | 无（compose 未定义） |
| neuro-lore-db | `pgvector/pgvector:pg16` | 不映射 | lore-db-data | `pg_isready`（5s/3s/12 次） |
| neuro-lore | `lore-ready:latest` | 8765 | — | `/health`（10s/5s/6 次） |
| neuro-mos-neo4j | `neo4j:5.26-community` | 不映射 | mos-neo4j-data | `cypher-shell 'RETURN 1'` |
| neuro-mos-qdrant | `qdrant/qdrant:latest` | 不映射 | mos-qdrant-data | 无（镜像无探测工具） |
| neuro-mos | `neuro-mos-full:latest` | 8001 | — | `/docs`（10s/5s/6 次） |

前置条件：需本地已有 3 个自构建镜像（neuro-hindsight-full / lore-ready / neuro-mos-full），其余由 compose 自动拉取；一条命令 `docker compose -f docker/docker-compose.full.yml up -d` 从零拉起 6 容器（来源：`docker/docker-compose.full.yml` 头部注释、`神经元大脑B版-现有功能完整讲解.md` §6）。

### 7.3 Python 运行时

`pyproject.toml`：`name=neuro-orchestrator`、`version=0.1.0`、`requires-python=">=3.10"`、`dependencies=[]`（核心零第三方依赖）、`neuro = orchestrator.cli:main` 控制台脚本（来源：`pyproject.toml`）。独立对抗报告实测 `.venv/bin/python` 为 3.11.1、MCP SDK 2.3.0、PyYAML 可用、pytest 未安装（验收脚本用标准库 `unittest`）（来源：`02-design/内部守护系统-设计-R1修订.md` 头部、`04-test/内部守护系统-独立对抗测试报告.md` 头部）。

### 7.4 配置体系

| 配置 | 作用 | 来源 |
|---|---|---|
| `config.py` | 所有降噪阈值、5 引擎开关、降级判断（dataclass） | `orchestrator/config.py` |
| `guardian.yaml` | 守护唯一阈值来源（R1 激进全开） | `config/guardian.yaml` |
| `hardening.yaml` | 13 项补强阈值（默认全关 / 保守） | `config/hardening.yaml` |
| `lifecycle.yaml` | TTL 90/120、judge 预算/置信度、output_review 策略 | `config/lifecycle.yaml` |
| `kb_manager.yaml` | KB 独立管理者 TTL / 提炼 / 调度策略 | `config/kb_manager.yaml` |
| `projects.yaml` | 项目↔库映射、隔离键、写权限、全局精选层 | `config/projects.yaml` |
| `project_cortex.yaml` | 项目大脑认领 / 提交 / 并行策略 | `config/project_cortex.yaml` |
| `whitelist.yaml` | 采集白名单（仅 `www.workbuddy.cn/space/d/`、限速 2s、禁 login/pay/admin） | `config/whitelist.yaml` |
| `extensions.yaml` | 采集 / 生命周期 / 精选 / 验证的逐步开关（默认全关） | `config/extensions.yaml` |

---

## 8. 真实验证结论摘要（验证证据）

> 以下均为 `04-test/` 报告的**验证证据**（实测数字），不是设计目标；无 LLM Key 相关降级均如实标注、不计 SKIP。

### 8.1 全量验证（来源：`04-test/从0全量验证报告-20261123.md`）

| 指标 | 真实验证数字 |
|---|---|
| 执行脚本 / 实验总数 | **32 项**（29 个 demo 脚本 + 自建 MCP 握手 + compileall + 容器内健康复核） |
| PASS / FAIL / 超时 | **30 PASS / 1 脚本级 FAIL（AC-V5-2 性能子项，历史归档为诚实边界）/ 1 超时（Guardian A1 压测，见 BUG-01）/ 0 SKIP** |
| 断言 | 累计 **700+ 断言**，FAIL 断言仅 2 条（均非产品功能缺陷） |
| 环境满血 | **6 容器全部 Up**；三引擎健康端点 **200/200/200**；真实投递 **200/201/200**（hindsight/lore/mos）；容器内 qdrant/neo4j/lore-db 健康确认 |
| 生产数据零污染 | `data/` 首尾哈希 `fb20c4e9…` 一致；中途 BUG-01 遗留的临时 memory.db 已清理、主理人复验 |
| 12 大模块 | 核心编排、六道降噪、五引擎投递、生命周期、输出回写、用户入库、项目大脑、hardening、Guardian、MCP 双入口、SDK 校验、稳定性并发全部实测通过 |

### 8.2 逐模块关键数字（来源：同报告 §三）

| 模块 | 验证脚本证据数字 |
|---|---|
| 六道降噪 | 门控 7 类噪音全 rejected；去重扰动 identical/upper/pad/punct → duplicate；回归零差异 |
| 生命周期 | `review_call_count=1`（幂等）；compress 90d / delete 120d；全局精选跳过 TTL |
| 输出回写 | `20/20 + 47/47`；三级裁决 / 风险分级 / 高危人审 / 注入防护 |
| 用户资料入库 | `24/24 + 29/29`；保守拆条 / 幂等 / provenance / ACCEPTED_DIRECT / 零污染 |
| 项目大脑 | `31+44+30+63+9 = 177` 断言全 PASS |
| hardening | `52/52 + 70/70`；红线零触碰；默认全关 opt-in |
| Guardian | `43/43 + 49/49`；并发零漏记 / 幂等 / 越界拒绝 / 双保险仲裁 |
| MCP 双入口握手 | 原入口 **7 工具**、守护入口 **11 工具**；initialize 协议 `2025-11-25`；两类工具真实调用 |

### 8.3 稳定性与并发（来源：同报告 §四）

| 实验 | 真实数字 |
|---|---|
| 重复运行 20 次 | `all_ok=True`，DB 4096→4096，`db_growth_bytes=0` |
| 高并发写入 100 workers | `error_count=0, stored_count=100, db_rows=100, integrity=ok`（零冲突 / 零漏记） |
| 去重竞态 50 workers 同内容 | `stored=1, duplicate=49, rejected=0, error_count=0`（理想值） |
| 长时间内存 30 轮×50 次 | `rss_kb_first=36016, rss_kb_last=36016, rss_growth_kb=0`（零增长） |

### 8.4 Guardian 独立对抗（来源：`04-test/内部守护系统-独立对抗测试报告.md`）

| 项 | 真实验证数字 |
|---|---|
| 对抗脚本总断言 | **50/50 PASS，0 FAIL，EXIT=0**（耗时 730.7s） |
| 竞态根治（关键） | 8 线程×200 次×10 轮 = **16000 次**并发 dispatch，`db=16000/16000`，SQLite 事务异常 0，降级 0，persist_fail 0（不是靠调低概率掩盖） |
| verify_guardian 连续复跑 | **15/15 次均 43/43 PASS** |
| 四类检测 | B 节 24/24（监听/报错/阻塞 B1-B5/循环 L1-L5/误报防线逐类触发+不触发）；C 节 9/9（白名单/二次确认/安全边界）；D 节 9/9（握手 11 工具/双保险仲裁）；E 节 8/8（回归/零污染） |
| RLock 开销 | 真实锁 vs 空锁 `ratio=1.00×`（N=500），锁本身开销可忽略 |
| 缺陷清单 | 阻断 0 / 严重 0 / 一般 0 / 边界 0（本次复验未发现真实产品缺陷） |

### 8.5 已如实标注的边界 / 缺陷（来源：同两份报告）

- **BUG-01（测试资产缺陷，非产品功能缺陷）**：`verify_guardian_adversarial.py` A1 压测规模失控（10 轮×8 线程×200 次 + 2 个无节制后台线程争用同一 RLock）超时 EXIT=124，SIGKILL 遗留 `data/memory.db`（106KB，仅 2 条 guardian 心跳键）；排除法分段 A3A4BCDE 12s 内 49/49 PASS 且零污染。建议参数化压测规模、后台线程受控循环、安装退出钩子（只报不改）。
- **已知边界 AC-V5-2**：`verify_r2_fix` 34/35，唯一 FAIL 为性能子项（indexed 未达 ≤full×2），判定结果 True/True 一致，正确性无问题，历史已归档为诚实边界。
- **submit_output 夹具**：`verify_fullblood_adversarial` 子项 `ok=False` 为脚本内 fake bridge 返回 dict 触发 `asdict()` TypeError（测试夹具错误）；真实调用返回正常 JSON。
- **SDK 清单 N/A**：项目用 MCP SDK 2.3.0 而非 CodeBuddy Agent SDK，按清单记 N/A 不虚构；仍执行 compileall（EXIT=0）、红线哈希白名单、配置完整性等确定性兜底校验。

---

## 9. 文档与源码不一致 / 源码可疑之处（如实列出）

1. **工具数量口径不一致**：`ARCHITECTURE.md` §二（"4 个 neuro_* 工具"）、`PRINCIPLES.md` 第 0 层、`神经元大脑B版-现有功能完整讲解.md` §2.1 仍按"4 工具"描述；实际 `mcp_server.py::TOOLS` 为 **7 工具**（新增 `neuro_submit_output / neuro_get_guidance / neuro_ingest`），`AGENTS.md` 已更新为 7+4。`AGENTS.md` §沿革也记载"R1 之前标题为 6 个工具（表格 6 行）"的历史落差。
2. **HMAC 签名 vs 普通 SHA256**：`02-design/架构设计文档.md` §0/§4.5 规划呈递用 `HMAC 签名 + anchor_hash` 零信任上报；实际 `brain_hub.py::present/verify` 用普通 `SHA256(content|env|anchor.digest)`，源码中未见 HMAC 密钥参与签名。（来源：`orchestrator/brain_hub.py:31-32,106,114`）
3. **`pending/rejected` DB 状态未落地**：架构设计 v3.0 §4.4 说 `memories.status` 增 `pending/rejected`；实际 `store.py::SCHEMA` 只定义 `active/superseded/archived`（`store_kb.set_memory_status` 另允许 `compressed/deleted`），`brain_hub._pending` 只是**内存 list**，不落库。（来源：`orchestrator/store.py:25`、`orchestrator/brain_hub.py:69`）
4. **90 天压缩是否产摘要，两套实现语义不同**：`kb_manager.yaml` 注释与 `kb_manager.py` 明确 90 天"纯归档待审、**此时不生成摘要**"；而 `lifecycle.py::dispose("compress")` 会 `_summary_for_mem` 生成摘要并 `_upload_summary` 入项目库，`02-design/新增功能工作原理说明.md` 模块6 与 `02-design/项目级向量知识库与记忆生命周期设计.md` 也写"摘要入项目库"。本文按用户裁决口径以"不新增摘要"为准，但如实标注 `lifecycle.py` 仍保留生成摘要的历史路径。
5. **"hardening 17 模块"口径**：`04-test/从0全量验证报告` §一/§三 与 `02-design/内部守护系统-设计-R1修订.md` §0.3 写"hardening 17 模块 / 17 项"；实际 `hardening_config.py` 明确"**13 项阈值**"（S1-S6 六项 + A1-A7 七项），17 是新增源码 / 脚本文件数。
6. **分类类型数口径**：`PRINCIPLES.md` / `神经元大脑-融合统一完整文档.md` 说"分成 10 类"；实际 `router.classify_type()` 只用 7 组关键词 + 默认 `fact`（共 8 种可产生类型），`route_map` 虽有 10 项（含 `experience`/`reference`），但 `classify_type()` 从不产生 `experience`/`reference`。（来源：`orchestrator/router.py:15-31`、`orchestrator/config.py:59-70`）
7. **守卫阈值 `observer.max_call_log` 的死分支（源码可疑）**：`guardian_tools._execute_action()` 有 `set_threshold` 命中 `observer.max_call_log` 时同步 deque.maxlen 的分支；但前置校验 `key not in BOUNDS and key not in BOOL_KEYS` 会先拒绝该键（BOUNDS 仅含 `observer.sample_rate`、不含 `observer.max_call_log`），故该分支经工具调用不可达。建议将该键纳入 BOUNDS 或删除死分支。（来源：`orchestrator/guardian/guardian_tools.py:209, 240-242`、`orchestrator/guardian/guardian_config.py:153-171`）
8. **去重候选只取 active**（设计取舍，需留意）：`store.all_fingerprints()` 默认 `status="active"`，`superseded` / `archived` 记忆不参与去重；被纠正或归档过的旧内容理论上可被重新写为 active 新记忆。源码中未见针对该情形的额外约束。（来源：`orchestrator/store.py:145-149`、`orchestrator/brain.py:49`）
9. **`combined` 分被两次使用**（实现细节）：本地召回候选分 `combined = sim×0.6 + tw×0.4` 作为 `score_provider` 传入 `rrf_fuse()`，后者又做 `fused×0.7 + local×0.3`；即本地语义分在"粗召回排序"和"融合加权"中都被消费。多源 rankings 传入时，仅 local 一路有 score_provider 加成，其他源按纯 RRF 计分——此为当前实现结构，非缺陷但需读者知晓。（来源：`orchestrator/brain.py:98-102`、`orchestrator/fusion.py:27-30`）
10. **v3.0 完整网关未编码**：`02-design/架构设计文档.md` 规划的网关 8 模块（`cortex.py` / `distill.py` / `brain_server.py` / `gateway_mcp_server.py` 等）、UDS 进程通信与 5 工具网关入口，源码中未见实现；现有 `brain_hub.py` 是其简化可运行版（同进程、无 UDS）。`神经元大脑B版-现有功能完整讲解.md` §9.2 已如实标注"设计待编码"。（来源：`02-design/架构设计文档.md` §4、`神经元大脑B版-现有功能完整讲解.md` §9.2）

---

> **文档定位说明**：本文为"框架·原理·工作过程"的忠实系统说明，技术细节以源码为准，验证数字以 `04-test/` 报告为准。凡源码与文档冲突处，已在第 9 节如实列出，不静默抹平。
