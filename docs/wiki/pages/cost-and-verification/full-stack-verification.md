---
title: 满血验证与 compose 一键启动
topic: cost-and-verification
entity_type: 方法
aliases: [满血验证, 五项完全体验证, compose一键启动, 五项满血验证]
sources: [raw/神经元大脑B版-现有功能完整讲解.md, raw/神经元大脑-融合统一完整文档.md]
schema_version: v2
---
# 满血验证与 compose 一键启动

## 摘要
满血验证指 2026-11-20 对全部已实现功能做的实跑验证，五项满血验证与 8 批补丁均通过。compose（容器编排）一键启动从零拉起 6 容器、15 秒内三引擎全部健康 200。

## 定义
满血验证是对现有系统"已实现已验证"状态的实证集合，结果记录在 VERIFICATION-REPORT.md 与 PATCH-REPORT.md。compose 一键启动指用 `docker compose -f docker/docker-compose.full.yml up -d` 单命令从零拉起全部容器。

## 关键论点
- 六道降噪闭环沙箱真跑：门控拦截"嗯"、SimHash + Jaccard 命中重复。
- 中枢 → 三引擎真实投递：Hindsight 200 / lore 201 / MemOS 200。
- Hindsight 零 Key 语义检索命中，语义分 0.34；lore 向量检索 0.65。
- MemOS 建集合成功（Neo4j 图库 + Qdrant 向量库）。
- 一键启动修 external network 缺陷后，15 秒内 6 容器全起、三引擎 200。
- 8 批补丁全绿，回归基线（baseline）全程零差异、现有行为零改动。
- 前提：需本地已有 3 个定制镜像，首次部署须 docker load 或本机构建。

## 证据 / 来源
- 出自引擎真实运行状态；原文见 raw/神经元大脑-融合统一完整文档.md §2.4 引擎真实运行状态（2026-11-20 实跑验证）
- 出自投递与启动真实结果；原文见 raw/神经元大脑B版-现有功能完整讲解.md §8.2 投递与启动真实结果（出处：VERIFICATION-REPORT.md）
- 出自一键启动与 compose 缺陷修复；原文见 raw/神经元大脑B版-现有功能完整讲解.md §第六部分：五个引擎的真实状态
- 出自 8 批补丁验收；原文见 raw/神经元大脑B版-现有功能完整讲解.md §8.3 8 批次补丁验收（出处：PATCH-REPORT.md）
- 出自五项满血验证标注；原文见 raw/神经元大脑B版-现有功能完整讲解.md §开头说明（验证：VERIFICATION-REPORT.md 五项满血验证）
- 出自一键启动前提；原文见 raw/神经元大脑-融合统一完整文档.md §6.1 系统与扩展的诚实边界

## 关联
- 基础：[[token-cost-reduction-overview]]
- 对比：[[cqrs-independent-verification]], [[prefix-cache-stable-prompt]], [[local-first-algorithms]]
- 应用：[[judge-on-demand]]
- 风险前瞻：[[long-term-risk-analysis]], [[long-term-risk-hardening]]
- 满血实跑与漏洞修复：[[fullblood-verification-vuln-fix]]
