---
title: SQLite 中枢主库
topic: storage-containers
entity_type: 组件
aliases: [中枢主库, memory.db, SQLite主库, 权威数据源]
sources: [raw/存储容器分类与内容详解.md, raw/神经元大脑B版-现有功能完整讲解.md]
schema_version: v2
---
# SQLite 中枢主库

## 摘要
~/.neuro-brain/memory.db 是权威数据源（source of truth），记忆先落这里再投外部引擎。它由 store.py 的 MemoryStore 以 sqlite3 管理，开启 WAL（预写日志），用 9 张表承载记忆、审计、队列与生命周期。

## 定义
默认路径 ~/.neuro-brain/memory.db，可用 NEURO_DB_PATH 覆盖，演示在 demo/.demo_home/memory.db，落盘即永久。9 表 = 原有 5 表 + 1 张 FTS5（全文搜索，Full-Text Search）虚拟表 + 扩展 4 表，扩展表仍在同一库。

## 关键论点
- MemoryStore 设 WAL、synchronous=NORMAL、busy_timeout=5000。
- memories 存 exact_hash（精确哈希）、simhash、content、status。
- status 含 active/superseded/archived/compressed/deleted 五态。
- access_log 记命中；supersede_log 记纠错审计链。
- memories_fts 由触发器同步 content，加速全文检索。
- 扩展表有 lifecycle_review、kb_staging、kb_provenance、tombstone。
- kb_staging 用 (project, content_hash) 唯一键幂等去重。
- 家目录主库实测仅 4 表；完整 9 表在 /tmp 验证库，老库零迁移。

## 证据 / 来源
- 出自 [[storage-containers-overview]]；原文见 raw/存储容器分类与内容详解.md §① 中枢主库·装什么
- 出自 [[outbox-retry-queue]]；原文见 raw/存储容器分类与内容详解.md §① 中枢主库·9 张表
- 出自 [[supersede]]；原文见 raw/神经元大脑B版-现有功能完整讲解.md §4.5 冲突消解
- 出自 [[provenance-and-tombstone]]；原文见 raw/存储容器分类与内容详解.md §① 中枢主库·9 张表
- 出自 [[permanent-memory]]；原文见 raw/神经元大脑B版-现有功能完整讲解.md §4.8 存储层

## 关联
- 基础：[[storage-containers-overview]], [[permanent-memory]]
- 对比：[[environment-brain-databases]], [[knowledge-base-resident-container]], [[global-curated-physical-layout]]
- 应用：[[outbox-retry-queue]], [[project-folder-isolation]]
