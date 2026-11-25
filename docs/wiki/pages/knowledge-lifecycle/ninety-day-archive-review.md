---
title: 90 天归档待审
topic: knowledge-lifecycle
entity_type: 机制
aliases: [90天归档待审, 90天压缩待审, 压缩待审, pending_review, compress_after_days]
sources: [raw/项目级向量知识库与记忆生命周期设计.md, raw/新增功能工作原理说明.md, raw/落地清单-纯增量.md]
schema_version: v2
---
# 90 天归档待审

## 摘要
未访问满 90 天的记忆进入归档待审状态，由人抽检后定稿或驳回恢复。该阶段是纯归档待审，不产出摘要。

## 定义
90 天归档待审是 TTL（生存时间）状态机的第一级：`lifecycle_review` 表中记录标记为 `pending_review`（压缩待审），记忆退出主检索面，`memories.status` 置为 `compressed`。人抽检通过后定稿；驳回则改回 `active` 并删除已关联的摘要，可回滚。**该阶段不产生摘要**——摘要生成属于独立的精简提炼功能（见 [[distill]]），与 TTL 处置无关，不可混为一谈。

## 关键论点
- 触发条件是 `last_access ≥ 90 天` 的时间阈值，无前置语义判定。
- 该级为纯归档待审，不产出摘要；摘要归 [[distill]] 独立功能。
- 抽检通过后定稿，驳回则恢复 `active`、可回滚。
- 写墓碑 `action=compress` 留审计（见 [[provenance-and-tombstone]]）。
- 仅扫 `active` 记忆；`archived` 记忆不参与 TTL。
- 阈值由 `compress_after_days`（默认 90）配置，改动不碰代码。

## 证据 / 来源
- 出自 90 天级状态转移与 `pending_review` 抽检驳回；原文见 raw/项目级向量知识库与记忆生命周期设计.md §9.1 生命周期状态机
- 出自第一级工作流程；原文见 raw/新增功能工作原理说明.md §二 模块 6：lifecycle.py 第一级·90 天
- 出自阈值默认值与待审语义；原文见 raw/落地清单-纯增量.md §6.1 lifecycle.yaml
- 出自两级扫描对象区分；原文见 raw/项目级向量知识库与记忆生命周期设计.md §8.3 钩子 / 流水线接口

## 关联
- 基础：[[ttl-lifecycle-state-machine]], [[project-vector-knowledge-base]]
- 对比：[[hundred-twenty-day-delete-candidate]]（归档待审 vs 删除候选）
- 应用：[[provenance-and-tombstone]], [[distill]], [[contamination-defense]], [[global-curated-layer]]
