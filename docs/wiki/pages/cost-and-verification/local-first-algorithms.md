---
title: 本地算法优先
topic: cost-and-verification
entity_type: 方法
aliases: [本地算法优先, 规则提炼默认LLM提炼按需, 抽取式默认生成式按需]
sources: [raw/神经元大脑-融合统一完整文档.md, raw/新增功能工作原理说明.md]
schema_version: v2
---
# 本地算法优先

## 摘要
本地算法优先指让 0 token 的确定性本地算法承担主要工作，模型只在必要时调用。落地为抽取式默认、生成式按需，并以 token 预算与日上限等硬闸控制成本。

## 定义
该原则要求能用本地确定性算法解决的就不调用大语言模型：六道降噪防线（门控 / 去重 / 路由 / 冲突消解 / 衰减 / RRF 融合）全部本地、0 token 成本。提炼（distill）侧对应"规则 / 抽取式默认、生成式按需"：默认以规则或抽取方式产出，生成式（generative，生成式）提炼仅在必要时启用。模型调用被 token 预算、日上限等配置约束。

## 关键论点
- 六道防线纯本地确定性算法，0 token 成本，入口就拦重复与垃圾。
- 提炼按抽取式默认、生成式按需，避免无谓的词元开销。
- 注入 token 预算 1800、最大召回 12 条，定义于 config.py::FusionConfig。
- token 估算公式：中文约 1.5 token/字，英文约 0.3 token/字符。
- 判定器日 token 上限 200000，是成本硬闸（lifecycle.yaml）。
- 维护 / 提炼挪空闲时段享半价；分类 / 路由关思考模式。
- 子代理只回摘要、共享稳定前缀跨智能体复用，形成复利。

## 证据 / 来源
- 出自本地算法多干模型少干；原文见 raw/神经元大脑-融合统一完整文档.md §5.5 四层降本杠杆（按幅度排序）
- 出自六道防线 0 token 与配置参数；原文见 raw/神经元大脑-融合统一完整文档.md §5.3 项目真实配置参数（硬数据）
- 出自判定器日上限与时段 / 思考调度；原文见 raw/神经元大脑-融合统一完整文档.md §5.6 本次扩展自身带来的新增节省
- 出自纯加法与结构化强制原理；原文见 raw/新增功能工作原理说明.md §六、贯穿全局的 5 条设计原理（为什么整体可靠）
- 出自 lifecycle.yaml 预算旋钮；原文见 raw/新增功能工作原理说明.md §三、3 个配置文件的工作原理

## 关联
- 基础：[[token-cost-reduction-overview]]
- 对比：[[prefix-cache-stable-prompt]], [[full-stack-verification]], [[cqrs-independent-verification]]
- 应用：[[judge-on-demand]]
- 风险前瞻：[[long-term-risk-analysis]], [[long-term-risk-hardening]]
