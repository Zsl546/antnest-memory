---
title: 溯源与墓碑
topic: knowledge-lifecycle
entity_type: 机制
aliases: [溯源与墓碑, kb_provenance, tombstone, 墓碑, 溯源, provenance]
sources: [raw/项目级向量知识库与记忆生命周期设计.md, raw/新增功能工作原理说明.md, raw/落地清单-纯增量.md]
schema_version: v2
---
# 溯源与墓碑

## 摘要
溯源（kb_provenance）记录每条入库内容的来源，无来源不入库；墓碑（tombstone）记录删除/压缩处置，正文可抹但审计不丢。两者共同支撑可审计与可回滚。

## 定义
溯源由 `kb_provenance` 表实现，关键字段含 `entry_id`（条目编号）、`project`（项目）、`source_url`（来源网址）、`source_kind`（web/doc）、`space_id`（空间编号）、`node_id`（节点编号）、`content_sha256`（内容指纹）、`judge_verdict`（判定结论）、`reviewer`（终审人）、`node_state`（active/stale）；原则是"无来源不入库"。墓碑由 `tombstone` 表实现，字段含 `mem_id`、`reason`、`action`（compress/delete）、`project_node_id`、`deleted_at`、`reviewer`，是删除/压缩的审计链。库侧资料库（Library）无删除 API（Application Programming Interface，应用程序编程接口），淘汰只能标 `stale` 并移入 `_归档/`，非物理删除。

## 关键论点
- 无 `kb_provenance` 的条目不得入库，闸门结构强制。
- 溯源字段按固定 key 排序序列化，防伪造。
- 内容指纹变更则旧判定失效，需重新判定（版本绑定）。
- 库侧淘汰=归档标 `stale`，非物理删除。
- 墓碑记处置与终审人，审计链不丢，可追溯。
- 本地记忆可真删但默认只标记，可恢复。

## 证据 / 来源
- 出自两表字段定义与"无来源不入库"；原文见 raw/项目级向量知识库与记忆生命周期设计.md §4.4 S 状态存储
- 出自溯源数据结构与版本绑定；原文见 raw/项目级向量知识库与记忆生命周期设计.md §9.2 采集 / 溯源状态结构、§13 第 6 项
- 出自库侧无删除 API 的诚实边界；原文见 raw/项目级向量知识库与记忆生命周期设计.md §15 未知区 #1
- 出自四表的一句话工作原理；原文见 raw/新增功能工作原理说明.md §四 4 张新表
- 出自新表字段与用途；原文见 raw/落地清单-纯增量.md §3.1 四张新表

## 关联
- 基础：[[project-vector-knowledge-base]], [[ttl-lifecycle-state-machine]]
- 对比：[[contamination-defense]]（事后审计 vs 事前拦截）
- 应用：[[ninety-day-archive-review]], [[hundred-twenty-day-delete-candidate]], [[global-curated-layer]]
