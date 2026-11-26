# 年轮：存储容器分类与内容详解

> **范围**：本项目所有"装数据的地方"——共 **7 大类存储容器**，逐一说明装什么、怎么实现、负责什么功能。
> **2026-11-22 更新**：原第 6 版的"知识库"因落点在 `/tmp` 临时目录、未计入容器；本次已将其落地为**项目内物理常驻容器**（第 ⑦ 类），真实落盘于 `data/knowledge-base/`。
> **真实性声明**：所有表结构来自源码（`orchestrator/*.py`），所有卷挂载来自 `docker/docker-compose.full.yml`，所有行数/库大小/扩展名来自 2026-11-22 真实容器探测（`psql` / `cypher-shell` / `docker exec`）。无法直接复查的项明确标注。
> **阅读约定**：英文单词/缩写首次出现即标注中文，如 `SQLite（结构化查询语言轻量数据库）`、`WAL（预写日志）`。

---

## 总览：7 大类存储容器

| 类别 | 容器/文件 | 技术 | 装什么 | 状态 |
|---|---|---|---|---|
| ① 中枢主库 | `~/.neuro-brain/memory.db` | SQLite + WAL | 统一记忆、指纹、审计、队列、TTL | 真实运行中 |
| ② 多环境库 | `~/.neuro-brain/envs/*.db` | SQLite（每环境独立） | 5 个环境大脑各自记忆 | 按需创建 |
| ③ 巩固层存储 | `hindsight-data` 卷 | 嵌入式 PostgreSQL 18.1 | Hindsight 事实/经历记忆 | 真实运行中 |
| ④ 图谱层存储 | `lore-db-data` 卷 | PostgreSQL 16 + pgvector | lore 实体/关系/向量 | 真实运行中（29 表） |
| ⑤ 调度层存储 | `mos-neo4j-data` + `mos-qdrant-data` 卷 | Neo4j 图库 + Qdrant 向量库 | MemOS 图结构 + 向量 | 真实运行中（当前空） |
| ⑥ 文件投影层 | Obsidian vault / lore-kb | Markdown 文件 | 只读记忆视图、外化文档 | 真实生成 |
| ⑦ 知识库常驻层 | `data/knowledge-base/` | 本地文件系统（.node.json） | 项目隔离的知识节点、溯源、全局精选 | **物理常驻（新增）** |

> 另外还有 3 个"桥接/暂存"逻辑容器（扩展新增的 `kb_staging` 采集暂存、`kb_provenance` 溯源、`tombstone` 墓碑），它们**物理上在第 ① 类主库里**，是表不是独立文件——见 1.2。第 ⑦ 类是它们的**文件侧落点**（剪藏文档本体），二者配合构成完整知识库。

---

## ① 中枢主库：SQLite（`memory.db`）

### 装什么
整个系统的**权威数据源（source of truth）**——所有记忆先落这里，再去外部引擎。默认路径 `~/.neuro-brain/memory.db`（可用环境变量 `NEURO_DB_PATH` 覆盖；演示环境在 `demo/.demo_home/memory.db`）。

### 怎么实现
`orchestrator/store.py` 的 `MemoryStore` 类，用标准库 `sqlite3`，开启三项关键参数：
```
PRAGMA journal_mode=WAL       # 预写日志：读写并发不互相阻塞
PRAGMA synchronous=NORMAL     # 正常同步：性能与安全的平衡
PRAGMA busy_timeout=5000      # 写锁等待 5 秒，防 "database is locked"
```
落盘即永久，无需外部服务、无需 Key。

### 9 张表（逐表职责）

**原有 5 表 + 1 虚拟表：**

