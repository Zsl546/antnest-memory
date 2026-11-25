# FINAL6 · 用户资料入库功能交付报告

> 交付日期：2026-11-23 · 轨别：纯加法增量 · 门禁：通过
> 需求原文：用户向 Codex 提供资料并说"帮我把这些存入库中"→按既定已有方式存储。

## 一、交付内容

新增第 7 个 MCP（Model Context Protocol，模型上下文协议）工具 `neuro_ingest`：用户主动提供的资料（粘贴文档、事实清单、笔记）经此工具按既有写入链入库，并叠加项目库落点与 provenance（来源溯源）持久化。

用户拍板 4 项决策全部落地：

| 决策 | 用户选择 | 落地 |
|---|---|---|
| Q1 入口 | 新增 `neuro_ingest` 工具 | ✅ 工具清单 6→7 个，dispatch 可达 |
| Q3 批量上限 | 默认 200 / 硬上限 500 | ✅ 600 条截断为 500、truncated=100 不静默丢弃 |
| Q2 落点 | 同时进项目库 + 三向同步 | ✅ 指定 project 落项目库 + 三向回执，免审直落 |
| Q4 provenance | V1 就持久化 | ✅ 独立表 `ingest_provenance` append-only |

## 二、核心机制

- **双轨分流**：用户资料 → `neuro_ingest`（免审直落）；codex 自产输出 → `neuro_submit_output`（总大脑审核+人审）。两套类型口径并存不混用。
- **复用既定路径**：逐条走 `brain.remember`（门控→去重→分类→分层→通用库），不另写去重/门控逻辑；批内与跨批去重天然统一。
- **免审直落**：review 段标注 `ACCEPTED_DIRECT/user_authoritative/pending_id=None`，不构造 OutputBridge、不进待审队列；零 Key 也不产生 NEED_HUMAN。
- **项目库落点（Q2）**：经 kb_factory 临时 ProjectBrain + `source_url="user://ingest/..."` 落项目库并 distill 摘要，与 codex 输出的 `output-*` provenance 区分；缺省 project 软降级（通用库照写、项目库 deferred+提示），不硬失败。
- **provenance 持久化（Q4）**：新增独立表 `(mem_id, source, project, kb_node_id, sync_status, at)`，stored 记新 id、duplicate 记被合并原 id、rejected 不写；不改既有写入签名。
- **控 token**：回执只返回计数 + id + 摘要，不回传正文全文；三向回执批次级聚合。

## 三、纯加法论证

| 文件 | 动作 |
|---|---|
| `orchestrator/user_ingest.py` | 新增：UserIngestService + IngestAck，拆条/逐条入库/项目库落点/三向回执/降级 |
| `orchestrator/ingest_provenance.py` | 新增：独立 DDL + create_tables/write/list_by_*，复用 brain.store.conn |
| `orchestrator/mcp_server.py` | 追加：1 Tool + 1 dispatch 分支 + `_get_kb_factory()`；既有 6 分支逐字不动 |
| `AGENTS.md` | 文档：工具数 4→6 校准 + 新增「用户资料入库」段（含触发词与分流纪律） |
| `demo/verify_user_ingest.py` | 新增：24 条验收脚本 |

**零改动**：brain/gate/dedup/store/store_kb/router/config/output_bridge/kb_manager/project_* 的方法体与签名全部保持原样（mtime 核验属实）。

## 四、验证结果（独立测试工程师，非编码者自评）

| 验证项 | 结果 |
|---|---|
| 编码者验收 `verify_user_ingest.py` | 24/24 PASS |
| 独立对抗 `verify_user_ingest_adversarial.py` | 29/29 PASS（新建，未改编码者断言） |
| 既有全套回归 | 全绿，regression_baseline --check 零差异 |
| F05 陈旧断言修正 | `verify_output_bridge_adversarial.py` 47/47 PASS（测试资产层，非产品缺陷） |
| py_compile | EXIT=0 |
| 零污染 | `~/.neuro-brain` + `data/knowledge-base` + `.baseline.json` 三处哈希零漂移 |
| 交付门禁 | **通过**，产品缺陷 0、阻断 0 |

独立对抗覆盖：工具入口、批量上限、项目库落点（磁盘级核对）、免审零待审、批次级聚合、幂等、缺省软降级、provenance 持久化三连击、失败降级、噪音拦截、分类分层、零 Key 降级、红线 mtime。

## 五、知识底座

- 新设计文档作为新资料编译入库，归入 `brain-orchestration` 主题，新增页 `user-material-ingest`。
- 编译后：43 页 / 6 主题 / 276 反链；orphan、悬空链接、缺失交叉引用、重复 slug、schema 漂移等 15 项检查全空。
- 未新增主题（无需管家确认主题变更）。

## 六、诚实边界

1. 语义拆条不硬编码：content 的保守切片无法理解跨句语义，高质量拆条依赖 codex 传 items；门控/去重仍生效。
2. 语义高危（承诺/金额/隐私/密钥）不在确定性层硬编码拦截，靠 AGENTS.md 提示 + 用户确认；需真正语义审核应显式走 `neuro_submit_output` 人审。
3. provenance 的 project/source V1 仅持久化到独立表，未写 memories.meta（避免改既有签名）。
4. 缺省 project 时项目库段 deferred，需调用方显式传 `project=<slug>` 才落项目库。
5. 本项目使用 MCP SDK（未用 CodeBuddy Agent SDK），SDK 确定性校验清单记 N/A。
6. 真实 DeepSeek Key、真实资料库 MCP、cron 常驻、并发压测仍属未覆盖项（环境无凭证/非本轮场景），不伪造。

## 七、使用方式

用户提供资料并说"帮我把这些存入库中"，Codex 按 AGENTS.md 约定：
1. 尽量拆成"一条一事实"用 `items` 传入；整篇 `content` 由工具保守拆条。
2. 要落某项目库时传 `project=<slug>`；不传则只落通用库并提示。
3. 回执汇报"存入 N / 合并 M / 拦截 K"；发现过时用 `neuro_correct` 修正。
