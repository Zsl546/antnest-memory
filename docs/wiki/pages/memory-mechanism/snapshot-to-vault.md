---
title: 单向投影 snapshot_to_vault
topic: memory-mechanism
entity_type: 机制
aliases: [单向投影, snapshot_to_vault, 防反污染, 只读视图]
sources: [raw/PRINCIPLES.md, raw/神经元大脑B版-现有功能完整讲解.md]
schema_version: v2
---
# 单向投影 snapshot_to_vault

## 摘要
单向投影把记忆从 SQLite 单向生成为 Markdown 供 Obsidian 只读浏览，禁止从展示端回写引擎。它防止人工随意编辑污染经过治理的权威数据。

## 定义
单向投影（snapshot_to_vault）指 `brain.py::snapshot_to_vault()` 的导出机制：SQLite 是权威数据源，Markdown 是派生的可读视图。生成的每个文件开头都标注"由 Neuro-Orchestrator 自动生成，人工修改将在下次快照被覆盖"。

## 关键论点
- 数据流向：SQLite（权威）→ 生成 Markdown → Obsidian（只读展示）。
- 文件开头声明自动生成，人工改动下次快照会被覆盖。
- 单向保证引擎数据永远干净，Obsidian 仅是可读视图。
- 与路由分发相反：路由是写侧扩散，投影是读侧收敛为一份展示。
- 外化层 lore-kb 的 Markdown 也在投影阶段统一生成。

## 证据 / 来源
- 出自 [[rrf-fusion]] 下游；原文见 raw/PRINCIPLES.md §第 7 层：单向投影（snapshot_to_vault）—— 防止人工编辑反污染
- 出自单向流动与文件声明；原文见 raw/神经元大脑B版-现有功能完整讲解.md §4.9 投影层（snapshot_to_vault）—— 单向防反污染
- 出自外化层生成时机；原文见 raw/神经元大脑B版-现有功能完整讲解.md §4.4 第 3 层：分层路由（EngineRouter）—— 治"功能重叠"

## 关联
- 基础：[[engine-router]], [[rrf-fusion]], [[token-budget-gate]]
- 对比：[[quality-gate]], [[semantic-dedup]], [[supersede]], [[temporal-decay]]（写侧治理 vs 读侧展示）
- 应用：无（链路末端，仅供人工浏览）
