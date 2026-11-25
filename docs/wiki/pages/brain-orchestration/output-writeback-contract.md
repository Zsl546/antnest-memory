---
title: 输出回写契约 neuro_submit_output
topic: brain-orchestration
entity_type: 方法
aliases: [neuro_submit_output, 输出回写契约, 回写契约]
sources: [raw/总大脑与codex职责边界-输出回写契约设计.md]
schema_version: v2
---
# 输出回写契约 neuro_submit_output

## 摘要
neuro_submit_output 是 Codex 把完整输出回写体系的 MCP（模型上下文协议）工具，一次提交串起格式门、落库、摘要、总大脑审核与三向回执，让输出经审核后才可能进精选层。

## 定义
调用形如 `neuro_submit_output(content, project, mem_type, submit_to_curated, task_ref)`，经 OutputBridge（回写协调器）。契约要求一次 submit 拿到三向回执 SubmitAck：storage（落库 + node_id）、summary（摘要 + method）、review（裁决/升级原因/是否待审），缺一即 ok=false。

## 关键论点
- 顺序保证：gate/dedup 在落库前，摘要在落库后，审核在落库 + 摘要之后。
- 完整输出先落项目库，审核只决定"是否提交精选/升级"。
- 三向同步缺一即 ok=false；SubmitAck 记五步各自状态。
- 部分失败可观测、不伪原子：不回滚已完成的有效副作用。
- REJECT 语义 = 不进精选/标 rejected，复用 _OUT_OF_SEARCH 过滤，不硬删文件。
- 句柄临时构造、try/finally 用完即弃；bridge 与 cortex 均 holds_*_handle=False。
- 纯加法：仅 TOOLS.append + dispatch 加分支，现有 4 工具 if 链不动。
## 证据 / 来源
- 出自端到端时序与调用参数；原文见 raw/总大脑与codex职责边界-输出回写契约设计.md §0. 速览（供管家节点 60 秒审阅）
- 出自三向同步与顺序保证；原文见 raw/总大脑与codex职责边界-输出回写契约设计.md §17. 输出回写契约与三向同步
- 出自原子协调与隔离；原文见 raw/总大脑与codex职责边界-输出回写契约设计.md §18.5 一次 submit 的原子协调（回答 D4-问题5）
- 出自新 MCP 工具注册；原文见 raw/总大脑与codex职责边界-输出回写契约设计.md §18.6 新 MCP 工具注册（回答 D4-问题6）
- 出自可观测计数；原文见 raw/总大脑与codex职责边界-输出回写契约设计.md §18.9 可观测（回答 D4-问题9）

## 关联
- 基础：[[responsibility-boundaries]], [[cortex-dual-loop]]
- 对比：[[neuro-get-guidance]]
- 应用：[[three-tier-adjudication]], [[project-vector-brain-integration]], [[five-environment-brains]], [[rrf-decision-support]]
- 分流对照：[[user-material-ingest]]（用户资料入库走免审直落，与本页 codex 输出回写的审核链相对）
- 运行时观测：[[internal-guardian]]（守护层统一观测两类回写工具调用，不介入审核链）