| 表 | 装什么 | 关键字段 |
|---|---|---|
| `memories` | 主记忆表：一条记忆的全部元数据 | `exact_hash`（精确哈希，唯一）、`simhash`（64位指纹）、`content`（正文）、`mem_type`（类型）、`layers`（投给哪些引擎的 JSON）、`quality`（质量分）、`importance`（重要性）、`status`（状态）、`last_access`（最后访问）、`access_count`（访问次数） |
| `access_log` | 每次检索命中的访问日志 | `mem_id`、`query`（查询词）、`at`（时间） |
| `supersede_log` | 纠错审计链：旧事实→新事实 | `old_id`、`new_id`、`reason`、`at` |
| `outbox` | 投递失败重试队列 | `layer`（引擎）、`payload`（内容）、`status`、`attempts`（重试次数）、`next_retry` |
| `memories_fts` | FTS5（全文检索）虚拟表，加速检索 | 由触发器自动同步 `memories.content` |

`memories.status` 有 5 个取值：`active`（活跃，参与检索）、`superseded`（已被纠错废弃）、`archived`（衰减归档）、`compressed`（90 天压缩）、`deleted`（120 天人审删除）。`active_rows()` 只取 `active`，所以后三种状态自动退出检索面。

**扩展新增 4 表**（`store_kb.py`，物理上仍在同一 `memory.db`）：

| 表 | 装什么 | 关键字段 |
|---|---|---|
| `lifecycle_review` | TTL 生命周期审核状态 | `mem_id`、`state`（`pending_review` 压缩待审 / `delete_candidate` 删候选）、`verdict`、`reviewer`、`last_access_at` |
| `kb_staging` | 网络采集暂存 + 幂等去重 | `project`、`source_url`、`content_hash`、`clean_text`、`state`、`UNIQUE(project, content_hash)`（幂等键） |
| `kb_provenance` | 溯源：无来源不入库 | `entry_id`、`project`、`source_url`、`content_sha256`、`node_id`、`judge_verdict`、`node_state` |
| `tombstone` | 删除/压缩审计链（墓碑） | `mem_id`、`action`（compress/delete）、`reason`、`reviewer`、`deleted_at` |

### 真实状态（2026-11-22 探测）
`~/.neuro-brain/memory.db` 实测：4 张基础表（memories / sqlite_sequence / access_log / supersede_log），`memories` 1 行、`access_log` 1 行、`supersede_log` 0 行。
> **诚实说明**：这个家目录主库是**早期基础库**，没有 `outbox` / `memories_fts` / 4 张扩展表——因为这些表由**新连接**在 `MemoryStore.__init__` 或 `store_kb.create_tables()` 时按需创建。验证脚本用的是 `/tmp` 前缀的新库（那里 9 张表齐全、85 断言全绿）。老库零迁移、需要时新表自动补建，符合"数据平滑"铁律。

---

## ② 多环境库：每环境独立 SQLite

### 装什么
5 个"环境大脑"各自的记忆，物理隔离：
- `chat`（聊天）、`decision`（决策）、`exec`（执行）、`collect`（信息收集）、`global`（共享）。

### 怎么实现
`orchestrator/hub_config.py`：`HubConfig.db_root`（默认 `~/.neuro-brain/envs`，可用 `NEURO_HUB_DB_ROOT` 覆盖），`db_path_for(env)` 返回 `<root>/<env>.db`。通过临时切换 `NEURO_DB_PATH` 环境变量实例化各自独立的 `NeuroBrain`——各环境一个 `memory.db` 结构的库。

第 6 实体"总大脑"（Cortex，`brain_hub.py`）**不持有任何环境库句柄**，只做广播/核验/融合/审核。隔离命门可观测断言：`status().holds_env_db_handle == False`。

### 真实状态
`~/.neuro-brain/envs/` 当前**未初始化**——环境库按需创建（首次向某环境写记忆时才生成 `chat.db` 等）。这是设计行为，非缺失。

---

## ③ 巩固层存储：Hindsight（嵌入式 PostgreSQL）

### 装什么
Hindsight 的**事实/经历记忆**——它的观察层（observations）与心智模型（mental models）。零 Key 模式下用 ONNX（开放神经网络交换格式）本地向量，不做 LLM 事实抽取。

