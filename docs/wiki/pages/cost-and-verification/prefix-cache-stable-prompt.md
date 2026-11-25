---
title: DeepSeek 前缀缓存与稳定 prompt 布局
topic: cost-and-verification
entity_type: 机制
aliases: [DeepSeek前缀缓存, 稳定prompt布局, 前缀缓存, stable-prefix]
sources: [raw/神经元大脑-融合统一完整文档.md, raw/新增功能工作原理说明.md]
schema_version: v2
---
# DeepSeek 前缀缓存与稳定 prompt 布局

## 摘要
DeepSeek 的前缀缓存（prefix cache）对稳定前缀按命中价计费，未命中按 1 元计费，缓存命中与未命中相差约 50 倍。稳定 prompt（提示词）布局要求静态部分字节级不变、动态内容放末尾。

## 定义
前缀缓存指大语言模型对重复的提示词前缀复用已算结果、按缓存命中价计费的机制。稳定 prompt 布局把提示词拆成两段：稳定前缀（stable prefix，判定标准 / 输出格式 / 角色，字节级固定）与可变尾部（variable tail，待判定正文放最后）。两者结合使换正文只改尾部、前缀不失效，从而复用缓存。

## 关键论点
- 空闲时段命中 0.02 元、未命中 1 元、输出 4 元，高峰时段翻倍。
- 缓存命中比未命中便宜 50 倍（1÷0.02），约省 98%，官方确认该数量级。
- 静态规则（系统提示 / 工具定义）放前，动态记忆放末尾。
- 运行中改工具清单、系统提示或加时间戳都会令前缀失效。
- 判定器提示词同样采用稳定前缀 + 可变尾部，换片段仅改尾部。
- 记忆系统提供稳定结构化字段与确定性排序，让前缀可复用。

## 证据 / 来源
- 出自缓存价差与时段；原文见 raw/神经元大脑-融合统一完整文档.md §5.2 官方真实价格（一手来源）
- 出自缓存命中率前提；原文见 raw/神经元大脑-融合统一完整文档.md §5.7 省 token 的诚实边界
- 出自静态前置动态后置；原文见 raw/神经元大脑-融合统一完整文档.md §5.5 四层降本杠杆（按幅度排序）
- 出自 build_prompt 稳定前缀布局；原文见 raw/新增功能工作原理说明.md §模块 4：judge.py —— 判定器（用便宜模型做窄判断，拿不准就交人）
- 出自前缀缓存机制；原文见 raw/神经元大脑-融合统一完整文档.md §模块 4 · judge.py（判定器）

## 关联
- 基础：[[token-cost-reduction-overview]]
- 对比：[[local-first-algorithms]], [[full-stack-verification]], [[cqrs-independent-verification]]
- 应用：[[judge-on-demand]]
- 风险前瞻：[[long-term-risk-analysis]], [[long-term-risk-hardening]]
