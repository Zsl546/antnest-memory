<!-- 本文件由 build_index.py 自动生成，请勿手动编辑 -->
# 记忆机制

共 8 页。

## 方法
- [[rrf-fusion]] RRF 检索融合 — RRF（Reciprocal Rank Fusion，倒数排名融合）把多路召回按排名而非分数合并，消除跨引擎打分尺度不可比的冲突。本地实现再叠加 SimHash 语义分、低分过滤与 token 预算裁剪。

## 配置项
- [[token-budget-gate]] token 预算闸门 cap_results — token 预算闸门在 MCP 出口按 token_budget=1800 裁剪注入内容，最多返回 12 条，确保送给 Codex 的上下文可控。它把融合后的候选压到预算内，是降噪链路的最后一道闸。

## 机制
- [[quality-gate]] 写入门控 QualityGate — 写入门控是记忆进入系统的第一道关，用四道串联检查拦截闲聊、裸链接与乱码。过关后计算 0~1 质量分，供后续重要性排序使用。
- [[supersede]] 冲突消解 supersede — 冲突消解用"标记废弃 + 审计链"代替物理删除：新事实另写一条，旧事实改为已废弃。检索只看活跃记忆，新旧版本不会互相打架，历史仍可追溯。
- [[engine-router]] 分层路由 EngineRouter — 分层路由在去重后按记忆类型把每条记忆只投递到 1~2 个引擎，从源头消除"同一内容写满五处"的重叠噪音。引擎未启用时自动降级，只保留本地存储。
- [[snapshot-to-vault]] 单向投影 snapshot_to_vault — 单向投影把记忆从 SQLite 单向生成为 Markdown 供 Obsidian 只读浏览，禁止从展示端回写引擎。它防止人工随意编辑污染经过治理的权威数据。
- [[semantic-dedup]] 语义去重 Deduper — 语义去重在门控后判断候选记忆是否已存在，用 SHA-256、SimHash 汉明距离与 Jaccard 三级递进判据拦住重复内容。命中后不新增记录，只给旧记忆的访问次数加一。
- [[temporal-decay]] 陈旧衰减 temporal_weight — 陈旧衰减用指数忘却曲线与访问加成为记忆定权，让久未使用的旧记忆自动退居二线。权重过低者被归档，不再参与检索。
