---
title: 内部守护系统 Guardian
topic: brain-orchestration
entity_type: 机制
aliases: [Guardian, 守护系统, 运行时监护层, neuro_guard]
sources: [raw/内部守护系统-设计-R1修订.md]
schema_version: v2
---
# 内部守护系统 Guardian

## 摘要
Guardian（守护系统）是挂载在记忆系统内部的运行时监护层，统一观测 MCP（Model Context Protocol，模型上下文协议）分发层的全部工具调用，提供监听、报错聚合、阻塞检测、循环检测四类能力，并通过 4 个 `neuro_guard_*` 工具让 Codex 及用户完成「查看→诊断→处置→回报」闭环。它与记忆写入是两条路：守护工具只读观测或调整守护自身配置，**绝不写记忆、改门控、绕去重**。用户拍板三项：双保险挂载、激进全开检测、仅正向拉取（无主动推送）。

## 挂载：双保险 + 统一幂等观测
- **运行时装配（权威观察者）**：新入口 `mcp_server_guardian.py` 在运行时追加 4 个工具、装饰 `mcp_server.dispatch`，沿用 hardened_runtime 已验证的 fail-safe 回退。
- **源码埋点（兜底）**：`mcp_server.py` 仅追加约 30 行——模块级观察者槽位、`_guard_observed` 通用装饰器、`dispatch` 上方一行装饰器；7 个业务分支与 `_call_tool` 逐字未改。
- **不双计数**：`runtime_observer_active` 仲裁——装配在时埋点让位、装配不在时埋点兜底；`contextvars` 贯穿的 `call_id` + 有界 LRU（≤256）幂等 ledger 兜底，任何时刻一次调用恰好一条观测。
- 未装守护时 `hub is None` 判空直返，系统行为逐字不变、性能影响可忽略。
- R1 返工真实缺陷：后台守护线程与主线程共用无锁 SQLite 连接，事务交错异常被 fail-safe 吞掉导致「漏观测」（30% 概率）；根治方案为 `GuardianHub` 加 RLock 串行化全部 conn 访问，独立压测 16000 次并发零漏记。

## 四类检测
| 类别 | 机制 | 激进阈值（R1） |
|---|---|---|
| 监听 | pull 采样 + 热路径探针（调用/延迟/outbox/待审/Cortex/引擎健康） | sample_rate 1.0 |
| 报错 | dispatch 统一捕获，按错误指纹聚合，同指纹抑制窗口内只累加 | 抑制 300s，最大 500 条，密钥脱敏 |
| 阻塞 B1-B5 | 调用超时（连续样本）、锁占用、outbox 积压/停滞、心跳缺失、待审积压 | B1 3000ms×2、B2 K2/20s、B3 60/180s、B5 30×2 |
| 循环 L1-L5 | 同工具高频、反复 REDISTILL/NEED_HUMAN、重复 duplicate、调用图成环 | L1 6次/60s、L4 3次、L2/L3 2次、L5 seq6/min3 |

- 误报控制七防线：默认保守可调、抑制窗口、白名单（loop_exempt）、连续样本、分位/最大值、采样上限、`insufficient_signal` 不伪造判定。
- L2/L3 依赖 hardening 审计表，无数据时返回 `insufficient_signal` 并在 `detector_coverage` 标注，不伪造裁决。
- 后台线程（心跳/主动探活/锁探测/采样）默认开，`daemon=True` + 单一 `stop_event` 可中断，仅 `install()` 创建、`uninstall()` 幂等 join，重复安装不重复启动。探活只读、锁探测立即释放。

## 工具与安全边界
| 工具 | 权限 | 用途 |
|---|---|---|
| `neuro_guard_status` | 只读 | 健康总览 + 信号快照 |
| `neuro_guard_incidents` | 只读 | 事件查询（kind/state/severity/limit/since） |
| `neuro_guard_config` | 只读 | 生效配置快照 + 探测器覆盖 + 阈值边界 |
| `neuro_guard_action` | **唯一写入** | 白名单三级 + reason 必填 + 二次确认 + 全量审计 |

- 动作白名单：🟢 只读语义（ack/resolve/refresh/clear_counters，免确认仍要 reason）；🟡 可逆配置（suppress_tool/pause_detector/set_threshold/set_heartbeat_enabled，需二次确认 token）；🔴 9 个危险动作（purge_memories/delete_memory/write_memory/bypass_gate/drop_outbox/edit_obsidian/set_db_path/run_arbitrary_code/disable_judge_globally）一律拒绝并记审计。
- 二次确认用 `secrets.token_hex` 在进程内存登记，零 Key 可用、一次性、120s 过期；定位为防误操作 UX 闸门，非密码学安全边界。
- `set_threshold` 只能在 bounds 内调整（threshold≥2、timeout≥500ms、suppress≥30s，绝不为 0），越界拒绝且不写 op_state。

## 与既有子系统的关系
- 与 `hardening_daemon`（周期治理：TTL 补跑/outbox 治理/provenance GC）职责分离：hardening 是后台周期治理，Guardian 是实时可观测 + 人工干预入口；共用 conn/表/配置加载但不打架。
- 复用 `hardening_store` 的 `op_state` 水位、`cortex_snapshot` 的 WAL 审计、`hardening_config` 的时钟与 conn 注入范式。
- 事件记录在 3 张独立新表（`guard_call_log`/`guard_incident`/`guard_action_log`），不并入 `store.SCHEMA`。

## 验证与边界
- 编码者 43/43 AC；独立对抗 50/50，竞态根治经 16000 次并发压测确认；回归零退化、零污染、MCP 11 工具握手正常。
- 边界：事后检测 + 单进程观测，未做极端 QPS 压测基准；无主动推送；二次确认非密码学安全；L2/L3 无审计数据时诚实降级。

## 关联
- 编排基础：[[cortex-dual-loop]], [[rrf-decision-support]], [[five-environment-brains]]
- 观测对象：[[output-writeback-contract]], [[user-material-ingest]], [[three-tier-adjudication]], [[neuro-get-guidance]]
- 职责与项目：[[responsibility-boundaries]], [[project-vector-brain-integration]]
- 周期治理对照：[[long-term-risk-hardening]]
