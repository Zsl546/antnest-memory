---
title: 五引擎职责分工
topic: architecture
entity_type: 架构
aliases: [五个专业分馆, 五工具分工, 五层分工]
sources: [raw/ARCHITECTURE.md, raw/神经元大脑-融合统一完整文档.md]
schema_version: v2
---
# 五引擎职责分工

## 摘要
五个记忆工具各守一层、职责不重叠：Hindsight（巩固）、lore（图谱）、MemOS（调度）、lore-kb（外化）、Obsidian（表现），由中枢层统一编排。职责互斥是消除重叠噪音的关键。

## 定义
"五引擎职责分工"指五个点状工具在流水线中被赋予唯一职责，彼此不做对方的事。巩固层 Hindsight（hindsight）负责事实/经历→观察→心智模型的巩固反思；图谱层 lore（lore-sdk）负责实体关系与双时态（bitemporal）事实；调度层 MemOS（MemoryOS）负责多类型记忆统一管理与技能结晶；外化层 lore-kb 负责离线编译 Markdown 摘要；表现层 Obsidian 负责人工浏览、校对与可视化。中枢层 Orchestrator 只做治理，不替代任何引擎能力。

## 关键论点
- 巩固层 Hindsight：只做事实巩固反思，不做可视化与会话编译。
- 图谱层 lore：只做实体关系与双时态事实，不做记忆调度。
- 调度层 MemOS：只做记忆管理与技能结晶，不做前端展示。
- 外化层 lore-kb：只做离线 Markdown 编译，不做实时检索。
- 表现层 Obsidian：只读人工校对，不参与记忆产生与检索。
- lore 与 lore-kb 包名/命令名相同，须 Docker 容器物理隔离。
- 记忆按类型只投 1~2 个引擎，路由表见 config.py::route_map。

## 证据 / 来源
- 出自 [[system-overview]] 总览；原文见 raw/ARCHITECTURE.md §二、各工具的唯一职责
- 出自 [[six-defense-lines]] 分层路由；原文见 raw/神经元大脑-融合统一完整文档.md §2.2 五个专业分馆的唯一职责
- 出自硬冲突隔离方案；原文见 raw/ARCHITECTURE.md §六、硬冲突的物理隔离方案

## 关联
- 基础：[[system-overview]]
- 对比：[[permanent-memory]]
- 应用：[[six-defense-lines]], [[mcp-tools]]
