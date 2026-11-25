---
title: token 预算闸门 cap_results
topic: memory-mechanism
entity_type: 配置项
aliases: [token预算闸门, cap_results, 预算裁剪, 注入预算]
sources: [raw/PRINCIPLES.md, raw/神经元大脑B版-现有功能完整讲解.md]
schema_version: v2
---
# token 预算闸门 cap_results

## 摘要
token 预算闸门在 MCP 出口按 token_budget=1800 裁剪注入内容，最多返回 12 条，确保送给 Codex 的上下文可控。它把融合后的候选压到预算内，是降噪链路的最后一道闸。

## 定义
token 预算闸门指 `budget.py::cap_results` 在出口执行的裁剪：按融合分排序后截断到 token 预算与条数上限。参数 `token_budget`（词元预算）=1800、`max_results`（最多返回条数）=12，定义在 `config.py::FusionConfig`。

## 关键论点
- 排序后按 token_budget=1800 裁剪，只保留最相关的记忆。
- max_results=12 限制单次注入的最多条数。
- 前置低分过滤：融合分 < score_threshold=0.05 的召回先被丢弃。
- 补丁 5 让原为死配置的预算真正生效：在 MCP 出口裁剪。
- scheduler 让维护与 outbox 自动跑，预算裁剪随之常态执行。
- 与入口门控相对：门控管"能不能进"，预算闸门管"能进多少"。

## 证据 / 来源
- 出自 [[rrf-fusion]] 末端；原文见 raw/PRINCIPLES.md §第 6 层：RRF 检索融合 —— 把多路推荐合成一张干净清单
- 出自裁剪参数；原文见 raw/神经元大脑B版-现有功能完整讲解.md §4.7 第 6 层：RRF 检索融合 —— 多路推荐合成一张干净清单
- 出自降噪阈值真实值；原文见 raw/神经元大脑B版-现有功能完整讲解.md §8.1 降噪阈值真实值（出处：config.py）
- 出自补丁 5 预算与调度；原文见 raw/神经元大脑B版-现有功能完整讲解.md §4.10 补丁层：把"半成品"补成闭环（8 批次精华）

## 关联
- 基础：[[rrf-fusion]], [[temporal-decay]]
- 对比：[[quality-gate]], [[engine-router]]
- 应用：[[snapshot-to-vault]], [[semantic-dedup]], [[supersede]]
