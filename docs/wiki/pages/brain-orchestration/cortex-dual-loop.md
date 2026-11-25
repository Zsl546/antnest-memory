---
title: 总大脑 Cortex 双循环
topic: brain-orchestration
entity_type: 机制
aliases: [Cortex双循环, 双循环, 产出循环与落库循环]
sources: [raw/架构设计文档.md, raw/神经元大脑-融合统一完整文档.md]
schema_version: v2
---
# 总大脑 Cortex 双循环

## 摘要
总大脑 Cortex（皮层）以两个确定性循环编排记忆：循环 A 广播任务、收呈递、验签核验后 RRF 融合产出；循环 B 广播产出、环境提炼暂存、回传索引、审核后提交落库。两循环由 broadcast_id 与 anchor_hash 绑定，终止由确定性断言给出。

## 定义
循环 A：BROADCAST→COLLECT_PRESENTATIONS→VERIFY→FUSE→EMIT_OUTPUT；循环 B：BROADCAST_OUTPUT→COLLECT_REPRESENTATIONS→AUDIT→COMMIT/REJECT/REDISTILL。呈递与索引均为内存态内容副本，参与核验后即弃，控制库只记 hash（哈希）、决策、锚点；总大脑无环境库句柄，靠 HMAC（基于哈希的消息认证码）签名与复算实现零信任上报。

## 关键论点
- 循环 A 五步：广播→呈递→核验→融合→产出，呈递是内容副本非库引用。
- 核验以自己广播内容为锚点：验签、复算 hash、Jaccard（杰卡德相似度）对照、gate 噪音复评。
- 循环 B 七步：广播产出→环境提炼写 pending→回传索引→审核→COMMIT/REJECT。
- 写 pending（已写库但 recall 不可见），PASS 才 COMMIT 转 active，噪音 REJECT。
- 审核三处置：PASS→COMMIT；噪音→REJECT；存错环境→REDISTILL（≤2 次）。
- anchor_hash 绑定两轮产出，broadcast_id 幂等短路防重复与错配。
- 广播 fan-out≤5，每步超时 5s，墙钟<200ms（无 LLM 大语言模型）。
- 呈递核验复用 gate/dedup，融合复用 rrf_fuse，6 模块内核零改写。

## 证据 / 来源
- 出自双循环状态机与有界执行；原文见 raw/架构设计文档.md §4.1 E 执行循环
- 出自双循环时序与隔离审核核心；原文见 raw/架构设计文档.md §14. 参考架构图（双循环时序）
- 出自 run_cycle_a/b 与核验审核接口；原文见 raw/架构设计文档.md §8.1 总大脑双循环（cortex.py）
- 出自两循环概览；原文见 raw/神经元大脑-融合统一完整文档.md §2.3 多环境隔离 + 总大脑双循环
- 出自 anchor_hash 绑定两循环；原文见 raw/架构设计文档.md §11. 层间交叉检查

## 关联
- 基础：[[five-environment-brains]], [[rrf-decision-support]]
- 对比：[[project-vector-brain-integration]]
- 应用：[[responsibility-boundaries]], [[output-writeback-contract]], [[three-tier-adjudication]], [[neuro-get-guidance]]
- 观测与分流：[[internal-guardian]], [[user-material-ingest]]
