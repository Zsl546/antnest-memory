<!-- 本文件由 build_index.py 自动生成，请勿手动编辑 -->
# 架构总览

共 5 页。

## 组件
- [[mcp-tools]] MCP 四工具入口 — Codex（AI 编程助手）只挂载一个 MCP（模型上下文协议，Model Context Protocol）服务，看见的只有 NeuroBrain 门面包装出的四个 neuro_* 工具：写入、读取、纠错、状态。背后五个引擎对其不可见，所有治理收口在唯一入口。

## 架构
- [[five-engine-roles]] 五引擎职责分工 — 五个记忆工具各守一层、职责不重叠：Hindsight（巩固）、lore（图谱）、MemOS（调度）、lore-kb（外化）、Obsidian（表现），由中枢层统一编排。职责互斥是消除重叠噪音的关键。
- [[system-overview]] 年轮总览 — 年轮（TreeRing Memory，工程标识 `neuro-brain`）用一个中枢（Neuro-Orchestrator 编排器）把五个记忆工具串成带治理的流水线，让 Codex（AI 编程助手）只和中枢打交道。其目标是解决功能重叠、噪音污染、硬冲突三大问题，做到越用越准、越用越省 token（词元）。

## 机制
- [[six-defense-lines]] 六道降噪防线 — 六道降噪防线是中枢入口处的本地确定性算法流水线：门控 → 去重 → 路由 → 纠错（冲突消解）→ 衰减 → 融合，全部 0 token（词元）成本，已实现并验证。它保证进入 Codex 上下文的永远是一份去重、去噪、已排序的干净记忆。
- [[permanent-memory]] 永久记忆实现 — 永久记忆以 SQLite（结构化查询语言数据库）+ WAL（预写日志）模式落盘持久化到 ~/.neuro-brain/memory.db，并保留审计链、访问日志与 Obsidian 快照双副本。无 Key（密钥）也能完整运行，核心门控、去重、衰减、融合、投影全部不依赖 LLM（大语言模型）。
