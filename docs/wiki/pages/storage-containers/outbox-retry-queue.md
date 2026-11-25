---
title: outbox 重试队列
topic: storage-containers
entity_type: 组件
aliases: [投递重试队列, outbox 表, 失败重放队列, 写入可靠性补丁]
sources: [raw/存储容器分类与内容详解.md, raw/神经元大脑B版-现有功能完整讲解.md]
schema_version: v2
---
# outbox 重试队列

## 摘要
outbox 是 ① 中枢主库内承载投递失败重试的表，也是补丁模块 outbox.py 的名字。它把引擎写入失败的条目暂存，按指数退避重放，修补失败即永久丢失的 P0（最高优先级）隐患。

## 定义
物理上 outbox 是 memory.db 的一张表，字段 layer（目标引擎）、payload（投递内容）、status、attempts（重试次数）、next_retry（下次重试时间）。逻辑上 outbox.py 实现入队、指数退避重放与对账，对账只报告不改数据。memories 存记忆本体，outbox 存投递欠账。

## 关键论点
- 仅当同步投递返回 error 时入队；端口不通时仍返回 stored，同时入队 pending:1。
- 指数退避间隔 5s → 10s → 20s …，上限 300 秒，避免失败风暴。
- 修复目标 URL 后重放，条目置为 done；验证记录"失败入队→重放→done"闭环。
- 属补丁批次 2（写入可靠性），验收通过；纯加法，不改函数签名与返回值。
- 家目录早期主库实测无 outbox 表，新连接在 MemoryStore.__init__ 时按需补建，老库零迁移。
- scheduler.py 让重放自动跑（cron 定时任务）；cli.py 提供 outbox 子命令。
- outbox 只解决外部引擎投递，不替代 memories 本地落盘；零 Key（密钥）降级时无外部投递可入队。

## 证据 / 来源
- 出自 [[sqlite-main-database]]；原文见 raw/存储容器分类与内容详解.md §① 中枢主库·9 张表
- 出自 [[engine-router]]；原文见 raw/神经元大脑B版-现有功能完整讲解.md §4.10 补丁层·② 投递队列
- 出自 [[storage-containers-overview]]；原文见 raw/神经元大脑B版-现有功能完整讲解.md §4.8 存储层
- 出自 [[cortex-dual-loop]]；原文见 raw/神经元大脑B版-现有功能完整讲解.md §8.3 8 批次补丁验收
- 出自 [[permanent-memory]]；原文见 raw/存储容器分类与内容详解.md §① 中枢主库·真实状态

## 关联
- 基础：[[storage-containers-overview]], [[sqlite-main-database]]
- 对比：[[knowledge-base-resident-container]], [[environment-brain-databases]]
- 应用：[[project-folder-isolation]], [[global-curated-physical-layout]], [[engine-router]]
