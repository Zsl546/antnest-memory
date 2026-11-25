---
title: 项目向量库大脑接入总脑
topic: brain-orchestration
entity_type: 架构
aliases: [项目向量库大脑, 项目大脑接入, ProjectAwareCortex, 第六类大脑]
sources: [raw/项目向量库大脑接入总脑-架构设计.md, raw/架构设计文档.md]
schema_version: v2
---
# 项目向量库大脑接入总脑

## 摘要
项目向量库升格为与五环境大脑并列的第六类大脑，用 env="kb:{slug}" 前缀编码身份，复用现有签名/验签/RRF 原语零改动接入双循环，作为 Codex 决策的项目专业支撑。

## 定义
ProjectAwareCortex（Cortex 子类）以 present_project/submit_project/commit_project 把项目知识"认领→呈递核验→融合为决策支撑"（循环 A）和"提交→审核→落全局精选层"（循环 B）。注册表只存 spec 不持句柄，brain 按需临时构造、用完即弃。

## 关键论点
- 身份用 env='kb:slug'、mem_type=project_knowledge，签名公式不动。
- 角色区分：五环境大脑 = 通用决策支撑；项目大脑 = 项目专业支撑。
- 认领两层：TaskSpec.project 显式绑定优先 + 向量召回命中即认领；judge 复核默认关。
- 提交落点白名单 {self, global_curated}，默认落全局精选层 _全局精选。
- 最大风险：误用 commit() 会生成 envs/kb:*.db 孤儿库；commit_project 独立实现 + 白名单。
- 跨项目隔离：recall 硬编码 targets=[folder_node_id]，不暴露 targets 入参。
- 幂等：clip 用稳定 source_url=project-kb://{slug}/{sha[:16]}，node_id 确定。
- 隔离命门：holds_env_db_handle=False 且 holds_project_kb_handle=False。

## 证据 / 来源
- 出自一句话结论与角色区分；原文见 raw/项目向量库大脑接入总脑-架构设计.md §一句话结论 + 关键决策速览
- 出自身份编解码常量；原文见 raw/项目向量库大脑接入总脑-架构设计.md §8.1 身份编解码（数据源接口）
- 出自认领与提交编排接口；原文见 raw/项目向量库大脑接入总脑-架构设计.md §8.3 钩子/编排接口（新 Cortex 子类）
- 出自隔离命门与 clip 幂等键；原文见 raw/项目向量库大脑接入总脑-架构设计.md §4.4 S 状态存储
- 出自污染反例 R2/E3 验收；原文见 raw/项目向量库大脑接入总脑-架构设计.md §15. 遗留问题与未知区（诚实标注 + 魔鬼代言人反例）

## 关联
- 基础：[[five-environment-brains]]
- 对比：[[cortex-dual-loop]]
- 应用：[[responsibility-boundaries]], [[output-writeback-contract]], [[three-tier-adjudication]], [[neuro-get-guidance]], [[rrf-decision-support]]
- 观测与分流：[[internal-guardian]], [[user-material-ingest]]
