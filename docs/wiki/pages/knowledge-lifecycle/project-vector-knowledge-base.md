---
title: 项目级向量知识库与独立管理者
topic: knowledge-lifecycle
entity_type: 架构
aliases: [项目级向量知识库, 项目库, KnowledgeBaseManager, 知识库独立管理者, 资料库桥接]
sources: [raw/项目级向量知识库与记忆生命周期设计.md, raw/新增功能工作原理说明.md, raw/落地清单-纯增量.md]
schema_version: v2
---
# 项目级向量知识库与独立管理者

## 摘要
项目级向量知识库按项目隔离组织，项目与库一一对应；由独立管理者统一负责存取与检索隔离。全局精选层是其中只读回灌的共享节点。

## 定义
项目库落在资料库（Library）节点树：根 folder（文件夹）「NeuroBrain项目库」下每个项目一个独立 folder，各含 `raw/`（原始剪藏）、`distilled/`（提炼摘要）、`meta/`（溯源清单）子目录。`projects.yaml` 的 `folder_node_id`（文件夹节点编号）是隔离键，检索以 `targets` 限定范围，查 A 项目命中、查 B 项目不命中。独立管理者 KnowledgeBaseManager 由 `library_bridge.py` 实现，提供 `search`（语义检索）/ `clip`（剪藏）/ `upload`（导入）三个操作，是知识库的独立管理组件。

## 关键论点
- 项目↔库一一对应：每项目独立 folder，不跨项目自动写入。
- 隔离靠 `targets` 限定节点范围实现，而非提示词约定。
- 管理者写半径限于白名单 folder，越界 `targets` 请求被拒。
- 凭证由宿主 MCP（Model Context Protocol，模型上下文协议）注入，不进执行环境。
- 全局精选层只读回灌，对项目库无写权（见 [[global-curated-layer]]）。
- 库侧淘汰只能归档标 `stale`，非物理删除（见 [[provenance-and-tombstone]]）。

## 证据 / 来源
- 出自每项目独立建库决策；原文见 raw/项目级向量知识库与记忆生命周期设计.md §决策1：库要不要共享
- 出自项目库节点树与隔离验证；原文见 raw/项目级向量知识库与记忆生命周期设计.md §14 参考架构图
- 出自桥接模块的读写与写半径；原文见 raw/项目级向量知识库与记忆生命周期设计.md §4.2 T 工具注册、§8.2 工具 / 判定接口
- 出自管理者工作原理与凭证隔离；原文见 raw/新增功能工作原理说明.md §二 模块 5：library_bridge.py
- 出自项目隔离键与精选层节点声明；原文见 raw/落地清单-纯增量.md §6.2 projects.yaml

## 关联
- 基础：[[contamination-defense]], [[provenance-and-tombstone]]
- 对比：[[global-curated-layer]]（项目自治 vs 弱中心精选）
- 应用：[[distill]], [[ttl-lifecycle-state-machine]], [[ninety-day-archive-review]], [[hundred-twenty-day-delete-candidate]]
