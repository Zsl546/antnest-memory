<!-- 本文件由 build_index.py 自动生成，请勿手动编辑 -->
# 多环境与总大脑

共 10 页。

## 概念
- [[responsibility-boundaries]] 四方职责边界 — 体系划分四方角色：总大脑 Cortex（皮层）是默认第一道裁决者，Codex（AI 编程助手）是体系外单一窗口执行者，用户（人）仅在升级时终审，项目本地库只做存储。

## 方法
- [[rrf-decision-support]] RRF 融合决策支撑 — RRF（Reciprocal Rank Fusion，倒数排名融合）在总大脑循环 A 把多路呈递按排名而非绝对分数合并，生成融合产出；该产出既是正向/回写流的决策支撑，也是循环 B 的广播锚点。
- [[neuro-get-guidance]] neuro_get_guidance 正向决策支撑流 — neuro_get_guidance(task) 让 Codex 在执行中按需拉取总大脑的决策支撑。因 MCP（模型上下文协议）是被动 call_tool 模型、总大脑无 push（推送）能力，正向流只能是"拉"不是"推"。
- [[output-writeback-contract]] 输出回写契约 neuro_submit_output — neuro_submit_output 是 Codex 把完整输出回写体系的 MCP（模型上下文协议）工具，一次提交串起格式门、落库、摘要、总大脑审核与三向回执，让输出经审核后才可能进精选层。

## 机制
- [[three-tier-adjudication]] 三级分级裁决链 — 三级分级裁决链把 Codex 回流输出按风险分级：第一道总大脑无条件审核，第二道人工终审处理"处理不了/高危"，旁路确定性短路直接拒绝或判重。
- [[internal-guardian]] 内部守护系统 Guardian — Guardian（守护系统）是挂载在记忆系统内部的运行时监护层，统一观测 MCP（Model Context Protocol，模型上下文协议）分发层的全部工具调用，提供监听、报错聚合、阻塞检测、循环检测四类能力，并通过 4 个 `neuro_guard_*` 工具让 Codex 及用户完成「查看→诊断→处置→回报」闭环。它与记忆写入是两条路：守护工具只读观测或调整守护自身配置，**绝不写记忆、改门控、绕去重**。用户拍板三项：双保险挂载、激进全开检测、仅正向拉取（无主动推送）。
- [[cortex-dual-loop]] 总大脑 Cortex 双循环 — 总大脑 Cortex（皮层）以两个确定性循环编排记忆：循环 A 广播任务、收呈递、验签核验后 RRF 融合产出；循环 B 广播产出、环境提炼暂存、回传索引、审核后提交落库。两循环由 broadcast_id 与 anchor_hash 绑定，终止由确定性断言给出。
- [[user-material-ingest]] 用户资料入库 neuro_ingest — 用户主动向 Codex 提供资料并说"帮我把这些存入库中"时，经确定性工具 `neuro_ingest` 按既有写入链入库。它与"codex 自产输出回写"是两条不同来源的路径：用户资料是可信权威源，只走写入门控并直接落通用库与项目库，不经 judge（模型裁决器）语义审核、不入待审队列。

## 架构
- [[five-environment-brains]] 五环境大脑与环境隔离 — 五个环境大脑（chat 聊天 / decision 决策 / exec 执行 / collect 信息收集 / global 全局）各自持有独立 SQLite（结构化查询语言）记忆库与进程。总大脑 Cortex（皮层）作为第六控制实体做中心审核，但不持有任何环境库句柄。
- [[project-vector-brain-integration]] 项目向量库大脑接入总脑 — 项目向量库升格为与五环境大脑并列的第六类大脑，用 env="kb:{slug}" 前缀编码身份，复用现有签名/验签/RRF 原语零改动接入双循环，作为 Codex 决策的项目专业支撑。