### 怎么实现
不是外部 PostgreSQL 服务，而是 Hindsight 自带的**嵌入式 PostgreSQL**，数据目录挂载到卷 `hindsight-data:/home/hindsight/.pg0`。

真实实例配置（`instance.json`，容器探测）：
```
database = hindsight,  username = hindsight,  port = 5432,
version  = 18.1.0,  data_dir = /home/hindsight/.pg0/instances/hindsight/data
```
向量配置（compose 环境变量）：`embeddings_provider=onnx`、模型 `minilm-onnx`（量化版）、384 维、mean pooling；`reranker=rrf`；`LLM provider=none`（零 Key）。

### 真实状态
API `http://localhost:8888`（UI 9999）健康 200；验证报告记录过真实建 bank、写入、语义检索命中（semantic score 0.34）。卷中 `pg0/instances/hindsight/data` 目录存在且持久。

---

## ④ 图谱层存储：lore（PostgreSQL 16 + pgvector）

### 装什么
lore 的**实体、关系、双时态（bitemporal）事实**及其向量。这是五个引擎里表结构最完整的一个。

### 怎么实现
独立容器 `neuro-lore-db`，镜像 `pgvector/pgvector:pg16`，数据库 `lore`，数据卷 `lore-db-data:/var/lib/postgresql/data`。lore 服务（`lore-ready:latest`，端口 8765）通过 `DATABASE_URL` 连接它。

### 真实内容（2026-11-22 探测）
- **29 张表**（`public` schema），关键表：`memories`、`entities`、`relationships`、`entity_mentions`、`memory_supersessions`、`relationship_supersessions`、`retrieval_events`、`retrieval_profiles`、`audit_log`、`review_decisions`、`retention_policies`、`workspaces`、`users`、`api_keys`、`schema_migrations` 等。
- **pgvector 扩展已安装**（`vector`），库大小约 **9.7 MB**。
- 行数：`memories` 1 行，其余多为 0（验证写入过 1 条）。
- 零 Key 配置（compose）：`LORE_ENRICHMENT_ENABLED=false`、`LORE_FACT_EXTRACTION=false`、`LORE_CLASSIFY=false`、`LORE_KNOWLEDGE_GRAPH=false`——高级语义功能关闭，属预期降级。

---

## ⑤ 调度层存储：MemOS（Neo4j 图库 + Qdrant 向量库）

### 装什么
MemOS 的**多类型记忆**（文本记忆 `text_mem`、活动记忆 `act_mem`、参数记忆 `para_mem`）与**技能结晶**——图结构放 Neo4j，向量放 Qdrant。

### 怎么实现
两个独立后端容器 + MemOS 服务：
- `neuro-mos-neo4j`（镜像 `neo4j:5.26-community`），数据卷 `mos-neo4j-data:/data`，Bolt 协议 `bolt://neuro-mos-neo4j:7687`。
- `neuro-mos-qdrant`（镜像 `qdrant/qdrant`），数据卷 `mos-qdrant-data:/qdrant/storage`，HTTP `http://neuro-mos-qdrant:6333`。
- `neuro-mos`（`neuro-mos-full:latest`，端口 8001）通过 `NEO4J_*` / `QDRANT_*` 环境变量连接两者。

### 真实状态（诚实边界）
- Neo4j：容器内 `cypher-shell` 实测 `MATCH (n) RETURN count(n)` = **0**——图里当前无节点。
- 验证报告记录过：Neo4j/Qdrant 建集合成功（`neo4j_vec_db` 集合）、27 个 REST API。
- Qdrant 容器**无 curl/wget/python**，端口未映射到宿主机，本次无法直接复查集合明细——以历史验证记录为准，如实标注。
- 零 Key 配置：`OPENAI_API_KEY=EMPTY`、`ENABLE_INTERNET=false`、`HF_HUB_OFFLINE=1`；模型名虽配置 `gpt-4o-mini` / `text-embedding-3-small`，但因占位 Key 不做真实语义写入——故读回为空（PATCH-REPORT 已如实标注）。

---

