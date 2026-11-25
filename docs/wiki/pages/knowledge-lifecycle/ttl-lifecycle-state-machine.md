---
title: TTL 生命周期状态机
topic: knowledge-lifecycle
entity_type: 机制
aliases: [TTL状态机, 生命周期审核状态机, 时间分层两级, TTL]
sources: [raw/项目级向量知识库与记忆生命周期设计.md, raw/新增功能工作原理说明.md, raw/落地清单-纯增量.md]
schema_version: v2
---
# TTL 生命周期状态机

## 摘要
TTL（Time-To-Live，生存时间）状态机按"未访问天数"分两级处置冷记忆：90 天进归档待审，120 天进删除候选。它与现有按时间权重降权的 archive（归档）路径完全独立。

## 定义
TTL 状态机是 `lifecycle.py::review_once()` 实现的时间分层两级审核流程：第一级扫描 `status='active'` 且未访问满阈值者进入归档待审（见 [[ninety-day-archive-review]]）；第二级扫描未访问满更长阈值者进入删除候选（见 [[hundred-twenty-day-delete-candidate]]）。现有 archive 依 `temporal_weight < 0.05` 触发，仅退出检索不删不压；TTL 依 `last_access`（最后访问时间）天数触发。两者状态空间不重叠，`active_rows()` 只取 `active`，无竞态。

## 关键论点
- 两级均按 `last_access` 计时，被访问者刷新时钟自动退出候选。
- 90 天级与 120 天级为独立状态机，前后串联而非互斥。
- archive 路径 `brain.maintain()` 一行不改，与 TTL 互不调用。
- 所有高危处置都留审计记录（见 [[provenance-and-tombstone]]）。
- 无任何无人值守的硬删除：删需人终审，归档待人抽检。
- 状态写在 `lifecycle_review` 表，`memories` 表结构不变。

## 证据 / 来源
- 出自两级状态转移图与 archive 衔接表；原文见 raw/项目级向量知识库与记忆生命周期设计.md §9.1 生命周期状态机
- 出自流水线节点定义；原文见 raw/项目级向量知识库与记忆生命周期设计.md §4.1 E 执行循环
- 出自生命周期模块工作原理；原文见 raw/新增功能工作原理说明.md §二 模块 6：lifecycle.py
- 出自 TTL 状态转移验收门禁；原文见 raw/落地清单-纯增量.md §九 验收门禁

## 关联
- 基础：[[ninety-day-archive-review]], [[hundred-twenty-day-delete-candidate]], [[project-vector-knowledge-base]]
- 对比：现有 archive 降权归档（本主题外，见 [[temporal-decay]]）
- 应用：[[distill]], [[provenance-and-tombstone]], [[contamination-defense]], [[global-curated-layer]]
