---
title: 语义去重 Deduper
topic: memory-mechanism
entity_type: 机制
aliases: [语义去重, Deduper, SimHash去重, 三级判重]
sources: [raw/PRINCIPLES.md, raw/神经元大脑B版-现有功能完整讲解.md]
schema_version: v2
---
# 语义去重 Deduper

## 摘要
语义去重在门控后判断候选记忆是否已存在，用 SHA-256、SimHash 汉明距离与 Jaccard 三级递进判据拦住重复内容。命中后不新增记录，只给旧记忆的访问次数加一。

## 定义
语义去重（Deduper）指 `dedup.py` 的三级判重流程：先用 SHA-256 精确哈希识别完全相同的文本，再用 64 位 SimHash 指纹的汉明距离识别近似重复，最后用 token 集合的 Jaccard 相似度兜底中文短句。它与纠错（supersede）不同：去重消除的是"同一件事的重复副本"，纠错处理的是"同一件事的新旧版本"。

## 关键论点
- 第一级：SHA-256 精确哈希，一字不差即 O(1) 判为重复。
- 第二级：中文按 bigram（相邻两字）分词，英文按整词，保留顺序信息。
- SimHash：token 词频加权后对 64 位向量逐位投票，取符号得指纹。
- 汉明距离（不同二进制位数）≤5 判为近似重复，阈值 hamming_threshold=5。
- 第三级：Jaccard = 交集/并集，≥0.6 判重复，补中文短句灵敏度不足。
- 原例："偏好函数式编程"两句 Jaccard=13/20=0.65，判重合并。
- 命中重复不新增，旧记忆 access_count += 1，等价于提升其权重。
- 纠错调用刻意 skip_dedup=True，否则新旧事实相似会被误判重复。

## 证据 / 来源
- 出自 [[quality-gate]] 下游；原文见 raw/PRINCIPLES.md §第 2 层：语义去重（Deduper）—— 同一件事只记一次
- 出自三级判据与阈值；原文见 raw/神经元大脑B版-现有功能完整讲解.md §4.3 第 2 层：语义去重（Deduper）—— 同一件事只记一次
- 出自降噪阈值真实值；原文见 raw/神经元大脑B版-现有功能完整讲解.md §8.1 降噪阈值真实值（出处：config.py）

## 关联
- 基础：[[quality-gate]]
- 对比：[[supersede]], [[temporal-decay]]（去重消副本 vs 纠错留痕 vs 时间退权）
- 应用：[[engine-router]], [[rrf-fusion]], [[token-budget-gate]], [[snapshot-to-vault]]
