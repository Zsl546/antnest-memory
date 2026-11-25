---
title: neuro_get_guidance 正向决策支撑流
topic: brain-orchestration
entity_type: 方法
aliases: [neuro_get_guidance, 正向数据流, 正向决策支撑流]
sources: [raw/总大脑与codex职责边界-输出回写契约设计.md, raw/架构设计文档.md]
schema_version: v2
---
# neuro_get_guidance 正向决策支撑流

## 摘要
neuro_get_guidance(task) 让 Codex 在执行中按需拉取总大脑的决策支撑。因 MCP（模型上下文协议）是被动 call_tool 模型、总大脑无 push（推送）能力，正向流只能是"拉"不是"推"。

## 定义
管家节点 2026-11-22 确认 A、B 两条正向流都实现：方案 A 宿主在任务前主动调 `cycle_a_with_projects(task)` 并注入 output 为上下文（总大脑无新增代码）；方案 B 新增 neuro_get_guidance(task) 工具，内部调 cycle_a_with_projects，供 Codex 执行中随时拉取。两者都基于现有方法，纯加法、无协议冲突。

## 关键论点
- MCP server 被动；总大脑无事件通道、无 push 能力，"主动下发"不成立。
- 方案 A：宿主任务前调 cycle_a_with_projects，注入 output 为上下文。
- 方案 B：neuro_get_guidance(task) 内部调 cycle_a_with_projects，Codex 主动拉取。
- 两方案都实现（管家已确认），文档显式写"无推送"防误解。
- 产出即循环 A 的 RRF 融合结果，按 (score,env,mem_id) 确定性排序、前缀稳定。
- 与回写流方向相反：正向是拉取决策支撑，回写是提交输出。
- 呈递内容标 source_env 视为待分析数据，防提示注入。

## 证据 / 来源
- 出自正向数据流时序；原文见 raw/总大脑与codex职责边界-输出回写契约设计.md §0. 速览（供管家节点 60 秒审阅）
- 出自 MCP 被动性与 A/B 方案结论；原文见 raw/总大脑与codex职责边界-输出回写契约设计.md §19. 正向数据流与 MCP 被动性约束（展开）
- 出自 +2 工具与拉取定位；原文见 raw/总大脑与codex职责边界-输出回写契约设计.md §16.2 Codex —— 体系外执行者，单一窗口
- 出自确定性排序与内容消毒；原文见 raw/架构设计文档.md §4.3 C 上下文管理

## 关联
- 基础：[[cortex-dual-loop]], [[rrf-decision-support]]
- 对比：[[output-writeback-contract]]
- 应用：[[responsibility-boundaries]], [[five-environment-brains]], [[three-tier-adjudication]], [[project-vector-brain-integration]]
- 观测与分流：[[internal-guardian]], [[user-material-ingest]]
