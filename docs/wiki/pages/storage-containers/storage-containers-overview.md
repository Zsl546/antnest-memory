---
title: 七类存储容器总览
topic: storage-containers
entity_type: 架构
aliases: [7类存储容器, 存储容器总览, 物理常驻容器]
sources: [raw/存储容器分类与内容详解.md, raw/神经元大脑B版-现有功能完整讲解.md]
schema_version: v2
---
# 七类存储容器总览

## 摘要
神经元大脑把数据分为 7 类物理常驻容器：中枢主库、多环境库、巩固层、图谱层、调度层、文件投影层、知识库常驻层。① 是唯一权威源，扩展表在 ①、文件本体在 ⑦。

## 定义
探测：① memory.db（SQLite + WAL 预写日志）；② envs/*.db（每环境独立）；③ hindsight-data 卷（嵌入式 PostgreSQL）；④ lore-db-data 卷（PostgreSQL + pgvector 向量扩展）；⑤ mos-neo4j-data / mos-qdrant-data 卷（Neo4j 图库 + Qdrant 向量库）；⑥ Obsidian / lore-kb 的 Markdown 文件；⑦ data/knowledge-base/ 的 .node.json 文件。kb_staging、kb_provenance、tombstone 三表在 ①，是表非独立文件。

## 关键论点
- ① 中枢主库是权威数据源（source of truth），记忆先落这里再投外部引擎。
- ② 五环境库物理隔离，总大脑 Cortex（皮层）只审核、不持有任何环境库句柄。
- ③④⑤ 是专业分馆：巩固层事实、图谱层实体关系、调度层技能与多类型记忆。
- ⑥ 是单向 Markdown 投影，只读，不作权威源。
- ⑦ 是知识库文件侧落点，2026-11-22 由 /tmp 临时目录改为项目内物理常驻。
- 数据流向：写入先落 ①，按类型精准投递 ③④⑤，投影到 ⑥，知识节点落 ⑦。
- 诚实边界：MemOS 存储当前为空；零 Key（密钥）降级是预期行为。

## 证据 / 来源
- 出自 [[sqlite-main-database]]；原文见 raw/存储容器分类与内容详解.md §总览：7 大类存储容器
- 出自 [[environment-brain-databases]]；原文见 raw/存储容器分类与内容详解.md §② 多环境库
- 出自 [[knowledge-base-resident-container]]；原文见 raw/存储容器分类与内容详解.md §⑦ 知识库常驻层
- 出自 [[snapshot-to-vault]]；原文见 raw/神经元大脑B版-现有功能完整讲解.md §4.9 投影层
- 出自 [[project-folder-isolation]]；原文见 raw/存储容器分类与内容详解.md §数据如何流动

## 关联
- 基础：[[permanent-memory]]
- 对比：[[engine-router]]
- 应用：[[sqlite-main-database]], [[environment-brain-databases]], [[knowledge-base-resident-container]], [[project-folder-isolation]], [[global-curated-physical-layout]], [[outbox-retry-queue]]
