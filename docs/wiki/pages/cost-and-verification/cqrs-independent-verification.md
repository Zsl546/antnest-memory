---
title: CQRS 独立评估与零退化方法论
topic: cost-and-verification
entity_type: 方法
aliases: [CQRS只读评估, 独立对抗测试, 零退化方法论, verify_extensions.py]
sources: [raw/新增功能工作原理说明.md, raw/神经元大脑-融合统一完整文档.md]
schema_version: v2
---
# CQRS 独立评估与零退化方法论

## 摘要
独立评估（verify_extensions.py）以 CQRS（命令查询职责分离）思想把只读校验路径与业务写入路径分离，靠断言而非模型自评验证效果。零退化指通过回归基线守护现有行为零改动。

## 定义
CQRS（Command Query Responsibility Segregation，命令查询职责分离）指读取路径与写入路径分开；此处评估器只读新表与资料库，不经过采集 / 生命周期业务路径。零退化方法论以回归基线（demo/.baseline.json）为保护网，要求每次增量后现有行为与基线完全一致。

## 关键论点
- 五个检查：回归零差异、项目隔离（查 A 命中 B 不命中）、溯源完整、TTL 状态转移、判定质量抽检。
- 验证强度阶梯：确定性断言优先（前四项），判定准确率仅在有人工标注时测。
- 生成者与评估者分离：质检员独立上下文，只看产物与溯源，不看推理过程。
- 工具回执 ≠ 业务事实：剪藏返回成功须再查 targets 确认节点可达。
- 禁止模型自评，不让模型给自己打分；确定性断言可复现、可审计。
- 判定质量无人工标注时标注"未知区"，不虚构量化分数。
- 纯加法 + 回归基线：关开关回原行为，8 批补丁回归零差异。

## 证据 / 来源
- 出自 CQRS 只读评估与五个检查；原文见 raw/新增功能工作原理说明.md §模块 8：verify_extensions.py —— 独立评估（不靠模型自评，靠断言）
- 出自生成者与评估者分离；原文见 raw/新增功能工作原理说明.md §模块 8：verify_extensions.py —— 独立评估（不靠模型自评，靠断言）
- 出自独立质检员与禁止自评；原文见 raw/神经元大脑-融合统一完整文档.md §模块 8 · verify_extensions.py（独立评估）
- 出自五层去噪闸门；原文见 raw/神经元大脑-融合统一完整文档.md §3.5 五层去噪闸门（防污染核心）
- 出自未知区诚实边界；原文见 raw/新增功能工作原理说明.md §七、诚实边界（如实说明，不夸大）
- 出自纯加法与回归零差异；原文见 raw/新增功能工作原理说明.md §六、贯穿全局的 5 条设计原理（为什么整体可靠）

## 关联
- 基础：[[full-stack-verification]]
- 对比：[[judge-on-demand]], [[prefix-cache-stable-prompt]], [[local-first-algorithms]]
- 应用：[[token-cost-reduction-overview]]
- 风险前瞻：[[long-term-risk-analysis]]（长期稳定性与准确性隐患推演，本文方法论是其验证基础）
- 补强与满血验证：[[long-term-risk-hardening]], [[fullblood-verification-vuln-fix]]
