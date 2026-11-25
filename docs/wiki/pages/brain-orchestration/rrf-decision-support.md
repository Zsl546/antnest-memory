---
title: RRF 融合决策支撑
topic: brain-orchestration
entity_type: 方法
aliases: [RRF融合决策支撑, RRF, 倒数排名融合, 融合产出]
sources: [raw/架构设计文档.md, raw/项目向量库大脑接入总脑-架构设计.md]
schema_version: v2
---
# RRF 融合决策支撑

## 摘要
RRF（Reciprocal Rank Fusion，倒数排名融合）在总大脑循环 A 把多路呈递按排名而非绝对分数合并，生成融合产出；该产出既是正向/回写流的决策支撑，也是循环 B 的广播锚点。

## 定义
融合复用 `fusion.py::rrf_fuse()`，融合分(m)=Σ 1/(k+rank_源(m))，k=rrf_k=60，消除跨引擎打分尺度不可比。产出按 (score,env,mem_id) 确定性排序、json.dumps(sort_keys=True,separators=(",",":")) 固定序列化；config/cortex.yaml 的 fusion.env_authority 给出冲突裁决权威分（decision 1.0 > global 0.9 > exec 0.8 > collect 0.5 > chat 0.3）。

## 关键论点
- 融合分按名次倒数累加，消除跨引擎绝对分数不可比。
- 融合 = rrf_fuse + 去重 + 冲突消解，产出 output。
- 产出为内存态，控制库只记锚点/审计，不留环境正文。
- 冲突裁决按 env_authority 权威分：decision 最高、chat 最低。
- 前缀字节稳定：确定性排序 + 固定序列化，来源/flags 置尾部。
- token_budget=1800、max_results=12 约束产出规模。
- 项目大脑产出带 source_kind∈{environment,project_kb}，rankings 按 env 排序确定。
- 融合产出即 neuro_get_guidance 拉取的支撑与循环 B 锚点。

## 证据 / 来源
- 出自 fuse() 复用 rrf_fuse；原文见 raw/架构设计文档.md §8.1 总大脑双循环（cortex.py）
- 出自融合在循环 A 的位置与隔离；原文见 raw/架构设计文档.md §14. 参考架构图（双循环时序）
- 出自权威分与融合权重配置；原文见 raw/架构设计文档.md §10.1 config/cortex.yaml（总大脑控制面）
- 出自前缀稳定与确定性排序；原文见 raw/架构设计文档.md §4.3 C 上下文管理
- 出自项目大脑 rankings 按 env 排序；原文见 raw/项目向量库大脑接入总脑-架构设计.md §4.3 C 上下文管理

## 关联
- 基础：[[cortex-dual-loop]]
- 对比：[[project-vector-brain-integration]], [[three-tier-adjudication]]
- 应用：[[five-environment-brains]], [[responsibility-boundaries]], [[output-writeback-contract]], [[neuro-get-guidance]]
- 观测与分流：[[internal-guardian]], [[user-material-ingest]]
