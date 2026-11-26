# 内部守护系统（Guardian）· 交付报告

> 专家团：Agent Harness 全流程研发专家团（架构师 → 编码工程师 → 独立测试工程师）
> 交付时间：2026-11-23
> 阶段：P1 设计 → P2 编码（含 R1 返工）→ P3 独立对抗复验 → P4 交付
> 门禁：**通过，可交付**（无阻断/严重/一般/边界级缺陷）

---

## 1. 用户需求与落地结论

用户原文：
> 帮我为这套系统设计一套守护系统，用于监听，报错，阻塞，循环等一系列可能出现的问题，守护系统直接挂载在记忆系统内部，他与codex直接对接，如出现问题用户可通过codex直接操作他

**落地结论**：交付一套挂载在记忆系统内部、统一观测 MCP 工具调用的运行时监护层 Guardian，提供监听/报错/阻塞/循环四类检测，通过 4 个 `neuro_guard_*` 工具对接 Codex，用户可用自然语言完成「查看→诊断→处置→回报」闭环。守护工具**绝不写记忆、改门控、绕去重**。

## 2. 三项拍板决策（用户已确认）

| 决策点 | 用户选择 | 落地情况 |
|---|---|---|
| 挂载方式 | 双保险（运行时装配 + 源码埋点都要） | ✅ 新入口 `mcp_server_guardian.py` 运行时装配 + `mcp_server.py` 追加约 30 行埋点；统一 observe 幂等去重，一次调用恰好一条观测 |
| 检测默认 | 激进全开（全检测默认开、阈值调灵敏） | ✅ L1 12→6 次/60s、超时 5000→3000ms、B2/B3/B5 全调灵敏；7 条误报抑制防线完整保留 |
| 告警方式 | 仅正向拉取（无主动推送） | ✅ 4 工具均为拉取式，守护不主动推送 |

## 3. 系统构成

### 3.1 新增模块（8）
`orchestrator/guardian/`：`__init__.py` / `guardian_config.py`（激进配置+bounds）/ `guardian_store.py`（3 张新表）/ `guardian_core.py`（GuardianHub 检测引擎）/ `guardian_tools.py`（4 工具+白名单+确认）/ `guardian_runtime.py`（装配/回退/线程生命周期）；`orchestrator/mcp_server_guardian.py`（新入口）；`config/guardian.yaml`。

### 3.2 四类检测
| 类别 | 机制 | 激进阈值 |
|---|---|---|
| 监听 | pull 采样 + 热路径探针 | sample_rate 1.0 |
| 报错 | dispatch 统一捕获、错误指纹聚合、脱敏 | 抑制 300s / 上限 500 条 |
| 阻塞 B1-B5 | 超时/锁占用/outbox 积压停滞/心跳缺失/待审积压 | 3000ms×2、K2/20s、60/180s、30×2 |
| 循环 L1-L5 | 高频重复/REDISTILL/NEED_HUMAN/duplicate/调用成环 | 6次/60s、3次、2次、2次、seq6/min3 |

### 3.3 工具与安全
- 3 只读（`guard_status`/`guard_incidents`/`guard_config`）+ 1 唯一写入（`guard_action`）。
- 动作三级白名单：🟢免确认仍要 reason；🟡二次确认 token（零 Key 可用、一次性、120s）；🔴9 个危险动作（删记忆/绕门控/改 DB 路径/执行任意代码等）一律拒绝并记审计。
- `set_threshold` 仅在 bounds 内可调（绝不为 0），越界拒绝。

## 4. 关键返工：G8-1 漏观测竞态（R1 第 1 轮）

- **发现**：主理人实测发现编码者首版 43/43 是单次侥幸——G8-1「一次 dispatch 恰好一条观测」约 30% 概率 FAIL（`0 != 1`）。拒绝采信假完成。
- **真实根因**（编码者返工推翻主理人初判）：后台守护线程（heartbeat→op_set、sample_loop→sample_signals）与主线程 observe→log_call **共用无锁 SQLite 连接**，事务交错抛异常被 fail-safe 吞掉 → 降级 memory_only → DB 记 0 条。
- **根治**：`GuardianHub` 加 `threading.RLock` 串行化全部 conn 访问（observe 落库/incidents/raise_incident/sample_signals/heartbeat/工具分派）。
- **验证**：编码者 20/20 稳定性；独立测试工程师 **8线程×200次×10轮=16000 次并发，db=16000/16000，SQLite 异常 0、降级 0、漏记 0**；RLock 覆盖 6 类 conn 路径零遗漏，嵌套无死锁，锁开销 ratio=1.00×。**确认真根治，非概率掩盖。**

