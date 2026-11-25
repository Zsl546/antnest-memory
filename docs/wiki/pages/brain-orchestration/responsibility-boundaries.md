---
title: 四方职责边界
topic: brain-orchestration
entity_type: 概念
aliases: [职责边界, 总大脑与Codex职责边界, 四方角色]
sources: [raw/总大脑与codex职责边界-输出回写契约设计.md]
schema_version: v2
---
# 四方职责边界

## 摘要
体系划分四方角色：总大脑 Cortex（皮层）是默认第一道裁决者，Codex（AI 编程助手）是体系外单一窗口执行者，用户（人）仅在升级时终审，项目本地库只做存储。

## 定义
总大脑从"隐性"升为"显式默认裁决者"，取代 judge（判定器）在"决定落不落库"上的决策位置，但语义仍由可注入的 judge 产出。Codex 不直连库与内部方法，只调 MCP（Model Context Protocol，模型上下文协议）工具 neuro_*；用户复用 HITL（Human In The Loop，人在回路）队列；项目本地库句柄由工厂临时构造、用完即弃。

## 关键论点
- 总大脑：默认裁决者，+1 方法 review_output()，holds_env_db_handle=False。
- 总大脑不凭空判语义：judge 答"语义可不可信"，它答"放行/升级/丢弃"。
- Codex：体系外执行者，+2 工具 neuro_submit_output 与 neuro_get_guidance。
- Codex 无裁决权，输出先完整落库、再经审核才可能进精选。
- 用户（人）：最高裁决者，resolve_pending() 确认或驳回，仅在升级时介入。
- 项目本地库：纯存储，句柄由 kb_factory 临时构造、用完即弃。
- 纯加法：现有 4 工具、双循环 7 方法、judge.py 行为签名与语义均不改。

## 证据 / 来源
- 出自职责边界速览表；原文见 raw/总大脑与codex职责边界-输出回写契约设计.md §0. 速览（供管家节点 60 秒审阅）
- 出自总大脑裁决者定位；原文见 raw/总大脑与codex职责边界-输出回写契约设计.md §16.1 总大脑（Cortex）—— 从"隐性"到"显式默认裁决者"
- 出自 Codex 单一窗口；原文见 raw/总大脑与codex职责边界-输出回写契约设计.md §16.2 Codex —— 体系外执行者，单一窗口
- 出自用户与项目库角色；原文见 raw/总大脑与codex职责边界-输出回写契约设计.md §16.3 用户（人）—— 只在升级时介入
- 出自隔离与零退化；原文见 raw/总大脑与codex职责边界-输出回写契约设计.md §18.8 隔离与零退化（回答 D4-问题8）

## 关联
- 基础：[[five-environment-brains]], [[cortex-dual-loop]]
- 对比：[[neuro-get-guidance]]
- 应用：[[output-writeback-contract]], [[three-tier-adjudication]], [[project-vector-brain-integration]], [[rrf-decision-support]]
- 观测与分流：[[internal-guardian]], [[user-material-ingest]]
