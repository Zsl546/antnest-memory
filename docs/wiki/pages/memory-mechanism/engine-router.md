---
title: 分层路由 EngineRouter
topic: memory-mechanism
entity_type: 机制
aliases: [分层路由, EngineRouter, 路由分发, 精准投递]
sources: [raw/PRINCIPLES.md, raw/神经元大脑B版-现有功能完整讲解.md]
schema_version: v2
---
# 分层路由 EngineRouter

## 摘要
分层路由在去重后按记忆类型把每条记忆只投递到 1~2 个引擎，从源头消除"同一内容写满五处"的重叠噪音。引擎未启用时自动降级，只保留本地存储。

## 定义
分层路由（EngineRouter）指 `router.py` 先用关键词规则把记忆分成 10 类（classify_type），再查 `config.py::DecayRouterWeights.route_map` 决定目标层的过程。它与唯一入口（门面模式）配合：中枢负责治理与分发，五个引擎只各司其职，不承担跨层治理。

## 关键论点
- 分类规则：含"决定/采用"→ decision，含"上周/去年"→ temporal。
- fact → hindsight + lore；experience → hindsight；entity/temporal → lore。
- decision → hindsight + lore_kb；preference → hindsight + mos。
- skill → mos + hindsight；summary/reference → lore_kb；feedback → hindsight。
- 理由：实体与时间关系靠 lore 图谱与双时态，技能结晶靠 MemOS，摘要靠外化层。
- 优雅降级：无 Key 时 target_layers() 过滤未启用层，仅留本地，系统仍完整可用。

## 证据 / 来源
- 出自 [[semantic-dedup]] 下游；原文见 raw/PRINCIPLES.md §第 3 层：分层路由（EngineRouter）—— 治"功能重叠"
- 出自 10 类路由表与降级逻辑；原文见 raw/神经元大脑B版-现有功能完整讲解.md §4.4 第 3 层：分层路由（EngineRouter）—— 治"功能重叠"
- 出自真实投递结果；原文见 raw/神经元大脑B版-现有功能完整讲解.md §8.2 投递与启动真实结果（出处：VERIFICATION-REPORT.md）

## 关联
- 基础：[[quality-gate]], [[semantic-dedup]]
- 对比：[[snapshot-to-vault]]（写入分发 vs 只读投影）
- 应用：[[supersede]], [[temporal-decay]], [[rrf-fusion]], [[token-budget-gate]]
