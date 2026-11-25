---
title: 用户资料入库 neuro_ingest
topic: brain-orchestration
entity_type: 机制
aliases: [用户资料入库, neuro_ingest, 用户资料入大脑]
sources: [raw/用户资料入库功能-设计-R1修订.md]
schema_version: v2
---
# 用户资料入库 neuro_ingest

## 摘要
用户主动向 Codex 提供资料并说"帮我把这些存入库中"时，经确定性工具 `neuro_ingest` 按既有写入链入库。它与"codex 自产输出回写"是两条不同来源的路径：用户资料是可信权威源，只走写入门控并直接落通用库与项目库，不经 judge（模型裁决器）语义审核、不入待审队列。

## 定义
`neuro_ingest` 是追加到 MCP（Model Context Protocol，模型上下文协议）工具层的第 7 个工具（既有 6 个工具字节不动）。它不发明新的写入逻辑，而是把用户资料保守拆成"一条一事实"后逐条调用既有 `NeuroBrain.remember`（QualityGate 门控→Deduper 去重→分类→分层→落通用记忆库），在此之上纯加法叠加两段：项目库落点（经 kb_factory 临时构造 ProjectBrain）与 provenance（来源溯源）持久化（独立表）。

## 关键论点
- **双轨分流**：用户主动资料 → `neuro_ingest`；codex 自产输出 → `neuro_submit_output`。两套类型口径并存不混用：ingest 用 8 类（fact/decision/preference/skill/entity/temporal/summary/feedback），submit_output 用 6 类风险目（process_log/code_artifact/fact/decision/conclusion/commitment）。
- **免审直落**：review（裁决）段确定性标注 `ACCEPTED_DIRECT / user_authoritative / pending_id=None`，不构造 OutputBridge、不调 judge、不入待审队列；即便零 Key（无凭证）也不会产生 NEED_HUMAN 待审项。用户是权威源，再过语义审核属范畴错配。
- **防噪音不减**：QualityGate（长度/噪音模式/信息密度）与 Deduper（精确哈希/汉明≤5/Jaccard≥0.6）在 `brain.remember` 内照常执行；顺序处理使批内与跨批去重天然统一，ingest 不另写去重逻辑。
- **拆条与控 token**：codex 语义拆条为主（传 items），工具确定性保守拆条兜底（传 content）；条数超 max_items（默认 200、硬上限 500）计入 truncated 不静默丢弃；回执只返回计数 + id + 摘要，不回传正文全文。
- **项目库落点（Q2）**：指定 project 时经 kb_factory(slug) 临时 ProjectBrain，用 `source_url="user://ingest/{source}/{project}/{sha256(content)[:16]}"` 落项目库并 distill 摘要，与 codex 输出的 `output-*` provenance 物理区分；三向回执（storage/summary/review）为批次级聚合，逐条累加不被后条覆盖；缺省 project 软降级——通用库照常写、项目库段 deferred 并提示指定项目，不自动猜、不硬失败。
- **provenance 持久化（Q4）**：新增独立表 `ingest_provenance`（mem_id/source/project/kb_node_id/sync_status/at），append-only；stored 记新 id、duplicate 记被合并原 id、rejected 不写；不改 `brain.remember`/`store.insert` 签名，不并入既有 SCHEMA。
- **失败降级**：单条 remember 抛异常记 errors 继续下一条、不回滚；provenance 写失败主写入保留并标 partial；整体异常返回 ok=False 不向 MCP 层抛。
- **纯加法论证**：新增 2 模块（user_ingest.py、ingest_provenance.py）+ mcp_server 追加 1 工具/1 分支 + AGENTS.md 段落 + 24 条验收脚本；既有 6 工具、OutputBridge、brain/gate/dedup/store/router/config/kb_manager 的方法体与签名零改动。

## 证据 / 来源
- 出自用户拍板 4 项决策与 Q2/Q4 纯加法实现路径；原文见 raw/用户资料入库功能-设计-R1修订.md §0 速览、§2 关键决策表
- 出自免审直落、三向回执与 provenance 区分；原文见 raw/用户资料入库功能-设计-R1修订.md §D2 用户资料 vs codex 输出、§D4 落点与三向同步
- 出自 provenance 独立表 DDL 与写入；原文见 raw/用户资料入库功能-设计-R1修订.md §D5、§3.4
- 出自拆条规则、控 token 与失败降级；原文见 raw/用户资料入库功能-设计-R1修订.md §D3、§5 验收标准
- 出自 AGENTS.md 触发约定草案；原文见 raw/用户资料入库功能-设计-R1修订.md §4

## 关联
- 分流对照：[[output-writeback-contract]], [[responsibility-boundaries]]
- 免审 vs 三级裁决：[[three-tier-adjudication]]
- 项目库落点：[[project-vector-brain-integration]]
- 同类追加工具：[[neuro-get-guidance]]
- 编排基础：[[cortex-dual-loop]], [[five-environment-brains]], [[rrf-decision-support]]
- 运行时观测：[[internal-guardian]]
