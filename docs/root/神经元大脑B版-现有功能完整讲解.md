# 神经元大脑 B 版 · 现有功能完整讲解

> **讲解范围**：只讲**现有**——即已经在 `orchestrator/`（编排器源码目录）里真实编码、并经过 `VERIFICATION-REPORT.md`（验证报告）与 `PATCH-REPORT.md`（补丁报告）实测跑通的功能。仍在图纸上、尚未编码的部分（见文末「设计待编码」）会明确标注，**绝不混入"现有功能"冒充**。
>
> **真实性声明**：本文每一条功能、每一个阈值、每一个接口端点（endpoint，服务端点）、每一个验证结果，都逐行对照以下真实来源，可复查：
> - 源码：`orchestrator/` 下全部 16 个 `.py`（Python 源程序）文件；
> - 验证：`VERIFICATION-REPORT.md`（五项满血验证）、`PATCH-REPORT.md`（8 批次补丁）；
> - 原理：`PRINCIPLES.md`（实现原理详解，含真实公式与计算）；
> - 设计：`02-design/架构设计文档.md`（v3.0 双循环）。
>
> **阅读约定**：每个英文单词 / 缩写**首次出现都在其后用中文标注**，如 `token（词元）`、`WAL（预写日志）`；无需英文基础即可读懂。反复出现的术语在关键表格处重复标注，方便跳读。

---

## 目录

