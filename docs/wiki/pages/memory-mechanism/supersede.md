---
title: 冲突消解 supersede
topic: memory-mechanism
entity_type: 机制
aliases: [冲突消解, supersede, 改朝换代, 纠错链, 事实替换]
sources: [raw/PRINCIPLES.md, raw/神经元大脑B版-现有功能完整讲解.md]
schema_version: v2
---
# 冲突消解 supersede

## 摘要
冲突消解用"标记废弃 + 审计链"代替物理删除：新事实另写一条，旧事实改为已废弃。检索只看活跃记忆，新旧版本不会互相打架，历史仍可追溯。

## 定义
冲突消解（supersede）指 `brain.py::correct()` 与 `store.py::supersede()` 处理事实变更的机制。它解决的是同一主题的新旧版本冲突，与去重（消除重复副本）和衰减（降低旧记忆权重）是三种不同的治理手段。

## 关键论点
- 触发于事实变化，如"会话存储用 Redis"改为"改用 Memcached"。
- correct() 做三件事：新内容作为新记忆写入，重要性设为 1.2。
- 旧记忆 status 由 active 改为 superseded，并记录 superseded_by = 新 id。
- 在 supersede_log 写审计链：旧 id → 新 id、原因、时间。
- 检索只查 active，历史保留可追溯，与 lore 双时态哲学一致。
- 纠错刻意跳过去重（skip_dedup=True），否则新旧相似会被误合并。
- 幽灵过滤：读回时用 superseded_contents 比对，Jaccard≥0.8 丢弃旧版本。

## 证据 / 来源
- 出自 [[semantic-dedup]] 对比；原文见 raw/PRINCIPLES.md §第 4 层：冲突消解（supersede）—— 用"改朝换代"代替"删除重写"
- 出自 correct() 三步与审计链；原文见 raw/神经元大脑B版-现有功能完整讲解.md §4.5 第 4 层：冲突消解（supersede）—— "改朝换代"代替删除
- 出自幽灵记忆补丁；原文见 raw/神经元大脑B版-现有功能完整讲解.md §4.10 补丁层：把"半成品"补成闭环（8 批次精华）

## 关联
- 基础：[[quality-gate]], [[semantic-dedup]]
- 对比：[[temporal-decay]]（状态废弃 vs 权重衰减）
- 应用：[[engine-router]], [[rrf-fusion]], [[token-budget-gate]], [[snapshot-to-vault]]
