---
title: 陈旧衰减 temporal_weight
topic: memory-mechanism
entity_type: 机制
aliases: [陈旧衰减, temporal_weight, 指数衰减, 遗忘曲线, 时间衰减]
sources: [raw/PRINCIPLES.md, raw/神经元大脑B版-现有功能完整讲解.md]
schema_version: v2
---
# 陈旧衰减 temporal_weight

## 摘要
陈旧衰减用指数忘却曲线与访问加成为记忆定权，让久未使用的旧记忆自动退居二线。权重过低者被归档，不再参与检索。

## 定义
陈旧衰减（temporal_weight）指 `fusion.py::temporal_weight()` 按"距上次访问天数"与访问次数计算记忆权重的过程，参数在 `config.py::DecayConfig`。它按"用进废退"而非"喜新厌旧"工作：老记忆若最近仍被命中，就仍算新鲜。

## 关键论点
- 权重 = 重要性 × exp(−λ×距上次访问天数) × (1+0.15×ln(1+访问次数))。
- λ = ln2 / 半衰期，half_life_days 默认 30 天。
- 忘却曲线：30 天未访问权重减半，60 天剩 1/4，90 天剩 1/8。
- 访问加成：每次命中 access_count += 1，核心偏好可对抗衰减。
- 归档：maintain() 把权重 < archive_below=0.05 的 active 记忆标为 archived。
- 衰减基准是上次访问时间，不是创建时间。

## 证据 / 来源
- 出自 [[rrf-fusion]] 上游；原文见 raw/PRINCIPLES.md §第 5 层：陈旧衰减（temporal_weight）—— 让旧记忆自动"退居二线"
- 出自公式与参数；原文见 raw/神经元大脑B版-现有功能完整讲解.md §4.6 第 5 层：陈旧衰减（temporal_weight）—— 旧记忆退居二线
- 出自降噪阈值真实值；原文见 raw/神经元大脑B版-现有功能完整讲解.md §8.1 降噪阈值真实值（出处：config.py）

## 关联
- 基础：[[semantic-dedup]], [[supersede]]
- 对比：[[quality-gate]]（入口拒收 vs 用进废退）
- 应用：[[engine-router]], [[rrf-fusion]], [[token-budget-gate]], [[snapshot-to-vault]]