## 5. 验证汇总（独立测试工程师，非编码者自评）

| 项目 | 结果 |
|---|---|
| 编码者验收 | 43/43 AC（R1 返工后 20 次稳定性全过） |
| 独立对抗脚本 | **50/50 PASS，EXIT=0**（A-E 五分节全过，含 16000 次并发压测） |
| 四类检测 | B 节 24/24（逐类触发+不触发两组） |
| 工具安全边界 | 9/9（守护工具无法写记忆、🔴动作全拒、越界拒绝） |
| MCP 入口 | 11 工具握手正常、源码 7 业务分支逐字未改、未装守护零副作用 |
| 回归 | 15 个既有脚本零退化；regression 零差异；py_compile 通过 |
| 零污染 | 生产目录哈希 `9eb473ae…64b` 首尾一致 |
| 缺陷清单 | 阻断 0 / 严重 0 / 一般 0 / 边界 0 |
| 测试守卫同步 | `verify_hardening_adversarial.py` B1 哈希白名单按 R1 授权埋点更新（非掩盖回归），复验 70/70 |

## 6. 纯加法与红线

- 唯一触碰既有实现文件 `mcp_server.py`（+约 30 行埋点：判空快路径 + 通用装饰器 + 一行装饰；7 业务分支、`_call_tool`、返回语义、异常传播逐字未改）。
- **零触碰**：`brain.py`/`brain_hub.py`/`store.py`/`router.py`/`config.py`/全部 17 个 `orchestrator/hardening/` 模块。
- 文档触碰 `AGENTS.md`（新增守护段落 + 修正"6→7+4 工具"落差）；运维配置 `codex-config.generated.toml`（注释态）。
- 独立表不并入 `store.SCHEMA`；零污染（db_path 留空复用注入 conn）。

## 7. Codex / 用户使用方式

1. 切换 MCP 入口到 `orchestrator.mcp_server_guardian`（见 `config/codex-config.generated.toml`），守护工具即暴露（未切换时系统行为逐字不变）。
2. 用户自然语言示例：
   - "系统最近有没有问题" → `guard_status` + `guard_incidents` → 汇报健康与事件。
   - "为什么写入卡住了" → `guard_status` 看 outbox → `guard_incidents(kind=block)` → 给证据（不自动清数据）。
   - "停掉循环重试" → `guard_incidents(kind=loop)` → `guard_action(pause_detector/suppress_tool, reason, confirm)` 两步 → 报审计 id。
   - "把阈值调保守点" → `guard_config` → `guard_action(set_threshold, params, reason, confirm)` 两步 → 复查。
3. 完整触发纪律见 `AGENTS.md` 文末「内部守护系统」段落。

## 8. 诚实边界（非缺陷）

- 事后检测 + 单进程观测，未做极端 QPS 压测基准；无主动推送。
- 二次确认是防误操作 UX 闸门，非密码学安全边界（不抵御完全自主的恶意 codex）。
- L2/L3 依赖 hardening 审计表，无数据时 `insufficient_signal` 诚实降级，不伪造判定。
- 未启用引擎探活标 `not_enabled` 不发请求；真实引擎健康仍由专门验证覆盖。
- AC-V5-2（历史 R2 指纹索引性能子项）为已归档已知边界，非本次回归。

## 9. 交付物清单

| 类别 | 文件 |
|---|---|
| 设计 | `02-design/内部守护系统-设计.md`、`02-design/内部守护系统-设计-R1修订.md`（权威规格） |
| 实现记录 | `04-test/内部守护系统-实现记录.md`（含 R1 返工章节） |
| 独立复验 | `04-test/内部守护系统-独立对抗测试报告.md` |
| 验收脚本 | `demo/verify_guardian.py`（43 条）、`demo/verify_guardian_adversarial.py`（50 条）、`demo/diagnose_guardian_race.py`（竞态诊断） |
| 使用指令 | `AGENTS.md`（文末守护段落） |
| 知识底座 | `brain-orchestration/internal-guardian.md`（47 页/6 主题/347 反链，lint 15 项全空） |

---

**交付终审确认门**：以上为本次「内部守护系统」完整交付。无异议即验收通过；如需调整默认阈值、增补检测类型或启用方式，请说明。
