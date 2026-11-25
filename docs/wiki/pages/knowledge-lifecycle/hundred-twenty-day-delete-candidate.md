---
title: 120 天删除候选与人终审
topic: knowledge-lifecycle
entity_type: 机制
aliases: [120天删除候选, 删除候选, delete_candidate, delete_after_days, 人终审]
sources: [raw/项目级向量知识库与记忆生命周期设计.md, raw/新增功能工作原理说明.md, raw/落地清单-纯增量.md]
schema_version: v2
---
# 120 天删除候选与人终审

## 摘要
未访问满 120 天的记忆进入删除候选，必须经人终审确认才置为已删除。默认只标记不抹正文，可恢复。

## 定义
120 天删除候选是 TTL（Time-To-Live，生存时间）状态机的第二级：扫描 `last_access ≥ 120 天` 的记忆（含已 `compressed` 者，其时钟未刷新），在 `lifecycle_review` 表标记 `delete_candidate`。人终审确认后才置 `memories.status='deleted'` 并写墓碑 `action=delete`；驳回则保持现状并刷新时钟。默认 `delete_erase_text=false`，仅标记加墓碑、正文保留，可恢复。

## 关键论点
- 进入候选不等于删除：必须人终审确认才执行。
- 扫描覆盖 `active` 与已 `compressed`，其 `last_access` 未变而累计到期。
- 默认只标记不抹正文，可恢复（见 [[provenance-and-tombstone]]）。
- 高危动作列入 `require_human_for`，闸门是状态机必经节点。
- 驳回则刷新时钟继续保留，不产生副作用。
- 阈值由 `delete_after_days`（默认 120）配置，零改动现有代码。

## 证据 / 来源
- 出自删除候选状态转移与可恢复表述；原文见 raw/项目级向量知识库与记忆生命周期设计.md §9.1 生命周期状态机
- 出自第二级工作流程；原文见 raw/新增功能工作原理说明.md §二 模块 6：lifecycle.py 第二级·120 天
- 出自 `delete_after_days` 与 `delete_erase_text` 配置；原文见 raw/落地清单-纯增量.md §6.1 lifecycle.yaml
- 出自 `dispose()` 删除处置接口；原文见 raw/项目级向量知识库与记忆生命周期设计.md §8.3 钩子 / 流水线接口

## 关联
- 基础：[[ttl-lifecycle-state-machine]], [[project-vector-knowledge-base]]
- 对比：[[ninety-day-archive-review]]（归档待审 vs 删除候选）
- 应用：[[contamination-defense]], [[provenance-and-tombstone]], [[distill]], [[global-curated-layer]]
