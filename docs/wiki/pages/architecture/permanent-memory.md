---
title: 永久记忆实现
topic: architecture
entity_type: 机制
aliases: [永久存储, 本地降级模式, 全能力模式]
sources: [raw/ARCHITECTURE.md]
schema_version: v2
---
# 永久记忆实现

## 摘要
永久记忆以 SQLite（结构化查询语言数据库）+ WAL（预写日志）模式落盘持久化到 ~/.neuro-brain/memory.db，并保留审计链、访问日志与 Obsidian 快照双副本。无 Key（密钥）也能完整运行，核心门控、去重、衰减、融合、投影全部不依赖 LLM（大语言模型）。

## 定义
永久记忆实现指系统把记忆可靠落盘且可追溯的底层机制：SQLite + WAL 落盘即持久化；supersede_log（废弃日志）审计链与 access_log（访问日志）全留存；Obsidian 快照作为人类可读的第二份持久化副本。运行分两档：本地降级模式（默认，五层架构与六道防线全部生效、永久存储、MCP 入口、Obsidian 投影）与全能力模式（填 Key 或起引擎，额外解锁 Hindsight 事实抽取/反思、lore 实体图谱、MemOS 技能结晶）。

## 关键论点
- SQLite + WAL 落盘持久化到 ~/.neuro-brain/memory.db。
- 审计链 supersede_log 与访问日志 access_log 全留存、可追溯。
- Obsidian 快照为人类可读的第二份持久化副本。
- 无 Key 也能完整运行，核心治理不依赖 LLM（大语言模型）。
- 本地降级模式（当前）：五层完整、六道防线、存储、MCP、投影全生效。
- 全能力模式：填 Key 后增量解锁三引擎高级语义能力，无需重构。

## 证据 / 来源
- 出自 [[six-defense-lines]] 落盘；原文见 raw/ARCHITECTURE.md §四、永久记忆的实现
- 出自本地降级与全能力两档；原文见 raw/ARCHITECTURE.md §五、无 Key 降级 vs 全能力启用
- 出自 [[mcp-tools]] 与 Obsidian 投影；原文见 raw/ARCHITECTURE.md §四、永久记忆的实现

## 关联
- 基础：[[system-overview]], [[five-engine-roles]]
- 对比：[[six-defense-lines]]
- 应用：[[mcp-tools]]
