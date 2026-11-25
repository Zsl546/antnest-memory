---
title: 长期隐患根治与缓解——纯加法补强设计
topic: cost-and-verification
entity_type: 机制
aliases: [隐患补强设计, 长期风险根治, 纯加法补强, hardening]
sources: [raw/长期隐患根治与缓解-补强设计.md]
schema_version: v2
---
# 长期隐患根治与缓解——纯加法补强设计

## 摘要
针对《长期稳定性与准确性隐患分析》列出的 S1–S6 稳定性 + A1–A7 准确性共 13 项长期隐患的纯加法补强方案。处置分类：6 项根治、6 项强化、1 项运维标注；新增 `orchestrator/hardening/` 独立模块与组合根，红线 7 文件零触碰，默认全关（opt-in 才生效），52 条验收用例。独立对抗验证 70/70 PASS，13 项全部关闭或诚实标注。

## 定义
补强设计是隐患分析（long-term-risk-analysis）的配套解决方案，遵循"能根治的纯加法根治、固有的做最强缓解并诚实标注"原则。所有新增持久化由调用方注入连接/路径/时钟，默认全关保守；未开启时系统行为与补强前逐字一致。唯一接入点是 `hardened_runtime.install()` 在运行时替换可替换单例（装配而非源码修改），异常 fail-safe 回退。

## 关键论点
- **处置分类**：S1 状态快照根治（WAL 事件日志+启动回放）；S2 TTL 根治（代码侧补跑+水位，常驻侧依赖 cron）；S3 强化（LSH 指纹索引高召回预筛+万级基线，默认全扫描不动）；S4 标注（就绪探测+恢复脚本默认 dry-run，容器不自愈属环境边界）；S5 根治（outbox 容量上限+老化 expired+重放清理，只加数据级状态值）；S6 根治（孤儿 provenance 标 orphaned 不物理删+GC 审计）；A1 强化（反馈采集+可选重排，无信号中性不伪造）；A2 强化（确定性陈旧候选扫描，只提示不自动纠错）；A3 根治于补强路径（阈值配置化+有界自适应，默认 0.6/5 不变，需 opt-in）；A4 强化（融合后可选新鲜度/长尾重排，默认恒等 RRF）；A5 根治（人审队列容量上限+老化归档可恢复）；A6 强化（包装 judge 回调持久化理由/置信度/模型标识，无 Key 记 model_id=none）；A7 强化（既有保守拆条之上做超长段二级从句切分）。
- **源码复核校正**：设计以源码为准纠正隐患文档伪码——TTL 真实 API 是 `lifecycle.review_once` 而非 compress_once/expire_once；Cortex 真实内存字段 `_anchors`/`_pending`/`_need_human`；A7 源码 `split_conservative` 已实现空行/句号切分+长度保护，故按"强化"非"根治"；A3 注入新 `DedupConfig` 即可不改 dedup.py。
- **共用基础设施**：`hardening_config.py`（默认全关）、`hardening_store.py`（6 张新表独立 DDL，不并入既有 SCHEMA）、`hardened_runtime.py`（组合根，fail-safe）、`mcp_server_hardened.py`（新入口）。
- **纯加法红线**：13 项对红线 7 文件（brain/store/gate/dedup/fusion/output_bridge/mcp_server）逐字零触碰；默认 opt-in 保证"装了等于没装，除非显式启用"。
- **验证结论**：编码者 52/52 PASS；独立对抗 70/70 PASS（不复用编码者断言），12 项机制验证生效 + S4 诚实标注，无未关闭项；生产目录哈希零漂移，回归零差异，既有 6+1 工具 7/7 不变。
- **诚实边界**：S2 常驻依赖 cron、A1 依赖真实反馈信号、A6 无 Key 不伪造裁决、S4 环境不自愈——均为设计内诚实标注，非缺陷。

## 证据 / 来源
- 出自处置分类总表与源码复核校正表；原文见 raw/长期隐患根治与缓解-补强设计.md §0
- 出自 S1–S6 稳定性补强逐项方案；原文见 §1
- 出自 A1–A7 准确性补强逐项方案；原文见 §2
- 出自模块清单、红线核验总表、52 条验收用例；原文见 §3–§5
- 出自诚实边界、实施顺序与裁决建议；原文见 §6–§8
- 独立对抗验证证据见 04-test/长期隐患补强-独立对抗测试报告.md（70/70 PASS）

## 关联
- 风险来源（本文是其配套解决方案）：[[long-term-risk-analysis]]
- 满血验证与自身漏洞修复：[[fullblood-verification-vuln-fix]]
- 验证方法论基础：[[full-stack-verification]], [[cqrs-independent-verification]]
- 降级与按需裁决：[[judge-on-demand]]
- 确定性防线：[[local-first-algorithms]]
- 成本背景：[[token-cost-reduction-overview]]