## ⑥ 文件投影层：Obsidian vault + lore-kb（Markdown）

### 装什么
记忆的**只读人类可读视图**——不是权威数据源，而是从 SQLite 单向投影出来的 Markdown 文件。

### 怎么实现
`brain.py::snapshot_to_vault()` 把 `active` 记忆按类型分组，生成到 `vault_path`（默认 `~/.neuro-brain/obsidian-vault`，可用 `NEURO_VAULT_PATH` 覆盖）的三个子目录：
```
01-海马体-事实/     fact.md / temporal.md / experience.md
02-皮层-心智模型/   decision.md / entity.md / feedback.md / preference.md / skill.md
03-索引/            MEMORY-INDEX.md（总索引表）
```
每个文件开头写"本文件由 Neuro-Orchestrator 自动生成，人工修改将在下次快照被覆盖"——**单向投影**，防止人工编辑回写污染数据库。lore-kb 的外化也随此投影生成（本环境为逐条 Markdown 罗列，非提炼摘要）。

### 真实文件（演示环境 `demo/.demo_home/vault/`）
9 个 Markdown 文件真实存在。样例 `fact.md` 内容：
```
# fact 记忆（引擎投影 · 只读）
> 本文件由 Neuro-Orchestrator 自动生成，人工修改将在下次快照被覆盖。
- [id:4] 用户决定改用 Memcached 作为会话存储（替代 Redis）
  - 质量 0.5589 · 层 [] · 访问 1 次
```

---

## ⑦ 知识库常驻层：`data/knowledge-base/`（物理常驻容器）

### 装什么
项目级知识库的**文件侧落点**——按项目隔离组织的两类内容：
- 剪藏/文档节点（`.node.json` 文件）：网页剪藏、上传文档的元数据与正文，每个文件即一个"节点"。
- 目录即隔离边界：根 folder、项目 folder、三个子 folder（原始剪藏 / 提炼摘要 / 溯源清单）、全局精选层。

### 怎么实现
`orchestrator/kb_container.py` 统一定义常驻路径逻辑：
- 根目录：`data/knowledge-base/`（相对项目根 `/workspace/neuro-brain`），可用环境变量 `NEURO_LIBRARY_ROOT` 覆盖。**真实落盘在项目内，不再是 `/tmp` 临时目录**。
- `ensure_kb_root()` / `project_folder(slug)` / `init_kb_containers(projects_cfg)` 负责建根、建项目目录、幂等初始化。
- 节点文件由 `library_bridge.LocalFSBackend` 的 `clip` / `upload` 生成，`node_id` = `n_` + 内容 SHA-256 前 12 位（稳定幂等键）。
- 检索 `search(query, targets)` 遍历 `targets` 指定的项目目录做确定性检索——`targets` 就是隔离边界。

> **为什么之前没统计它**：旧版 `LocalFSBackend` 默认 root 是 `/tmp/neuro-library`（临时目录，重启易失、非本项目内），且真实资料库云端未连接、`projects.yaml` 里 `folder_node_id: "待建"`。按"本项目内常驻物理容器"的定义它不满足。2026-11-22 本次已落地为项目内常驻容器，故新增为第 ⑦ 类。

### 真实目录树（2026-11-22 探测）
```
data/knowledge-base/
├─ NeuroBrain项目库/
│  └─ api-microsaas-chrome/
│     ├─ 原始剪藏/   ← n_3165209240c4.node.json（种子节点）
│     ├─ 提炼摘要/
│     └─ 溯源清单/
│  └─ _全局精选/     ← 全局精选层（只读回灌源）
├─ api-microsaas-chrome/   ← LocalFSBackend 扁平检索落点（同一节点副本）
└─ 全局精选/               ← _safe_name 剥离下划线后的落点
```

