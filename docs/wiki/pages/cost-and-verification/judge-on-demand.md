---
title: 判定器按需注入
topic: cost-and-verification
entity_type: 组件
aliases: [判定器, 判定器按需注入, judge.py]
sources: [raw/新增功能工作原理说明.md, raw/神经元大脑-融合统一完整文档.md]
schema_version: v2
---
# 判定器按需注入

## 摘要
判定器（judge.py）用便宜模型做相关性初审窄任务，只在必要时注入模型，拿不准就升级人终审。它通过稳定前缀、分段短提示与日 token 上限控制成本，故障则降级全人工。

## 定义
判定器是业务路径中的初审组件，只回答封闭小问题（网页片段相关 / 不相关），不替代人终审。按需注入指模型仅在候选片段判定这一步被调用，其余环节由本地算法完成；压缩自 2026-11-22 起改时间触发、删除由人终审驱动，判定器三分类已退出主流程。

## 关键论点
- build_prompt 拆稳定前缀 + 可变尾部，换片段只改尾部、复用缓存。
- judge_relevance 判片段相关性 / 事实性；judge_lifecycle 降为可选点。
- 最终闸门 gate：删除 / 精选须人确认；压缩改为时间触发免前置确认。
- 置信度 < 0.6 升级人终审，而非换更贵模型（语义判断归人）。
- 判定器不可用则 judge=None 全转人工，吞吐降但不失控。
- 网页 1.2 万字不整篇送模型，先门控去噪、切片、只送候选片段。
- 日 token 上限 200000、最多重判 2 次，防打转与成本失控。

## 证据 / 来源
- 出自判定器工作流程与前缀缓存；原文见 raw/新增功能工作原理说明.md §模块 4：judge.py —— 判定器（用便宜模型做窄判断，拿不准就交人）
- 出自 build_prompt / gate / 降级；原文见 raw/神经元大脑-融合统一完整文档.md §模块 4 · judge.py（判定器）
- 出自网页不整篇送与日 cap；原文见 raw/神经元大脑-融合统一完整文档.md §5.6 本次扩展自身带来的新增节省
- 出自语义判断归人原理；原文见 raw/新增功能工作原理说明.md §六、贯穿全局的 5 条设计原理（为什么整体可靠）
- 出自生命周期预算旋钮；原文见 raw/新增功能工作原理说明.md §三、3 个配置文件的工作原理

## 关联
- 基础：[[prefix-cache-stable-prompt]], [[local-first-algorithms]]
- 对比：[[cqrs-independent-verification]], [[full-stack-verification]]
- 应用：[[token-cost-reduction-overview]]
- 风险前瞻：[[long-term-risk-analysis]]
- 补强与满血验证：[[long-term-risk-hardening]], [[fullblood-verification-vuln-fix]]
