---
title: 防污染五层闸门
topic: knowledge-lifecycle
entity_type: 机制
aliases: [防污染, 五层闸门, 待分析数据消毒, 提示注入防护, untrusted-data]
sources: [raw/项目级向量知识库与记忆生命周期设计.md, raw/新增功能工作原理说明.md, raw/落地清单-纯增量.md]
schema_version: v2
---
# 防污染五层闸门

## 摘要
防污染用五层可量化闸门逐级拦截网页噪音与恶意内容，从网络层白名单到终审与溯源。不承诺零污染，靠人终审与审计链兜底。

## 定义
防污染是按"纵深防御"组织的五层闸门：①网络层——URL 白名单（allowlist）+ robots.txt + 限速，非授权站点直接拒；②消毒层——正文清洗后一律包裹为"待分析数据（untrusted data，不可信数据）"标记，与系统指令分区，防提示注入（prompt injection）；③确定性层——复用现有门控（gate）与去重（dedup）；④语义层——judge（判定器）做相关性/事实性判定，低置信升级人终审；⑤终审+溯源层——人终审加 `kb_provenance`（溯源）加 `targets` 隔离兜底。

## 关键论点
- 白名单是"允许列表"，未列出的代码层直接拒绝。
- "待分析数据"标记使网页中的指令只当材料，不当中枢命令。
- judge 提示词前缀稳定、正文下沉尾部，注入改不了判定标准。
- 长文先门控去噪再切片，只送候选片段并设日词元上限。
- 闸门是状态机必经节点，跳过无法到达完成态（结构强制）。
- 不承诺完美去噪，残留攻击面如实标注（见 [[provenance-and-tombstone]]）。

## 证据 / 来源
- 出自五层闸门架构图；原文见 raw/项目级向量知识库与记忆生命周期设计.md §14 参考架构图
- 出自"待分析数据"消毒与 judge 前缀布局；原文见 raw/项目级向量知识库与记忆生命周期设计.md §4.3 C 上下文管理
- 出自白名单与提示注入原理；原文见 raw/新增功能工作原理说明.md §二 模块 2、模块 3、§六 第 4 条
- 出自白名单配置与禁止路径；原文见 raw/落地清单-纯增量.md §6.3 whitelist.yaml
- 出自"完美去噪不存在"的诚实边界；原文见 raw/项目级向量知识库与记忆生命周期设计.md §15 未知区 #8

## 关联
- 基础：[[project-vector-knowledge-base]], [[distill]]
- 对比：[[provenance-and-tombstone]]（事前拦截 vs 事后审计）
- 应用：[[global-curated-layer]], [[ttl-lifecycle-state-machine]], [[ninety-day-archive-review]], [[hundred-twenty-day-delete-candidate]]
