---
title: MCP 四工具入口
topic: architecture
entity_type: 组件
aliases: [neuro 四工具, 统一工具入口, neuro_remember]
sources: [raw/神经元大脑-融合统一完整文档.md, raw/神经元大脑B版-现有功能完整讲解.md, raw/PRINCIPLES.md, raw/ARCHITECTURE.md]
schema_version: v2
---
# MCP 四工具入口

## 摘要
Codex（AI 编程助手）只挂载一个 MCP（模型上下文协议，Model Context Protocol）服务，看见的只有 NeuroBrain 门面包装出的四个 neuro_* 工具：写入、读取、纠错、状态。背后五个引擎对其不可见，所有治理收口在唯一入口。

## 定义
MCP 四工具入口指 mcp_server.py 暴露给 Codex 的唯一挂载点，把 NeuroBrain（神经大脑门面，Facade 外观模式）的四个方法包装为 neuro_remember、neuro_recall、neuro_correct、neuro_status。四工具分别对应写入、检索、纠错、状态查询；调用链为 Codex → neuro_remember → NeuroBrain.remember() → 内部治理 → 落库/分发。四工具名与 schema（接口结构）在纯加法扩展中保持不变。

## 关键论点
- 四工具：写入、读取、纠错、状态，对应 remember/recall/correct/status。
- 门面 Facade（外观模式）：对外只给 4 方法，治理收口在入口。
- Codex 只挂一个 MCP，看不见也管不着背后五个引擎。
- 直连五引擎会因治理无处安放、口径不一而失败，入口统一解决。
- 工具名与 schema（接口结构）在纯加法扩展中保持不变。
- 2026-11-20 实跑：MCP 工具分发（remember/recall/status）通过。

## 证据 / 来源
- 出自 [[system-overview]] 唯一入口；原文见 raw/神经元大脑-融合统一完整文档.md §2.1 总体结构图
- 出自门面模式；原文见 raw/神经元大脑B版-现有功能完整讲解.md §最关键的一句话
- 出自四方法定义；原文见 raw/PRINCIPLES.md §实现方式
- 出自 [[six-defense-lines]] 分发验证；原文见 raw/ARCHITECTURE.md §八、验证结果

## 关联
- 基础：[[system-overview]], [[five-engine-roles]]
- 对比：[[permanent-memory]]
- 应用：[[six-defense-lines]]
