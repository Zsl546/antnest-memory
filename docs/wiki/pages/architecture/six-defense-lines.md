---
title: 六道降噪防线
topic: architecture
entity_type: 机制
aliases: [六道防线, 六层降噪, six defense lines]
sources: [raw/ARCHITECTURE.md, raw/神经元大脑-融合统一完整文档.md]
schema_version: v2
---
# 六道降噪防线

## 摘要
六道降噪防线是中枢入口处的本地确定性算法流水线：门控 → 去重 → 路由 → 纠错（冲突消解）→ 衰减 → 融合，全部 0 token（词元）成本，已实现并验证。它保证进入 Codex 上下文的永远是一份去重、去噪、已排序的干净记忆。

## 定义
六道降噪防线（six defense lines）指治理记忆的六道串联关卡，外加第七道单向投影数据流。全部为本地确定性算法（deterministic algorithm，输入相同输出相同），不依赖 LLM（大语言模型）：① 写入门控 gate.py；② 语义去重 dedup.py；③ 分层路由 router.py；④ 冲突消解 store.py::supersede()；⑤ 陈旧衰减 fusion.py::temporal_weight()；⑥ 检索融合 fusion.py::rrf_fuse()。第七道 brain.py::snapshot_to_vault() 为单向投影，防人工编辑反向污染引擎数据。

## 关键论点
- ① 门控：短文本、裸 URL、纯符号、寒暄词、低密度、高停用词直接拒收。
- ② 去重：SHA-256 精确 + SimHash 汉明距离≤5 + Jaccard≥0.6 三层判重。
- ③ 路由：一条记忆只投 1~2 个引擎，引擎未启用时安全降级为本地。
- ④ 纠错：旧记忆标记 superseded 并记入审计链，绝不物理删除。
- ⑤ 衰减：权重随距上次访问天数指数衰减，半衰期 30 天，低于阈值归档。
- ⑥ 融合：RRF 倒数排名融合只看排名，叠加语义分与时间权重后预算裁剪。
- 全部本地运行、0 token 成本，六道闭环 2026-11-20 沙箱真跑通过。

## 证据 / 来源
- 出自 [[system-overview]] 总纲；原文见 raw/ARCHITECTURE.md §三、噪音污染治理：六道防线
- 出自逐模块原理；原文见 raw/神经元大脑-融合统一完整文档.md §3.1 原有系统：六道降噪防线
- 出自门控/去重/路由实测；原文见 raw/ARCHITECTURE.md §三、写入门控 gate.py
- 出自衰减与 RRF 融合公式；原文见 raw/神经元大脑-融合统一完整文档.md §第 5 道·陈旧衰减

## 关联
- 基础：[[system-overview]], [[five-engine-roles]]
- 对比：[[permanent-memory]]
- 应用：[[mcp-tools]]
