---
title: 五环境大脑与环境隔离
topic: brain-orchestration
entity_type: 架构
aliases: [5环境大脑, 环境大脑, 多环境隔离]
sources: [raw/架构设计文档.md, raw/神经元大脑-融合统一完整文档.md, raw/项目向量库大脑接入总脑-架构设计.md]
schema_version: v2
---
# 五环境大脑与环境隔离

## 摘要
五个环境大脑（chat 聊天 / decision 决策 / exec 执行 / collect 信息收集 / global 全局）各自持有独立 SQLite（结构化查询语言）记忆库与进程。总大脑 Cortex（皮层）作为第六控制实体做中心审核，但不持有任何环境库句柄。

## 定义
环境大脑是完整的六层体系（门控、去重、路由、冲突消解、衰减、RRF 融合）加独立数据库与进程，由画像 YAML（Yet Another Markup Language，声明式配置）声明接受/拒绝类型与阈值。物理、进程、数据库三重隔离是硬约束；隔离命门为 `status().holds_env_db_handle == False`。总大脑只收内容副本做比对，从无数据库访问权。

## 关键论点
- 五环境：chat 聊天、decision 决策、exec 执行、collect 信息收集、global 全局共享。
- 每环境是完整六层体系 + 独立 DB/进程，画像声明 accept/reject 类型与阈值。
- 总大脑是第 6 控制实体，非环境之一，掌握审核权与融合权。
- 三重隔离：物理（独立库）+ 进程 + 数据库；UDS（Unix 域套接字）通信无网络端口。
- 隔离命门：holds_env_db_handle == False，总大脑从不读环境库。
- 审核证据仅三类：广播锚点、呈递内容副本、回传索引，全部内容比对。
- 新增环境 = 加画像 YAML + 起完整大脑进程 + 广播列表加一项。

## 证据 / 来源
- 出自 [[cortex-dual-loop]] 双循环总览；原文见 raw/架构设计文档.md §结论摘要（架构师判断）
- 出自隔离命门与第六实体；原文见 raw/神经元大脑-融合统一完整文档.md §2.3 多环境隔离 + 总大脑双循环
- 出自通用决策 vs 专业支撑角色区分；原文见 raw/项目向量库大脑接入总脑-架构设计.md §一句话结论 + 关键决策速览
- 出自三重隔离与 UDS 拓扑；原文见 raw/架构设计文档.md §2. 架构范式 P
- 出自环境画像字段；原文见 raw/架构设计文档.md §10.2 环境画像（沿用 v2 config/profiles/*.yaml，示例 decision）

## 关联
- 基础：[[cortex-dual-loop]], [[neuro-get-guidance]]
- 对比：[[project-vector-brain-integration]]
- 应用：[[responsibility-boundaries]], [[output-writeback-contract]], [[three-tier-adjudication]], [[rrf-decision-support]]
- 观测与分流：[[internal-guardian]], [[user-material-ingest]]