- [第一部分：一句话看懂这套系统](#第一部分一句话看懂这套系统)
- [第二部分：现有功能全景表](#第二部分现有功能全景表)
- [第三部分：工作框架（五层流水线）](#第三部分工作框架五层流水线)
- [第四部分：工作原理逐层拆解](#第四部分工作原理逐层拆解)
- [第五部分：总大脑与双循环（多环境框架）](#第五部分总大脑与双循环多环境框架)
- [第六部分：五个引擎的真实状态](#第六部分五个引擎的真实状态)
- [第七部分：一条记忆的完整一生（端到端）](#第七部分一条记忆的完整一生端到端)
- [第八部分：真实验证数据](#第八部分真实验证数据)
- [第九部分：诚实边界与设计待编码](#第九部分诚实边界与设计待编码)
- [附录：英文与缩写速查表](#附录英文与缩写速查表)

---

## 第一部分：一句话看懂这套系统

**一句话**：给 Codex（AI 编程助手）挂上**一个**统一的记忆入口，背后把五个各有所长的记忆工具编成一支"流水线部队"——写入时自动安检、查重、分类、精准分发；检索时把多路结果融合成一张干净清单；再用一个"总大脑"协调五个"环境大脑"，让记忆既能隔离防污染、又能审核后流动沉淀。

它要解决的，正是多记忆系统并联的两大顽疾：

| 顽疾 | 表现 | 系统的解法（一句话） |
|---|---|---|
| **功能重叠**（overlap，重复劳动） | 五个工具都在做"存 + 查"，一条记忆写满五处，检索出五份打架的结果 | 唯一入口 + 分层路由：一条记忆只投给它该去的 1~2 个引擎 |
| **噪音污染**（noise pollution，垃圾混入） | 闲聊、重复、过期、被否定、多源冲突的内容混进长期记忆 | 六道降噪防线 + 双循环审核，层层拦截 |

> **最关键的一句话**：Codex 只看见 `neuro_remember / neuro_recall / neuro_correct / neuro_status` 这 4 个工具（MCP，Model Context Protocol，模型上下文协议工具），看不见也管不着背后五个引擎——所有治理都收口在中间的 `NeuroBrain`（神经大脑门面，Facade 外观模式）。这正是"化混乱为可控"的核心。

**当前真实状态（一句话）**：核心六道降噪、4 工具入口、5 个引擎、8 批次隐患补丁**全部已编码并实测跑通**；其中 3 个活引擎（Hindsight / lore / MemOS）能真实接收中枢投递并返回 200/201（HTTP 状态码，200=成功、201=已创建）。零 LLM Key（Key=密钥，此处指大语言模型 API 密钥）即可完整运行。

---

## 第二部分：现有功能全景表

下表是**全部现有功能**的清单，按"它属于哪一层"归类。每一条都对应真实源码或真实验证。

### 2.1 核心内核（6 模块 + 1 门面，已实现已验证）

| 模块（文件） | 功能 | 状态 |
|---|---|---|
| `config.py`（配置） | 集中管理全部降噪阈值、5 引擎开关、降级判断 | ✅ 已实现 |
| `gate.py`（门控） | 写入质量门控：4 道串联检查 + 质量评分 | ✅ 已实现 |
| `dedup.py`（去重） | 语义去重：SHA-256 精确哈希 + SimHash 指纹 + Jaccard 相似度 | ✅ 已实现 |
| `router.py`（路由） | 记忆分类 + 分层路由 + 5 引擎真实 HTTP 适配器 | ✅ 已实现（已修真实端点） |
| `fusion.py`（融合） | RRF 倒数排名融合 + 时间衰减权重 | ✅ 已实现 |
| `store.py`（存储） | SQLite（结构化查询语言数据库）+ WAL（预写日志）永久存储，6 张表 + FTS5 全文检索 | ✅ 已实现 |
| `brain.py`（门面） | 统一门面：写入 / 检索 / 纠错 / 维护 / 投影 / 状态 六大动作 | ✅ 已实现 |

### 2.2 对外入口（2 模块）

| 模块 | 功能 | 状态 |
|---|---|---|
| `mcp_server.py`（MCP 服务器） | 暴露 4 个 `neuro_*` 工具给 Codex，是唯一挂载点 | ✅ 已实现 |
| `cli.py`（命令行） | 8 个子命令：`remember / recall / correct / maintain / snapshot / status / schedule / outbox` | ✅ 已实现 |

### 2.3 隐患补丁模块（8 批次，已实现已验证）

| 模块 | 功能 | 对应隐患 |
|---|---|---|
| `engine_reader.py`（引擎读回） | 从 3 个活引擎只读召回，补齐"只写不读" | P0（最高优先级）只写不读 |
| `outbox.py`（重试队列） | 投递失败入队 + 指数退避重放 + 对账 | P0 写入非事务、失败丢失 |
| `budget.py`（预算闸门） | 按 token（词元）预算裁剪注入出口 | token 预算是死配置未生效 |
| `scheduler.py`（调度器） | 让维护 / 重放从"手动"变"自动" | 衰减归档永不自动发生 |
| `brain_hub.py`（总大脑） | 第 6 实体 Cortex + 双循环 A/B | 多环境 / 双循环未编码 |
| `hub_config.py`（环境配置） | 5 环境画像 + 认领规则 | 同上 |
| `hooks.py`（软钩子） | 写入前相似召回提醒（默认关闭） | "记什么"全靠模型自觉 |
| `regression_baseline.py`（回归基线） | 守护"现有行为零改动"的保护网 | 防回归 |

### 2.4 五引擎与基础设施（Docker 部署，已实现已验证）

| 组件 | 角色 | 真实状态 |
|---|---|---|
| Hindsight | 记忆巩固层（ONNX 本地向量，零 Key） | ✅ API 200，语义检索命中 |
| lore | 图谱 / 双时态层（本地 embedding + pgvector） | ✅ 健康 200，向量 + 全文检索命中 |
| MemOS | 调度 / 技能层（Neo4j + Qdrant） | ✅ 启动完成，27 个 API，建集合成功 |
| Obsidian | 只读投影（单向） | ✅ 引擎 → vault 单向生成 |
| lore-kb | 本地 Markdown 外化 | ✅ 永远启用，随投影生成 |
| pgvector / Neo4j / Qdrant | 向量库 / 图数据库 / 向量检索引擎 | ✅ 三个容器真实运行 |

### 2.5 尚未编码（设计待编码，P2 阶段）—— 不属于现有功能

> 为避免混淆，先在此点明：以下内容**只有设计文档、没有任何源码**，本次讲解**不作为现有功能展开**，仅在第九部分列出边界。
> - `02-design/架构设计文档.md`（v3.0）规划的完整网关 8 模块（`cortex.py` / `distill.py` / `brain_server.py` / `gateway_mcp_server.py` 等）与 5 工具网关入口——**未编码**；现有的 `brain_hub.py` 是它的简化可运行版。
> - `02-design/项目级向量知识库与记忆生命周期设计.md`（项目级知识库与生命周期）规划的 8 个新模块（项目库隔离 / TTL（Time-To-Live，生存时间）90 天压缩 + 120 天删除等）——**未编码**。

---

## 第三部分：工作框架（五层流水线）

### 3.1 全景架构图（真实代码路径）

```
        Codex（AI 编程助手）
              │ 只挂载 1 个 MCP（模型上下文协议）
              ▼
    ┌─────────────────────────────────────────┐
    │ 入口层：mcp_server.py（4 工具）           │
    │   neuro_remember / neuro_recall /        │
    │   neuro_correct / neuro_status           │
    └──────────────────┬──────────────────────┘
                       ▼
    ┌─────────────────────────────────────────┐
    │ 门面层：brain.py（NeuroBrain）           │
    │  写入→门控→去重→分类→路由→落盘          │
    │  检索→召回→衰减→RRF融合→预算裁剪        │
    └──────────────────┬──────────────────────┘
                       ▼
    ┌─────────────────────────────────────────┐
    │ 治理层（六道降噪）：                      │
    │  gate / dedup / router / supersede /     │
    │  decay / RRF + 补丁（读回/队列/钩子）     │
    └──────────────────┬──────────────────────┘
                       ▼
    ┌─────────────────────────────────────────┐
    │ 存储层：store.py（SQLite + WAL）         │
    │  memories / access_log / supersede_log /│
    │  outbox / FTS5 虚拟表                    │
    └──────────────────┬──────────────────────┘
                       ▼
    ┌─────────────────────────────────────────┐
    │ 引擎层：Hindsight / lore / MemOS /       │
    │  lore-kb / Obsidian（Docker 隔离）       │
    └─────────────────────────────────────────┘

    旁路：总大脑 brain_hub.py（Cortex）协调 5 环境大脑（双循环 A/B）
```

### 3.2 三个设计支点

| 支点 | 机制 | 代码落点 |
|---|---|---|
| **唯一入口** | 5 个引擎不直接暴露，只暴露 1 个 MCP | `mcp_server.py` |
| **分层分工** | 一条记忆按类型只投 1~2 个引擎，绝不广播 | `router.py` + `config.py::route_map` |
| **六道降噪** | 写入、去重、路由、纠错、衰减、融合层层拦截 | `gate/dedup/router/store/fusion` |

### 3.3 三条铁律（贯穿全部补丁）

1. **零改动**：现有函数签名、返回值、阈值、工具名、端点一律不改；
2. **纯加法**：新能力以新文件 / 可选参数 / 读取时过滤的方式挂载；
3. **数据平滑**：老数据无需迁移、平滑兼容；回归基线（`demo/.baseline.json`）全程守护"功能不变"。

---

## 第四部分：工作原理逐层拆解

> 说明：以下每一层都遵循"解决什么问题 → 怎么工作 → 真实参数 → 真实例子"的结构，参数值全部来自 `config.py` 源码。

### 4.1 第 0 层：唯一入口（门面模式）

**代码**：`brain.py` 的 `NeuroBrain` 类 + `mcp_server.py`。

**解决什么**：五个引擎接口各不相同——Hindsight 用 `retain/recall/reflect`，lore 用 `remember/recall`，MemOS 用 `add/search`。若全暴露给 Codex，要记五套 API（Application Programming Interface，应用程序编程接口），且治理逻辑无处安放。

**怎么工作**：`NeuroBrain` 是一个**门面（Facade，外观模式）**——对外只给 4 个方法：`remember`（写）、`recall`（读）、`correct`（纠错）、`status`（状态）。MCP Server 把它们包装成 4 个 `neuro_*` 工具，Codex 配置里只挂这一个 MCP。所有门控 / 去重 / 降噪都在入口内部统一执行——这是后面所有机制能生效的前提。

### 4.2 第 1 层：写入门控（QualityGate）—— 拦住垃圾

**代码**：`gate.py`；阈值在 `config.py::GateConfig`。

**解决什么**：闲聊（"好的""收到"）、裸链接、乱码若进入永久记忆，检索时会被稀释——典型噪音污染。

**怎么工作**：一段文字依次过 4 关，**任一关不过立即拒收**（短路返回）：

| 检查 | 真实代码逻辑 | 阈值（`config.py`） | 直觉 |
|---|---|---|---|
| ① 长度 | `len(text) < min_chars` 拒收 | `min_chars=8` | 太短几乎不携带信息 |
| ② 噪音模式 | 正则（regex，正则表达式）匹配裸 URL / 纯符号 / 寒暄词 / JSON 残留 | `block_patterns` 4 条 | 明确的垃圾特征 |
| ③ 信息密度 | `唯一字符数/总字符数 < min_info_density` 拒收 | `min_info_density=0.18` | "哈哈哈哈"信息量低 |
| ④ 停用词占比 | 的/了/和/the/is… 占比 > `stopword_ratio_max` 拒收 | `stopword_ratio_max=0.55` | 全是虚词，没有实质 |

过四关后算一个 0~1 的**质量分（quality score）**：
```
score = 0.5×信息密度 + 0.3×min(长度/60, 1) + 0.2×结构信号
```
结构信号 = 数字与逗号的密集度（具体事实往往含数字）。这个分后续参与重要性排序。

**真实例子**（来自 `PRINCIPLES.md` 与 `demo`）：
```
"好的"                          → 长度 2<8 → 拒收
"https://example.com"           → 命中裸链接正则 → 拒收
"用户偏好使用函数式编程风格编写代码" → 四关全过 → 入库，质量分约 0.68
```

### 4.3 第 2 层：语义去重（Deduper）—— 同一件事只记一次

**代码**：`dedup.py`；阈值在 `config.py::DedupConfig`。

**解决什么**："我喜欢函数式编程"和"偏好函数式风格写代码"是同一件事，都存会返回两条几乎一样的结果——重复噪音，浪费 token（词元）。

**怎么工作**：三级递进判据，命中任一即判重复（返回旧 id，不新增）：

1. **SHA-256 精确哈希**：一字不差 → 哈希相同 → O(1) 判重（`exact_hash`）。
2. **SimHash（局部敏感哈希）汉明距离**：改了几个字的近似重复也能抓。
   - 分词：中文按 bigram（二元词组，相邻两字），如"偏好"→`偏好`/`好使`/`使用`；英文按整词；
   - 词频加权 → 64 位向量逐位投票（token 的 MD5 第 i 位为 1 则 `+权重`，为 0 则 `-权重`）→ 取符号得 64 位指纹；
   - 判重规则：`hamming_threshold=5`，即指纹汉明距离（不同二进制位数）≤5 视为近似重复。
3. **Jaccard（杰卡德相似度）后备**：中文短句 SimHash 偶尔不灵敏，补一招——
   ```
   Jaccard = |A的词集 ∩ B的词集| / |A的词集 ∪ B的词集|，≥ jaccard_threshold=0.6 判重复
   ```

**真实计算**（`PRINCIPLES.md` 原例）：
```
A="用户偏好使用函数式编程风格编写代码"
B="用户偏好使用函数式编程的风格来写代码"
共有 token 13 个，并集 20 个 → Jaccard = 13/20 = 0.65 ≥ 0.6 → 判重复，合并！
```
命中后不新增，而是给旧记忆 `access_count += 1`（访问次数+1，提升权重），相当于"这本书有人借过，说明有价值"。

> **纠错例外**：`correct()` 刻意 `skip_dedup=True`（跳过去重），因为新旧事实本就相似（"用 Redis" vs "改用 Memcached"），不跳过会被误判重复，就无法建立纠正链。

### 4.4 第 3 层：分层路由（EngineRouter）—— 治"功能重叠"

**代码**：`router.py`；路由表在 `config.py::DecayRouterWeights.route_map`。

**解决什么**：五个工具都做"存+查"，每条都写满五处 = 数据五处冗余、检索五份打架、成本翻倍。

**怎么工作**：先用关键词规则把记忆分成 10 类（`classify_type()`，如含"决定/采用"→`decision` 决策类，含"上周/去年"→`temporal` 时间类），再查路由表精准投递：

| 记忆类型 | 投给哪些引擎（真实 `route_map`） | 理由 |
|---|---|---|
| `fact`（事实） | hindsight, lore | 巩固层 + 图谱层 |
| `experience`（经历） | hindsight | 只进巩固层 |
| `decision`（决策） | hindsight, lore_kb | 巩固层 + 外化层 |
| `entity`（实体） | lore | 图谱层专长 |
| `temporal`（时间） | lore | 双时态专长 |
| `preference`（偏好） | hindsight, mos | 巩固层 + 调度层 |
| `skill`（技能） | mos, hindsight | MemOS 技能结晶专长 |
| `summary`（摘要） | lore_kb | 只变可读文档 |
| `reference`（参考） | lore_kb | 外化 |
| `feedback`（反馈） | hindsight | 巩固层 |

**真实 HTTP 适配器**（已修复真实端点，见验证报告）：
- Hindsight：先 `PUT /v1/default/banks/default` 幂等建库，再 `POST .../memories` 带 `{"items":[...]}`；
- lore：`POST /v1/memories` 带 `Authorization: Bearer <LORE_API_KEY>`（Bearer 令牌认证）；
- MemOS：`POST /product/add`；
- lore-kb：纯本地 Markdown 外化（在投影时统一生成）。

**优雅降级**：引擎未启用（无 Key）时 `target_layers()` 自动过滤未启用层，只留本地——所以零 Key 也能完整跑，只是不往外部引擎投。

### 4.5 第 4 层：冲突消解（supersede）—— "改朝换代"代替删除

**代码**：`store.py::supersede()`、`brain.py::correct()`。

**解决什么**：事实会变（"用 Redis"→"改用 Memcached"）。删旧的丢历史、留新的会打架——冲突噪音。

**怎么工作**：`correct(old_id, new_content)` 做三件事：
1. 把新内容作为**新记忆**写入（重要性 1.2，更高）；
2. 旧记忆 `status` 从 `active`（活跃）改 `superseded`（已废弃），记 `superseded_by=新id`；
3. 在 `supersede_log` 表写审计链：`旧id → 新id，原因，时间`。

```
旧记忆 id=3 "用 Redis"      → status=superseded, superseded_by=4
新记忆 id=4 "改用Memcached" → status=active
审计链: (3, 4, "性能基准更新", 时间)
```

**好处**：检索只看 active，新旧不打架；历史完整可追溯；与 lore 的双时态、Hindsight 的增量修正哲学一致——**历史不做物理删除，只覆盖并留痕**。

### 4.6 第 5 层：陈旧衰减（temporal_weight）—— 旧记忆退居二线

**代码**：`fusion.py::temporal_weight()`；参数在 `config.py::DecayConfig`。

**解决什么**：三个月前的临时决定若和今天权重一样，会污染当前判断——陈旧噪音。

**怎么工作**：指数衰减 × 访问加成：
```
权重 = 重要性 × exp(−λ × 距上次访问天数) × (1 + 0.15 × ln(1 + 访问次数))
其中 λ = ln2 / 半衰期，half_life_days=30.0（半衰期 30 天）
```
- **忘却曲线**：`exp(−λt) = 2^(−t/30)` → 30 天没访问权重减半，60 天剩 1/4，90 天剩 1/8（艾宾浩斯遗忘曲线的工程化）；
- **访问加成**：每次命中 `access_count+1`，权重略升——"用进废退"，核心偏好历久弥新；
- **归档**：`maintain()` 扫描 active 记忆，权重 `< archive_below=0.05` 的标 `archived`（归档，退出检索）。

> 关键点：衰减用"距**上次访问**"而非"创建时间"——老记忆最近被用到就仍新鲜。

### 4.7 第 6 层：RRF 检索融合 —— 多路推荐合成一张干净清单

**代码**：`fusion.py::rrf_fuse()`、`brain.py::recall()`。

**解决什么**：多引擎启用时各源打分尺度不同（Hindsight 0~100、lore 余弦 0~1、MemOS 又一套），直接拼是"拿苹果比橘子"——多源冲突噪音。

**怎么工作**：RRF（Reciprocal Rank Fusion，倒数排名融合）**只看排名、不看分数**：
```
融合分(m) = Σ  1 / (k + rank_源(m))，  k=rrf_k=60
```
一个记忆在多个源都排前面，融合分就高。排名无量纲，彻底消除跨源分数不可比问题。

**真实例子**（`PRINCIPLES.md`）：
```
记忆X：Hindsight 第1 + lore 第3 → 1/61 + 1/63 = 0.0164+0.0159 = 0.0323
记忆Y：只在 Hindsight 第2      → 1/62 = 0.0161
结果：X 排 Y 前（多源共识胜出）
```

**本地分叠加**：最终 `0.7×RRF + 0.3×本地SimHash语义分`；再滤掉 `< score_threshold=0.05` 的低分召回；最后按 `token_budget=1800`（词元预算）裁剪，`max_results=12`（最多 12 条）。

> **实现现状如实说明**：零 Key 模式下召回只有 `local`（本地）一路，RRF 框架已就位；补丁批次 1 已加 `engine_reader.py` 把 3 个活引擎的读回内容也纳入融合（见 4.10）。

### 4.8 存储层（store.py）—— 落盘即永久

**代码**：`store.py`。

**机制**：SQLite + WAL（Write-Ahead Log，预写日志）——`journal_mode=WAL`、`synchronous=NORMAL`、`busy_timeout=5000`（并发写锁等待 5 秒，防 "database is locked" 报错）。6 张真实表：

| 表 | 作用 |
|---|---|
| `memories`（记忆表） | 主表：指纹 / 内容 / 类型 / 层级 / 质量 / 状态 / 访问统计 |
| `access_log`（访问日志） | 每次检索命中留痕，供衰减与审计 |
| `supersede_log`（纠错审计链） | 记录新旧事实替换关系，保留不删 |
| `outbox`（重试队列） | 投递失败的记忆条目，供重放 |
| `memories_fts`（FTS5 虚拟表） | 全文检索加速，可选，失败自动回退 SimHash 路径 |

`memories.status` 有三种：`active`（活跃，参与检索）/ `superseded`（已废弃）/ `archived`（已归档）。全文检索（FTS5，Full-Text Search 全文搜索）当前 SQLite 编译含此能力，已验证命中。

### 4.9 投影层（snapshot_to_vault）—— 单向防反污染

**代码**：`brain.py::snapshot_to_vault()`。

**机制**：记忆从引擎**单向**流到 Obsidian（知识管理工具）：
```
SQLite（权威数据源）→ 生成 Markdown（标记语言）→ Obsidian vault（仓库，只读展示）
```
每个生成的 Markdown 文件开头都写"本文件由 Neuro-Orchestrator 自动生成，人工修改将在下次快照被覆盖"。单向保证引擎数据永远干净，Obsidian 只是可读视图——防止人工随意编辑回写污染精密治理过的数据库。

### 4.10 补丁层：把"半成品"补成闭环（8 批次精华）

> 这些是隐患修补，不改变任何现有功能，纯加法。三个 P0（Priority 0，最高优先级）隐患的修补最有价值：

| 补丁 | 原来的隐患 | 补法（纯加法） | 真实实证 |
|---|---|---|---|
| **① 引擎读回**（`engine_reader.py`） | `recall()` 只有 `local` 单一来源，三引擎写入的记忆从不参与检索——"假融合" | 只读 HTTP 从 3 引擎召回，用**内容文本**作桥接键并入本地候选；引擎独有内容作"影子条目"附加；异常吞掉、降级安全 | 读回 hindsight 3 条 / lore 3 条 |
| **② 投递队列**（`outbox.py`） | 写入非事务：本地已落盘但引擎写失败的记忆永久丢失 | 仅同步投递返回 error 时入队；指数退避（5s→10s→20s…上限 300s）重放；对账只报告不改数据 | 端口不通时仍返回 stored，入队 pending:1；修 URL 后重放置 done |
| **③ 幽灵过滤**（`brain.py` 读回段） | `correct()` 只标本地 superseded，引擎里被否定的旧版本仍会被读回——"幽灵记忆" | 读取时用 `superseded_contents()` 比对，命中被否定内容（Jaccard≥0.8）即丢弃 | 旧版本剔除、新版本保留 |
| ④ 数据层加固 | 日志无限膨胀、O(N) 检索、并发写锁 | FTS5 全文检索 + `prune_logs()` 清理 90 天访问日志 + `busy_timeout` | FTS 命中、清理接入 maintain |
| ⑤ 预算与调度 | `token_budget=1800` 是死配置没人用；维护只能手动 | `budget.py` 在 MCP 出口裁剪；`scheduler.py` 让 maintain/outbox 自动跑（cron 定时任务） | 预算真实裁剪、tick 正常 |
| ⑥ 总大脑 | 多环境 / 双循环只有设计没编码 | `brain_hub.py` + `hub_config.py` 简化可运行版 | 循环 A/B 闭环，见第五部分 |
| ⑦ 部署运维 | 镜像不可重建、密钥硬编码 | 2 个 Dockerfile（容器镜像构建文件）+ `.env.full.example` + healthcheck（健康检查）+ `backup.sh`（VACUUM INTO 在线热备） | 一键启动 + 4 容器 healthy（健康） |
| ⑧ 软钩子 | "记什么"全靠模型自觉（AGENTS.md 软约束） | `hooks.py` 写入前相似召回提醒，**默认关闭**，开启也不阻止写入，只加 warning 字段 | 默认关闭零影响 |

---

## 第五部分：总大脑与双循环（多环境框架）

> 这是补丁批次 6 落地的**可运行简化版**（`brain_hub.py`，共 198 行）。它是 v3.0 设计文档里"完整网关 8 模块"的精简实现——概念一致，但不是全套。边界见第九部分。

### 5.1 架构：1 个总大脑 + 5 个环境大脑

```
总大脑 Cortex（第 6 实体，无数据库句柄）
   │  只持有 3 类内存态数据：
   │   ① 广播锚点 anchor（任务文本+哈希）
   │   ② 环境呈递副本（记忆内容+签名）
   │   ③ 回传索引（提炼条目）
   │  审核 = 复算哈希+验签+对照锚点，从不读环境数据库
   │
   ├── 环境大脑 chat（聊天）      → 独立 DB
   ├── 环境大脑 decision（决策）  → 独立 DB
   ├── 环境大脑 exec（执行）      → 独立 DB
   ├── 环境大脑 collect（信息收集）→ 独立 DB
   └── 环境大脑 global（共享）    → 独立 DB，认领全部类型
```

**环境画像认领规则**（`hub_config.py::ENV_PROFILE`）——每个环境只"认领"自己关心的记忆类型，不认领就不呈递 / 不落库：

| 环境 | 认领的记忆类型 |
|---|---|
| `chat`（聊天） | fact, preference, feedback, temporal, summary |
| `decision`（决策） | decision, entity, fact, summary |
| `exec`（执行） | skill, fact, feedback, entity |
| `collect`（收集） | fact, entity, temporal, reference, summary |
| `global`（共享） | 全部类型 |

**隔离命门**：每个环境大脑通过临时切换 `NEURO_DB_PATH`（数据库路径环境变量）实例化独立 DB；总大脑 `Cortex` 自身**不持有任何环境数据库句柄**。`status().holds_env_db_handle == False` 就是这个隔离承诺的可观测断言（assertion，断言检查）。

### 5.2 循环 A · 产出（广播 → 呈递 → 核验 → 融合）

1. **广播**：总大脑 `broadcast(task)` 生成锚点 `Anchor`（任务文本 + SHA-256 哈希摘要）；
2. **呈递**：各环境 `present()` 用 `brain.recall()` 本地召回，按画像筛掉不认领的类型，给每条内容签 `sig = SHA256(内容|环境|锚点摘要)`；
3. **核验**：总大脑 `verify()` 复算签名、对照锚点（**只读内容副本，不读库**），通过才进入融合；
4. **融合**：`rrf_fuse()` 把各环境呈递按来源排名融合（用内容哈希当 id 避开跨环境 id 冲突），产出干净结果。

### 5.3 循环 B · 落库（提炼 → 回传 → 审核 → 落库）

1. **提炼暂存**：各环境 `propose_distill()` 生成待落库条目（写 pending，尚未生效）；
2. **审核**：总大脑 `review()` 先做确定性校验（锚点是否匹配），再做**语义裁决**——
   - 这里严格遵循"语义判断不硬编码"的原则：`judge`（判定器）回调负责判 `PASS / REJECT / REDISTILL`（通过 / 拒绝 / 重新提炼）；
   - **无 judge 时进 `NEED_HUMAN`（需要人工）队列**，交管家节点（人）终审，绝不用关键词 / 正则硬编码语义裁决；
3. **落库**：`auto_commit=True` 时，PASS 的条目由 `commit()` 真正写入目标环境大脑（环境记忆数 +1）。

### 5.4 双循环的真实性边界

补丁报告实测闭环：循环 A 从 decision 环境呈递 1 条 → 核验 1 条 → 融合产出；循环 B judge=PASS → COMMIT 落库（环境记忆数 2→3）。这是**简化版可运行实现**；`judge` 目前只是回调签名，真实 LLM（Large Language Model，大语言模型）判定需接入你的 DeepSeek / Codex——补丁报告已如实标注。

---

## 第六部分：五个引擎的真实状态

> 全部来自 `VERIFICATION-REPORT.md` 实测（验证时间 2026-11-20，本地 Docker 沙箱）。零 LLM Key、零境外网络依赖。

| 引擎 | 角色分工 | 真实健康与读写 | 关键信息 |
|---|---|---|---|
| **Hindsight** | 记忆巩固层 | health（健康检查）200；真实建 bank（记忆库）、写入、语义检索命中（semantic score，语义相似度分数 0.34） | ONNX（开放神经网络交换格式）本地量化版，embedding（词向量）本地算，`input_tokens:0`（输入词元为 0）零 LLM |
| **lore** | 图谱 / 双时态层 | health（健康检查）200 / ready（就绪）200，pgvector True（可用），28 个迁移全过；写入返回 id，向量检索 0.65 + FTS（全文检索）命中 | 本地 all-MiniLM-L6-v2 模型预置，LLM 特性全关 |
| **MemOS** | 调度 / 技能层 | 启动完成，Uvicorn（Python Web 服务器）0.0.0.0:8001，docs（文档页）200，27 个 REST API，Neo4j/Qdrant 建集合成功 | 轻量包无 torch（PyTorch 深度学习框架），占位 Key |
| **Obsidian** | 只读投影 | 引擎 → vault 单向生成 Markdown | 权威数据源仍是 SQLite |
| **lore-kb** | 本地外化 | 永远启用，随投影生成 | 逐条 Markdown 罗列（非提炼摘要） |

**基础设施三容器**：`neuro-lore-db`（pgvector 0.8.7，accepting connections，接受连接）、`neuro-mos-neo4j`（cypher（图查询语言）查询返回 1）、`neuro-mos-qdrant`（/collections（集合列表端点）200，集合存在）。

**中枢 → 3 活引擎最后一跳**（本次验证最关键的修复）：修复前 `hindsight 404 / lore 401 / mos 200`（404=未找到、401=未授权），根因是适配器端点与真实引擎 API 不匹配；修复 `router.py` 后真实投递结果：
```
hindsight → {'status': 'ok', 'code': 200}
lore      → {'status': 'ok', 'code': 201}
mos       → {'status': 'ok', 'code': 200}
```

**一键启动**（常驻机器场景）：`docker compose -f docker/docker-compose.full.yml up -d` 一条命令，从零拉起 6 容器，15 秒内三引擎全部健康 200。验证中发现并修复了真实缺陷——原 compose 把 `neuro-net` 声明为 `external: true`（外部网络），干净机器上不存在该网络导致一个容器都起不来；改为 compose 自动建网后一键启动成立。

---

## 第七部分：一条记忆的完整一生（端到端）

把前面所有层串成一条真实流水线：

```
"用户改用 Memcached 做会话存储"
        │
        ▼ ① 写入门控 gate.evaluate()
   长度✓ 噪音模式✓ 密度✓ 停用词✓ → 质量分 ~0.6；不过关直接 rejected
        │
        ▼ ② 语义去重 deduper.is_duplicate()
   SHA256 不同 + SimHash 汉明>5 + Jaccard<0.6 → 判定为"新记忆"
   （若重复：不新增，旧记忆 access_count+1，返回 duplicate）
        │
        ▼ ③ 分类 classify_type() + 分层路由 target_layers()
   含"改用" → fact 类 → 投 [hindsight, lore]（无 Key 降级为仅本地）
        │
        ▼ ④ 落盘 store.insert() → SQLite status=active，记指纹/质量/层级
        │
        ▼ ⑤ 引擎投递 router.dispatch()（真实 HTTP）
   成功→ok；失败→入 outbox 队列，指数退避重放
        │
        ▼ （若调用 correct）⑥ 纠错脑.store.supersede()
   旧标 superseded + 写审计链；引擎旧版本读回时被幽灵过滤剔除
        │
        ▼ ⑦ 检索 recall()
   查 active → SimHash 相似 + 时间衰减 → RRF 融合(含引擎读回)
   → 阈值过滤(>0.05) → token 预算裁剪(1800) → 返回最多 12 条
        │
        ▼ ⑧ 投影 snapshot_to_vault()
   单向生成 Markdown 到 Obsidian（只读）
        │
        ▼ ⑨ 维护 maintain()（调度器自动跑）
   权重<0.05 归档 + 清理 90 天访问日志
        │
   Codex 拿到一份干净、去重、已排序、在预算内的上下文
```

**双循环补充路径**（任务产出时）：总大脑循环 A 汇总 5 环境呈递 → 融合产出 → 循环 B 各环境提炼落库 → judge / 人终审 → PASS 才 COMMIT 生效——让"产出变成长期记忆"且"经审核才可见"，防噪音沉淀。

---

## 第八部分：真实验证数据

> 本部分所有数字都有出处，不虚构、不估算。来源标注在每行末尾。

### 8.1 降噪阈值真实值（出处：`config.py`）

| 参数 | 值 | 归属 |
|---|---|---|
| `min_chars` | 8 | 门控：最短长度 |
| `min_info_density` | 0.18 | 门控：信息密度下限 |
| `stopword_ratio_max` | 0.55 | 门控：停用词占比上限 |
| `hamming_threshold` | 5 | 去重：SimHash 汉明距离 |
| `jaccard_threshold` | 0.6 | 去重：Jaccard 相似度 |
| `simhash_bits` | 64 | 去重：指纹位数 |
| `half_life_days` | 30.0 | 衰减：半衰期（天） |
| `archive_below` | 0.05 | 衰减：归档阈值 |
| `rrf_k` | 60 | 融合：RRF 常数 |
| `token_budget` | 1800 | 融合：注入词元预算 |
| `max_results` | 12 | 融合：最多返回条数 |
| `busy_timeout` | 5000（毫秒） | 存储：并发写锁等待 |

### 8.2 投递与启动真实结果（出处：`VERIFICATION-REPORT.md`）

| 验证项 | 真实结果 |
|---|---|
| 门控拦截 "嗯" / 去重命中近似重复 | ✅ 通过（沙箱真跑） |
| `correct()` 纠错保留审计链 | ✅ 通过 |
| 中枢 → Hindsight 真实投递 | 200 ✅ |
| 中枢 → lore 真实投递 | 201 ✅ |
| 中枢 → MemOS 真实投递 | 200 ✅ |
| 一键启动（单命令，从零） | 6 容器拉起，15 秒内三引擎 200 ✅ |
| 数据卷复用 / 单服务断点续起 | ✅ 通过 |
| 回归基线 `--check`（现有行为零改动） | ✅ 完全一致（出处：`PATCH-REPORT.md`） |

### 8.3 8 批次补丁验收（出处：`PATCH-REPORT.md`）

| 批次 | 交付 | 验收 |
|---|---|---|
| 0 保护网 | 回归基线 | ✅ 全程零差异 |
| 1 引擎召回 | 读回闭环 | ✅ hindsight 3 / lore 3 |
| 2 写入可靠性 | outbox 队列 | ✅ 失败入队→重放→done |
| 3 幽灵记忆 | 读回过滤 | ✅ 旧版本剔除 |
| 4 数据层 | FTS5/清理/并发 | ✅ 命中+接入 |
| 5 成本调度 | 预算/调度 | ✅ 裁剪+tick 正常 |
| 6 框架补全 | 总大脑双循环 | ✅ A/B 闭环 |
| 7 部署运维 | Dockerfile/健康/备份 | ✅ 一键+4 healthy |
| 8 软约束 | 写入前钩子 | ✅ 默认关闭零影响 |

---

## 第九部分：诚实边界与设计待编码

> 真实可靠，意味着如实说明"哪些是真的、哪些还没做、哪些有局限"。以下逐条如实标注。

### 9.1 现有系统的诚实边界

1. **零 Key 是预期降级，不是完整能力**：Hindsight 用 ONNX 本地向量、LLM=none（大语言模型=无）；lore 关闭事实抽取 / 图谱；MemOS 用占位 Key。三引擎的"事实抽取 / 图谱构建 / LLM 生成"高级功能**缺席**，属预期降级——不影响存储、检索、去重、路由、投递。填入真实 Key（如 DeepSeek）可增量升级，无需重构。
2. **MemOS 读回当前为空**：解析器路径正确（`data.text_mem[]`），但实例内 `text_mem` 为空（占位 Key 未做语义写入），故读回 0 条；填真实 Key 产出记忆后可读到。
3. **RRF 多源融合框架已就位**：零 Key 下实际只融合本地一路 + 引擎读回内容；真正的多路排名融合要等多引擎同时启用并传入多路 rankings（排名结果）。
4. **总大脑 judge 是接口预留**：语义裁决回调签名与 `NEED_HUMAN` 通道已实现，真实 LLM 判定需你接入；刻意不硬编码语义判断。
5. **FTS5 可选**：当前 SQLite 编译含 FTS5（已验证命中）；不含时自动回退 SimHash 路径。
6. **沙箱自愈差异**：`restart: unless-stopped` 在该沙箱 daemon 的 SIGKILL 下未自动重启（标准 Linux Docker 会）；`docker compose up -d` 可秒级恢复，不影响可用性。
7. **一键启动的前提**：需本地已有 3 个定制镜像（Hindsight / lore / MemOS）——这是项目定制成果，不能公网直接拉取，首次部署需 `docker load` 或本机 **构建。

### 9.2 设计待编码（P2 阶段，不属于现有功能）

| 规划内容 | 所在文档 | 现状 |
|---|---|---|
| 完整网关 8 模块（`cortex.py`/`distill.py`/`gateway_mcp_server.py` 等）+ 5 工具入口（`neuro_working` 等） | `02-design/架构设计文档.md` | ❌ 未编码；现有 `brain_hub.py` 是简化可运行版 |
| 项目级向量知识库隔离 + TTL 90 天压缩 / 120 天删除 + 8 个治理模块 | `02-design/项目级向量知识库与记忆生命周期设计.md` | ❌ 未编码；仅设计 + 决策已拍板 |
| DeepSeek token 缓存降本的可复现推算 | `神经元大脑-融合统一完整文档.md` | 分析文档，非系统功能 |

> 换句话说：**你现在能用的**，是本次讲解的第一~八部分；**还在图纸上的**，是 9.2 这张表。两者不要混为一谈。

---

## 附录：英文与缩写速查表

| 英文/缩写 | 中文 | 本文语境 |
|---|---|---|
| token | 词元 | 模型处理文本的基本单位 |
| MCP (Model Context Protocol) | 模型上下文协议 | Codex 挂载工具的标准 |
| API (Application Programming Interface) | 应用程序编程接口 | 服务调用接口 |
| endpoint | 服务端点 | API 的具体地址 |
| HTTP 200 / 201 / 401 / 404 | 成功 / 已创建 / 未授权 / 未找到 | 状态码 |
| Facade | 外观（模式） | 统一门面设计模式 |
| Key | 密钥 | LLM API 访问凭证 |
| LLM (Large Language Model) | 大语言模型 | 如 DeepSeek、ChatGPT |
| WAL (Write-Ahead Log) | 预写日志 | SQLite 并发持久化机制 |
| SQLite | 结构化查询语言数据库（轻量） | 本地永久存储 |
| FTS5 (Full-Text Search) | 全文搜索（第 5 版） | SQLite 全文检索扩展 |
| SHA-256 / MD5 | 安全哈希算法 / 消息摘要算法 | 指纹哈希函数 |
| SimHash | 局部敏感哈希 | 相似文本指纹 |
| Jaccard | 杰卡德相似度 | 集合重合度判据 |
| bigram | 二元词组 | 相邻两字分词 |
| hamming distance | 汉明距离 | 二进制位差异数 |
| RRF (Reciprocal Rank Fusion) | 倒数排名融合 | 多源结果融合算法 |
| rank | 排名 | 结果名次 |
| Decay | 衰减 | 时间权重下降机制 |
| supersede | 废弃 / 覆盖 | 新旧事实替换 |
| active / superseded / archived | 活跃 / 已废弃 / 已归档 | 记忆状态 |
| pending / commit | 待定 / 提交 | 两阶段落库状态 |
| outbox | 重试队列 | 失败投递暂存 |
| cron | 定时任务 | Linux 周期调度 |
| Cortex | 大脑皮层（总大脑类名） | 第 6 实体 |
| Anchor / anchor_hash | 锚点 / 锚点哈希 | 广播核验基准 |
| HMAC (Hash-based Message Authentication Code) | 基于哈希的消息认证码 | 签名防篡改（设计层） |
| judge | 判定器 | 语义裁决回调 |
| NEED_HUMAN | 需要人工 | 无人裁决时转人工 |
| HITL (Human-In-The-Loop) | 人在回路 | 人终审机制 |
| pgvector | PostgreSQL 向量扩展 | lore 的向量检索 |
| Neo4j / Qdrant | 图数据库 / 向量检索引擎 | MemOS 后端 |
| ONNX (Open Neural Network Exchange) | 开放神经网络交换格式 | Hindsight 本地向量格式 |
| embedding | 词向量 / 嵌入 | 文本向量化 |
| semantic score | 语义相似度分数 | Hindsight 检索命中分 |
| reranker | 重排序器 | 结果二次排序 |
| Docker / Docker Compose | 容器 / 容器编排 | 引擎隔离部署 |
| healthcheck | 健康检查 | 容器就绪探测 |
| VACUUM INTO | 在线热备 | SQLite 备份命令 |
| backup | 备份 | 数据保护 |
| regex | 正则表达式 | 文本匹配规则 |
| assertion | 断言 | 可观测校验 |
| P0 (Priority 0) | 最高优先级 | 隐患分级 |
| P2 | 第二阶段 | 编码落地阶段 |
| bigram / token set | 二元词组 / 词集 | 去重分词单位 |
| REST API | 表述性状态传递接口 | Web 服务接口风格 |
| Markdown | 标记语言 | Obsidian 文件格式 |
| vault | 仓库 | Obsidian 知识库目录 |
| DeepSeek / ChatGPT | 深度求索 / 对话生成预训练模型 | 可挂载的大模型 |

---

> **文档定位**：本文是"现有功能"的忠实讲解，一切以源码与验证报告为准。想知道更深原理看 `PRINCIPLES.md`；想看验证过程看 `VERIFICATION-REPORT.md`；想看补丁细节看 `PATCH-REPORT.md`；设计蓝图看 `02-design/` 下的文档。
