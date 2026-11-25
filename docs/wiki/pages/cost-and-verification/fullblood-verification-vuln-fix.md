---
title: 满血从零验证与真实漏洞修复
topic: cost-and-verification
entity_type: 机制
aliases: [满血验证, 漏洞挖掘, MCP入口修复, 并发原子性, R2修复]
sources: [raw/满血验证漏洞修复-R2设计.md]
schema_version: v2
---
# 满血从零验证与真实漏洞修复

## 摘要
对 neuro-brain 做"从 0 满血实跑验证 + 稳定性实验 + 漏洞挖掘"的记录。这次验证首次启动真实 MCP 协议入口，挖出 1 阻断 + 3 严重 + 3 一般真实漏洞（此前多轮只测 Python 层 dispatch，从未测协议入口）。R2 修复全部关闭：V1 MCP SDK 2.3.0 API 适配、V2/V3 并发与去重原子性、V4 引擎响应体校验、V5 索引退化、V6/V7 参数校验。独立复验 37/37 PASS。

## 定义
"满血验证"区别于既有的临时库单测：恢复 6 容器引擎栈全 Up、三引擎 health 200、带 `NEURO_ENABLE_*=1` 打开真实投递开关，从 MCP 协议入口到真实 HTTP 引擎全链路实跑，并做重复/并发/故障注入/规模/TTL 稳定性实验与对抗性漏洞挖掘。英文及缩写就地中文标注：MCP（模型上下文协议）、SDK（软件开发工具包）、RLock（可重入锁）、LSH（局部敏感哈希）、UNIQUE（唯一约束）。

## 关键论点
- **最重要的方法论教训**：此前多轮验证（含"从零全量验证报告"）都只测 Python 层 `dispatch()` 与临时库单测，**从未启动真正的 MCP stdio 协议入口**——导致 V1「双入口都无法启动」这一阻断缺陷长期潜伏。实测发现原入口用 MCP SDK 1.x 装饰器 `@server.list_tools()`，而环境实装 mcp 2.3.0 已移除，改用三参数 `Server.add_request_handler(method, params_type, handler)` + `types.ListToolsResult`/`CallToolResult`；新入口引用不存在的 `_mcp.server`，改为委托原入口 `serve()`。**验证必须覆盖真实对外入口，而非仅内部函数。**
- **V2/V3 并发真缺陷**：`MemoryStore` 用单 SQLite 连接跨线程（`check_same_thread=False`）无锁，100 线程约 20% 抛异常；去重判重与插入非原子 + `exact_hash` UNIQUE 索引，50 线程写同文本触发 UNIQUE 冲突与偶发重复。修复：`threading.RLock` 覆盖全部 17 个 DB 方法 + 锁内判重插入 + `INSERT ... ON CONFLICT(exact_hash) DO NOTHING` 按 rowcount 判 duplicate。
- **V4 响应体静默丢数据**：`router._http()` 只看 HTTP status，引擎返回 `200+{"error":...}` 或 200+HTML 都判成功，不入 outbox → 外部副本永久丢失且不可观测。修复：`_body_verdict()` 解析响应体，明确 error/detail 字段、业务 code 非 2xx、非 JSON 判 error 触发 outbox。**实测校正**：真实 mos 成功体为 `200+{"code":200,"message":"Memory added successfully","data":[]}`，故 `message` 不参与失败判定（`err=error or detail`），否则误伤真实成功——印证"抓真实返回体补验"的必要性。
- **V5 索引退化**：S3 指纹索引保 strict_recall 超集时构造近全库候选，扰动 query 反而比全扫描慢（合成基线偏心——全扫描因文本同质在第 0 行早退）。修复 exact O(1) fast path + 未命中按汉明升序排序；命中场景 33–49× 加速、随机 query 1310×、100 样本召回 100% 一致。唯一未达标断言 AC-V5-2 为合成基线偏心，判定正确性已 PASS，接受为诚实边界。
- **V6/V7**：`recall(top_k<=0)`→[]；`correct()` 前置存在性校验→not_found（保持返回类型兼容）。
- **验证结论**：编码者 35 条 34/35（唯一 FAIL 为 V5-2 性能边界）；独立对抗 37/37 PASS；全套既有脚本零退化；生产目录哈希首尾零漂移；6 容器全 Up。
- **诚实边界**：V2 为串行化缓解非吞吐提升；V4 写侧三引擎真实返回体已抓 mos 一例，其余未逐一验证；V5 保超集固有成本无法消除；V8 语义去重/V9 重放等 healthy 按裁决不改。

## 证据 / 来源
- 出自满血验证发现的 V1–V9 漏洞清单与复现证据；原文见 04-test/满血从零验证与稳定性实验报告.md §2–§4
- 出自 R2 修复方案与 35 条验收；原文见 raw/满血验证漏洞修复-R2设计.md（02-design/满血验证漏洞修复-R2设计.md）
- 出自逐项改动与真实自检；原文见 04-test/满血漏洞修复-R2实现记录.md
- 出自独立对抗复验 37/37 与 3 项裁决意见；原文见 04-test/满血漏洞修复-R2独立复验报告.md

## 关联
- 风险来源（本文验证并修复了其中补强自身的漏洞）：[[long-term-risk-hardening]], [[long-term-risk-analysis]]
- 验证方法论基础：[[full-stack-verification]], [[cqrs-independent-verification]]
- 降级与按需裁决：[[judge-on-demand]]
- 确定性防线：[[local-first-algorithms]]
- 降级与成本背景：[[prefix-cache-stable-prompt]], [[token-cost-reduction-overview]]
