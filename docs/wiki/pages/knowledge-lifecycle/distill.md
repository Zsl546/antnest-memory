---
title: 精简提炼 Distill
topic: knowledge-lifecycle
entity_type: 方法
aliases: [精简提炼, 提炼摘要, 压缩摘要, distill, 摘要生成]
sources: [raw/项目级向量知识库与记忆生命周期设计.md, raw/新增功能工作原理说明.md, raw/落地清单-纯增量.md]
schema_version: v2
---
# 精简提炼 Distill

## 摘要
精简提炼是把采集内容浓缩为摘要的独立功能，语义路径由 judge（判定器）把门，不可用时降级为抽取式处理。它与 TTL（生存时间）的归档/删除处置无关。

## 定义
精简提炼（distill）指把网页正文或长记忆提炼为短摘要并写入项目库 `distilled/`（提炼摘要）子目录的过程。语义路径依赖 judge 做语义判定与摘要生成，使用快速低价 LLM（Large Language Model，大语言模型）档；当 judge 不可用（限流/故障，`judge=None`）时按降级链降级为抽取式处理，保证吞吐不失控。**边界**：它是独立于 TTL 状态机（见 [[ttl-lifecycle-state-machine]]）的功能，不承担 90 天归档待审或 120 天删除候选的处置职责；后者是纯时间触发的生命周期流转，不依赖精简提炼产摘要。

## 关键论点
- 精简提炼是独立功能，与 TTL 生命周期无依赖、不绑定。
- 语义路径：judge 做相关性/事实性判定并生成摘要。
- 抽取式降级：judge 不可用时退回抽取式处理，吞吐降但不失控。
- 污长文先清洗切片、只送候选片段，节省词元（token）。
- judge 置信度 < 0.6 升级人终审，不升级更贵模型。
- 摘要入 `distilled/`，与原始剪藏 `raw/` 分目录存放。

## 证据 / 来源
- 出自提炼摘要入 `distilled/` 目录；原文见 raw/项目级向量知识库与记忆生命周期设计.md §14 参考架构图
- 出自摘要生成档位与切片预算；原文见 raw/项目级向量知识库与记忆生命周期设计.md §5 模型组合与任务分派
- 出自 judge 降级链与低置信升级；原文见 raw/项目级向量知识库与记忆生命周期设计.md §5 降级链
- 出自正文抽取与 judge 工作原理；原文见 raw/新增功能工作原理说明.md §二 模块 3、模块 4
- 出自 MVP（最小可行产品）功能属性；原文见 raw/落地清单-纯增量.md §2.1 新代码模块

## 关联
- 基础：[[contamination-defense]], [[project-vector-knowledge-base]]
- 对比：[[ttl-lifecycle-state-machine]]（独立提炼 vs 生命周期处置）, [[ninety-day-archive-review]], [[hundred-twenty-day-delete-candidate]]
- 应用：[[global-curated-layer]], [[provenance-and-tombstone]]
