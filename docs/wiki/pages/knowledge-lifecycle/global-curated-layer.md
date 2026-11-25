---
title: 全局精选层单向晋升
topic: knowledge-lifecycle
entity_type: 架构
aliases: [全局精选层, 单向晋升, _全局精选, 精选流, Global-Curated-Layer]
sources: [raw/项目级向量知识库与记忆生命周期设计.md, raw/新增功能工作原理说明.md, raw/落地清单-纯增量.md]
schema_version: v2
---
# 全局精选层单向晋升

## 摘要
全局精选层是独立建库的共享节点，由精选流水线经判定器与人终审单向写入，只服务检索时只读回灌。它对项目库没有写权。

## 定义
全局精选层（Global Curated Layer）落在 `_全局精选` folder，由 `curation.py::promote_once()` 实现：汇总各项目库 `approved`（已通过）条目 → judge（判定器）→ 人终审 → 单向写入精选层。它是只读回灌源，检索时通过 `library_bridge.search(targets=[当前项目 folder, _全局精选])` 参与融合。晋升（promotion）指内容从项目库向精选层的单向流动；禁止反向或横向自动写入，以防跨项目污染。精选层独立建库已确认，并保留日后与 global（全局环境）角色合并的通道（需重新走变更审核）。

## 关键论点
- 晋升通道单向：网络→项目库→精选层，禁止反向/横向写入。
- 精选层只读回灌，对项目库无写权，污染路径被切断。
- 跨库精选属高危动作，必须 judge 加人终审双确认。
- 独立建库已确认，保留与 global 合并的晋升通道。
- 回灌在检索出口追加，现有 `brain.recall` 一行不改。
- 项目库永远不因精选层被改写。

## 证据 / 来源
- 出自混合共享与精选层单向写入决策；原文见 raw/项目级向量知识库与记忆生命周期设计.md §决策1：库要不要共享
- 出自精选流水线与回灌出口；原文见 raw/项目级向量知识库与记忆生命周期设计.md §4.1 E 执行循环、§14 参考架构图
- 出自精选层工作原理；原文见 raw/新增功能工作原理说明.md §二 模块 7：curation.py
- 出自独立建库与晋升通道确认；原文见 raw/落地清单-纯增量.md §6.2 projects.yaml
- 出自精选接口签名；原文见 raw/项目级向量知识库与记忆生命周期设计.md §8.3 钩子 / 流水线接口

## 关联
- 基础：[[project-vector-knowledge-base]], [[contamination-defense]]
- 对比：[[project-vector-knowledge-base]]（联邦自治 vs 弱中心精选）
- 应用：[[distill]], [[provenance-and-tombstone]], [[ttl-lifecycle-state-machine]], [[ninety-day-archive-review]], [[hundred-twenty-day-delete-candidate]]
