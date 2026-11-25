---
title: RRF 检索融合
topic: memory-mechanism
entity_type: 方法
aliases: [RRF检索融合, 倒数排名融合, Reciprocal Rank Fusion, 多路融合]
sources: [raw/PRINCIPLES.md, raw/神经元大脑B版-现有功能完整讲解.md]
schema_version: v2
---
# RRF 检索融合

## 摘要
RRF（Reciprocal Rank Fusion，倒数排名融合）把多路召回按排名而非分数合并，消除跨引擎打分尺度不可比的冲突。本地实现再叠加 SimHash 语义分、低分过滤与 token 预算裁剪。

## 定义
RRF 检索融合指 `fusion.py::rrf_fuse()` 与 `brain.py::recall()` 的召回合并流程。它不比较各源绝对分数（如 Hindsight 0~100 与 lore 余弦 0~1），只累加每个记忆在各结果集中的名次倒数，因此排名是无量纲的。

## 关键论点
- 融合分(m) = Σ 1 / (k + rank_源(m))，k = rrf_k = 60。
- k 用于压制第 1 名的 1/1，防止单源高分压倒多源共识。
- 示例：记忆 X 两源第 1、第 3 得 0.0164+0.0159=0.0323，排在仅单源第 2 的 Y 之前。
- 最终分数 = 0.7×RRF + 0.3×本地 SimHash 语义分。
- 滤掉融合分 < score_threshold=0.05 的低分召回。
- 实现现状：零 Key 模式只有 local 一路，多源框架已就位；补丁 1 已纳入引擎读回内容。

## 证据 / 来源
- 出自 [[temporal-decay]] 下游；原文见 raw/PRINCIPLES.md §第 6 层：RRF 检索融合 —— 把多路推荐合成一张干净清单
- 出自公式与叠加参数；原文见 raw/神经元大脑B版-现有功能完整讲解.md §4.7 第 6 层：RRF 检索融合 —— 多路推荐合成一张干净清单
- 出自引擎读回补丁；原文见 raw/神经元大脑B版-现有功能完整讲解.md §4.10 补丁层：把"半成品"补成闭环（8 批次精华）

## 关联
- 基础：[[quality-gate]], [[semantic-dedup]], [[engine-router]], [[supersede]], [[temporal-decay]]
- 对比：[[snapshot-to-vault]]
- 应用：[[token-budget-gate]]