### 种子节点内容（诚实标注）
`n_3165209240c4.node.json` 在两处真实副本，内容：
```
title        = "API微SaaS与Chrome插件_国内一人Agent落地深度调研"
source_url   = https://www.workbuddy.cn/space/d/<WORKBUDDY_RESOURCE_ID>?source=3
is_seed      = true
full_text_fetched = false
source_mark  = source_seed
```
> **诚实说明**：这是**种子占位元数据，不是联网抓取的全文**。样例页需登录，本环境未抓全文、未连真实资料库——节点仅登记来源 URL / 标题 / 抓取时间 / 来源标记。真实全文需后续注入资料库凭证后采集。

### 真实状态（9/9 自验证通过）
- 常驻根目录在项目内、非 `/tmp`；6 个目录结构齐全；
- `search(targets=[项目A])` 命中 1、`search(targets=[其它项目])` 不命中（项目隔离成立）；
- 重复执行 init 幂等（不产生重复节点）；新进程解析同一常驻路径、数据仍在（持久性成立）。

### 2026-11-22 新增：知识库独立管理者（`orchestrator/kb_manager.py`）

此前第 ⑦ 类容器只有"存/取"（`library_bridge.search/clip/upload`），**没有专属生命周期管理者**——过期删除/压缩只作用于第 ① 类主库的 `memories` 表（`lifecycle.py`），`.node.json` 节点自身没有 TTL。本次为第 ⑦ 类容器补上独立管理者（纯加法，不改任何现有模块）：

> **三条边界严格解耦**（用户 2026-11-22 明确纠正）：精简提炼是**独立功能**（自动 + 手动），90/120 天只处理**长期未访问内容**。

| 能力 | 实现 | 说明 |
|---|---|---|
| 访问追踪 | `touch(node_id)` | 刷新 `last_access`、`access_count+1`，同步扁平检索副本 + 层级副本 |
| **精简提炼（独立功能）** | `distill(node_id)` / `distill_pending()` | 随时对节点做摘要，写入"提炼摘要"子目录，原节点**仍 active、仍在检索里**；自动（入库/tick 批量）+ 手动（指定节点）两种触发；有 judge 走语义摘要（稳定前缀 + untrusted tail），无 judge 走**抽取式**并如实标注 `[自动压缩摘要·抽取式·非LLM]` |
| **90 天压缩归档（待审，不产摘要）** | `compress_once(now)` | 未访问 ≥90 天 → `state=compressed` + `pending_review` 后审抽检、退出主检索、正文保留；**不生成摘要**——此前已 distill 的只关联引用 `summary_node_id`，无摘要则跳过 |
| 过期机制（120 天） | `expire_once(now)` → `confirm_delete(id, reviewer)` | ≥120 天 → `delete_candidate`（幂等、**绝不自动删**）；必须人终审 `confirm_delete` 才置 `deleted`，默认 `delete_erase_text=false` 保留正文可恢复 |
| 后审 / 驳回 | `review_compression()` / `reject_candidate()` | 压缩抽检通过=keep / 驳回=恢复 active；删除候选驳回=刷新时钟回 active |
| 审计 | `audit_log()` | `root/_kb_audit/audit.jsonl`，含 action/node/reviewer/reason/time，可按节点/动作过滤；action 含 `distill / compress / delete_*` |
| 可观测 | `status()` | 节点数、各状态计数、审计条数、配置快照 |

- **状态机**：
  - 提炼（独立）：`active --distill--> active（+摘要节点）`，不改变生命周期；
  - 90 天：`active --≥90d--> compressed[pending_review] --抽检--> keep / active`（不产摘要）；
  - 120 天：`active|compressed --≥120d--> delete_candidate --人终审--> deleted / --驳回--> active`。
