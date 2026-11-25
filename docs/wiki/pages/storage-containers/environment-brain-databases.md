---
title: 环境大脑独立库
topic: storage-containers
entity_type: 组件
aliases: [多环境库, envs/*.db, 环境隔离库, 五环境数据库]
sources: [raw/存储容器分类与内容详解.md, raw/神经元大脑B版-现有功能完整讲解.md]
schema_version: v2
---
# 环境大脑独立库

## 摘要
第 ② 类是五个环境大脑各自的 SQLite（结构化查询语言数据库）独立库，落在 ~/.neuro-brain/envs/<env>.db。总大脑 Cortex（皮层）只审核、不持有环境库句柄，隔离命门可观测。

## 定义
五个环境为 chat（聊天）、decision（决策）、exec（执行）、collect（信息收集）、global（共享）。hub_config.py 中 HubConfig.db_root 默认 ~/.neuro-brain/envs（可用 NEURO_HUB_DB_ROOT 覆盖），db_path_for(env) 返回 <root>/<env>.db。临时切换 NEURO_DB_PATH 实例化独立 NeuroBrain，结构与主库相同。

## 关键论点
- 五个库物理隔离，各环境按画像只认领自己关心的类型，不认领则不呈递、不落库。
- chat 认领 fact/preference/feedback/temporal/summary。
- global 认领全部类型；总大脑不读环境数据库，只验签与对照锚点。
- 隔离的可观测断言：status().holds_env_db_handle == False。
- envs/ 当前未初始化，首次向某环境写记忆时才生成 .db，属设计行为。
- 环境库与主库同构但职责不同：前者承载环境记忆，后者是全局权威源。

## 证据 / 来源
- 出自 [[storage-containers-overview]]；原文见 raw/存储容器分类与内容详解.md §② 多环境库·装什么
- 出自 [[five-environment-brains]]；原文见 raw/神经元大脑B版-现有功能完整讲解.md §5.1 总大脑与五环境
- 出自 [[cortex-dual-loop]]；原文见 raw/存储容器分类与内容详解.md §② 多环境库·怎么实现
- 出自 [[sqlite-main-database]]；原文见 raw/存储容器分类与内容详解.md §② 多环境库·怎么实现
- 出自 [[project-folder-isolation]]；原文见 raw/存储容器分类与内容详解.md §数据如何流动

## 关联
- 基础：[[storage-containers-overview]], [[sqlite-main-database]]
- 对比：[[project-folder-isolation]], [[knowledge-base-resident-container]], [[global-curated-physical-layout]]
- 应用：[[five-environment-brains]], [[cortex-dual-loop]]
