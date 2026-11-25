---
title: 三级分级裁决链
topic: brain-orchestration
entity_type: 机制
aliases: [三级裁决链, 分级裁决链, 三级裁决]
sources: [raw/总大脑与codex职责边界-输出回写契约设计.md]
schema_version: v2
---
# 三级分级裁决链

## 摘要
三级分级裁决链把 Codex 回流输出按风险分级：第一道总大脑无条件审核，第二道人工终审处理"处理不了/高危"，旁路确定性短路直接拒绝或判重。

## 定义
总大脑审核 = 编排 + 决策，四输入（submission、verdict、checks、risk）三动作（确定性复核、升级判定、风险门），输出 ReviewDecision（decision/reviewer/升级原因/置信度/checks 快照/是否可提交精选）。语义只由可注入的 judge（判定器）回调产出，总大脑不做关键词硬编码。

## 关键论点
- 第一道：所有回流输出无条件过总大脑审核（默认必过）。
- 旁路短路：gate 不过（噪音/过短）直接 rejected；dedup 命中且语义一致判 duplicate。
- 第二道人终审：judge 返回 NEED_HUMAN（需人工）/低置信/异常/未知标签时触发。
- 其他升级触发：语义冲突、不可逆承诺类、审核抛异常、risk=CRITICAL。
- 风险三级：ROUTINE（process_log/code_artifact/fact）、DECISION（decision/conclusion）、CRITICAL（commitment/PROMOTE/DELETE）。
- DECISION 提交精选需人审；CRITICAL 直接升级人终审，总大脑不放行。
- 每次状态迁移写审计：reviewer/reason/confidence/risk/action/submit_id。
- 无 judge 时 CRITICAL 仍强制升级，保守不自动放行。

## 证据 / 来源
- 出自三级裁决速览表；原文见 raw/总大脑与codex职责边界-输出回写契约设计.md §0. 速览（供管家节点 60 秒审阅）
- 出自审核机制四输入三动作；原文见 raw/总大脑与codex职责边界-输出回写契约设计.md §18.1 "总大脑审核"到底是什么机制（回答 D4-问题1）
- 出自"处理不了"标准；原文见 raw/总大脑与codex职责边界-输出回写契约设计.md §18.2 "处理不了"的可判定标准（回答 D4-问题2）
- 出自"高危"风险分级表；原文见 raw/总大脑与codex职责边界-输出回写契约设计.md §18.3 "高危"的可判定标准（回答 D4-问题3）
- 出自三级状态机审计；原文见 raw/总大脑与codex职责边界-输出回写契约设计.md §18.4 三级状态机（回答 D4-问题4）

## 关联
- 基础：[[responsibility-boundaries]], [[output-writeback-contract]]
- 对比：[[cortex-dual-loop]]
- 应用：[[five-environment-brains]], [[neuro-get-guidance]], [[project-vector-brain-integration]], [[rrf-decision-support]]
- 观测与分流：[[internal-guardian]], [[user-material-ingest]]