- **豁免**：全局精选层（长期复用）与摘要节点（防蒸馏/压缩链）默认跳过 TTL；老节点缺生命周期字段按默认处理、不强制回写老结构。
- **配置**：`config/kb_manager.yaml`——`compress_after_days: 90` / `delete_after_days: 120` / `delete_erase_text: false` / `auto_distill_enabled: true` / `distill_batch_limit: 20`；自动调度默认全关（`auto_schedule_enabled: false`），需 `demo/kb_manager_cli.py --forever` 显式启动才有后台循环。
- **入口**：`demo/kb_manager_cli.py`（`--status` / `--tick`〔先自动提炼再归档/过期〕/ `--distill <节点>` / `--distill-pending` / `--confirm-delete` / `--reject` / `--forever`）。
- **验证**：编码者自检 30/30；独立对抗测试 63/63（含独立提炼契约、90 天纯归档不产摘要、已有摘要关联引用等）；全套旧脚本零退化。

> **诚实边界**：judge 语义提炼为本地 mock callable（非真实 DeepSeek，本环境无 Key）；默认 `judge=None` 为抽取式降级，不伪造 LLM 摘要。真实资料库账号 / 真实 DeepSeek 均未测（无凭证）。`--forever` 长时循环未做小时级实测。

---

## 数据如何在这 7 类容器间流动

```
Codex 写入
   │
   ▼
【① 中枢主库 memory.db】← 权威数据源，先落这里（门控/去重/分类）
   │ 按记忆类型精准投递（不广播）
   ├→【③ Hindsight 嵌入式 PG】事实/经历
   ├→【④ lore PG+pgvector】实体/关系/双时态
   ├→【⑤ MemOS Neo4j+Qdrant】技能/多类型记忆
   └→【⑥ Obsidian/lore-kb】单向 Markdown 投影（只读）

【② 多环境库】5 个独立 DB，总大脑只审核不持句柄
   │ 双循环 A/B：呈递核验 → 审核落库

扩展新增：
   网络 →【kb_staging 暂存 + kb_provenance 溯源（表，在 ① 里）】
        →【⑦ 知识库常驻容器 data/knowledge-base/（.node.json 文件）】
   90/120 天 →【lifecycle_review + tombstone】TTL 生命周期
```

**关键设计**：① 是唯一权威源；③④⑤ 是专业分馆（各自擅长一类）；② 是环境隔离；⑥ 是只读视图；⑦ 是知识库的文件侧物理落点（项目隔离的常驻容器）。扩展的结构化表在 ①、文件本体在 ⑦，二者配合，不另起炉灶。

---

## 诚实边界汇总

1. **家目录主库是早期库**：`~/.neuro-brain/memory.db` 只有 4 张基础表、无 outbox/FTS/扩展表——新表按需在新连接创建，老库零迁移（数据平滑）。完整 9 表的库在验证用的 `/tmp` 临时库。
2. **多环境库未初始化**：`envs/` 当前为空，按需创建。
3. **MemOS 存储当前为空**：Neo4j 0 节点、Qdrant 集合无法直接复查（无客户端工具、端口未映射），以历史验证记录为准。
4. **零 Key 预期降级**：三引擎高级语义功能（事实抽取/图谱/LLM 生成）关闭，不影响存储/检索/去重/路由/投递。
5. **库侧淘汰非物理删除**：资料库无删除 API，标 `stale` 归档；本地记忆删除默认只标记可恢复。
6. **外部引擎读回靠内容桥接**：引擎 id 与本地不同源，`engine_reader.py` 用内容文本作桥接键并入检索。
7. **知识库常驻容器是本地降级实现**：第 ⑦ 类 `data/knowledge-base/` 是 `LocalFSBackend` 的本地物理落点，已真实常驻、项目隔离；**真实云端资料库仍未连接**（当前会话无 Library 连接器、`projects.yaml` 的 `space_id` 仅为占位），需注入 MCP 客户端后升级。种子节点为占位元数据（`full_text_fetched=false`），非联网全文。
8. **未改 library_bridge 默认值**：为保护 mock 测试对 `/tmp` 的依赖，常驻路径通过 `kb_container.py` + 环境变量 `NEURO_LIBRARY_ROOT` 注入，未改 `library_bridge.py` 的默认 root——旧行为零影响。

---

> 本文档所有结构来自源码、所有状态来自 2026-11-22 真实容器探测。技术细节以源码为准；无法复查项已逐条标注。
