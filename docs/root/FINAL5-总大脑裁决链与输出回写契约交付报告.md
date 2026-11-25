# FINAL5 · 总大脑裁决链与输出回写契约 —— 交付报告

> 交付日期：2026-11-22 · 项目：neuro-brain · 轨别：全流程任务（想法型）P1→P2→P3→P4
> 状态：**已交付，管家节点设计确认门已过（D1-D4 + 2 项本轮确认）；交付终审待管家节点**
> 语言约定：英文缩写与专有名词在原文后就地中文标注。

---

## 一、一句话结论

**没有拆任何现有结构**：Codex（代码助手）从来不是、也不必是总大脑。本次纯加法补了两件事——(1) 明确四方职责边界，让总大脑（Cortex，编排中枢）成为体系内"总负责人 + 默认裁决者"，Codex 降为体系外的执行者，只通过 MCP（Model Context Protocol，模型上下文协议）单一窗口使用整个体系；(2) 新增一条端到端「Codex 输出 → 总大脑默认审核 →（处理不了/高危）升级人终审 → 三向同步落库」的回写契约，核心是一条三级分级裁决链。

---

## 二、需求演进与已确认决策

用户四轮澄清，最终锁定 4 项决策 + 2 项本轮确认：

| 编号 | 决策 | 来源 | 状态 |
|---|---|---|---|
| D1 | 总大脑形态 = **逻辑独立实体**（独立模块/服务接口，不建独立进程/daemon 守护进程） | 澄清 2 | ✅ 管家拍板 |
| D2 | 回流内容 = **完整输出 + 提炼摘要**（调 `KBManager.distill`） | 原始+澄清 | ✅ 管家拍板 |
| D3 | 回流通道 = **新增 MCP 工具**（纯加法，不改现有 4 工具） | 原始+澄清 | ✅ 管家拍板 |
| D4 | **三级分级裁决链**：总大脑默认审一次；处理不了/高危升级人 | 澄清 3 | ✅ 管家拍板 |
| 确认 1 | 风险分三档：ROUTINE 自动落库、DECISION 落库但精选需人审、CRITICAL 直接人审 | 本轮确认 | ✅ 管家拍板 |
| 确认 2 | 正向流**两条都做**：宿主任务前注入（已有 `cycle_a`，零新代码）+ 新增 `neuro_get_guidance` 拉取工具；均标注"无推送" | 本轮确认 | ✅ 管家拍板 |

---

## 三、四方职责边界（已落地）

| 角色 | 本质 | 裁决权 | 持业务库句柄 | 本次变化 |
|---|---|---|---|---|
| **总大脑 Cortex** | 体系内总负责人，逻辑独立（纯 Python 类，非独立进程） | **默认裁决者**（新增第一道） | 否（`holds_env_db_handle=False`，隔离命门） | +`review_output()` +`output_review_stats()`，status 加 `holds_output_bridge_handle` |
| **Codex** | 体系外执行者，只走 MCP 单一窗口 | 无裁决权；输出先落库再审核 | 否 | +2 工具：`neuro_submit_output`（回写）+ `neuro_get_guidance`（拉取支撑） |
| **用户（人）** | 最高裁决者，仅升级时介入 | 终审权（处理不了/高危） | 否（经工具/CLI 命令行） | 复用现有待审队列 + `resolve_pending` |
| **项目本地库** | 完整输出+摘要+待审隔离区 | 纯存储 | 本身即存储，句柄由调用方临时构造、用完即弃 | 新增"输出回写"记录类型 + 统计字段 |

**关键精确点**：总大脑与各大脑是**管辖/调度关系**；Codex 与总大脑是**协作关系**（Codex 调用总大脑这一个窗口，不是被它管的下属大脑）。

---

## 四、三级分级裁决链（核心）

### 4.1 三级裁决速览

| 级别 | 触发条件（可判定） | 动作 |
|---|---|---|
| **第一道·总大脑审核**（默认必过） | 所有 Codex 回流输出无条件先过一次 | 编排 judge（判定器）语义裁决 + gate（门控）格式门 + dedup（去重）重复门 + 风险分级 → `ReviewDecision` |
| **第二道·人工终审**（升级） | ① judge 返回 NEED_HUMAN（无 judge/置信<0.6/异常/未知标签）② 与项目库高相似记忆语义冲突 ③ 不可逆/承诺类 ④ 审核过程抛异常 ⑤ risk=CRITICAL | 人确认才生效，驳回则丢弃+审计；均带 `escalation_reason`（升级原因） |
| （旁路）确定性短路 | gate 不过（噪音/过短）；dedup 命中且语义一致 | 不进语义审核，直接 rejected/duplicate |

### 4.2 风险三档（管家确认）

| 类目 | 级别 | 审核后动作 |
|---|---|---|
| process_log / code_artifact / fact（过程记录/代码产物/事实） | ROUTINE | 总大脑 PASS → 自动落库；提交精选需人审 |
| decision / conclusion（决策/结论） | DECISION | 落库；提交精选需人审 |
| commitment（承诺）/ PROMOTE（晋升）/ DELETE（删除）/ `submit_to_curated=true` | CRITICAL | **直接升级人终审**，总大脑不自动放行 |

### 4.3 总大脑"审核"是什么机制

总大脑本体无 LLM（大语言模型）、无数据库。审核 = **编排 + 决策**：四输入（submission/verdict/checks/risk）→ 三动作（确定性复核 + 升级判定 `should_escalate` + 风险门）→ 输出结构化 `ReviewDecision`。语义只由可注入的 judge 回调产出（无 judge → NEED_HUMAN，绝不硬编码关键词/正则），总大脑综合 judge + gate + dedup + risk 回答"放行/升级/丢弃"。**fail-safe（失效安全）**：审核异常一律升级 NEED_HUMAN，绝不默认放行。

---

## 五、端到端数据流

### 5.1 正向（决策支撑 → Codex）——两条通道，均无推送

MCP 是被动工具模型，总大脑**无法主动 push（推送）**。缓解为两条"拉"的路径：
- **通道 A（宿主注入）**：宿主在派任务前调 `cycle_a_with_projects(task)`（已存在，零新代码），把 output 注入 Codex 上下文；
- **通道 B（工具拉取）**：Codex 执行中按需调 `neuro_get_guidance(task)`，内部同样调 `cycle_a_with_projects` 返回支撑。

### 5.2 反向（Codex 输出 → 三向同步）——一次 `neuro_submit_output`

六步：`gate+dedup` → 落完整输出到项目库 → `distill` 摘要 → `review_output` 总大脑审核 → 按 risk 提交精选/升级人审 → 返回 `SubmitAck` 三向回执（落库/摘要/裁决/待审/计数）。设计原则：**各自独立、部分失败可观测、不伪原子**。

---

## 六、实现文件清单

| 文件 | 职责 | 类别 |
|---|---|---|
| `orchestrator/output_bridge.py`（630 行） | 四数据结构 + 风险枚举 + `classify_risk`/`should_escalate` + `OutputBridge`（submit/resolve_pending/stats/get_ack/isolation_status/get_guidance） | 新增 |
| `orchestrator/brain_hub.py`（251 行） | Cortex `+review_output` / `+output_review_stats`，status 加隔离断言 | 纯加法修改 |
| `orchestrator/mcp_server.py`（172 行） | +2 工具定义 +2 dispatch 分支 + 惰性 bridge 单例 | 纯加法修改 |
| `orchestrator/judge.py`（158 行） | +`OUTPUT_REVIEW_CRITERIA` 常量 | 纯加法修改 |
| `config/lifecycle.yaml`（32 行） | +`output_review` 配置段（enabled/阈值/需人审类目） | 纯加法修改 |
| `demo/verify_output_bridge.py`（317 行） | A1-A13 功能验收（20 子用例） | 新增 |
| `demo/verify_output_bridge_adversarial.py`（746 行） | 独立对抗（47 用例） | 新增/测试版 |
| `demo/verify_extensions_adversarial.py`（689 行） | 1.1 mtime 守卫改为"授权白名单+行为等价" | 测试脚本修正 |
| `02-design/总大脑与codex职责边界-输出回写契约设计.md`（642 行） | P1 架构设计（管家已确认） | 新增 |
| `04-test/输出回写契约-独立对抗测试报告.md`（318 行） | P3 独立测试报告 | 新增 |

现有 35 个 orchestrator 模块中，双循环 7 方法签名、MCP 现有 4 工具 if 链、judge.py 现有函数体、配置原字段语义**全部保留**，公共行为 `regression_baseline --check` 逐字节等价。

---

## 七、验证矩阵（主理人亲自复跑，全绿）

| 脚本 | 结果 |
|---|---|
| 独立对抗 `verify_output_bridge_adversarial` | **47/47 PASS** |
| 功能验收 `verify_output_bridge` | **20/20 PASS** |
| 回归基线 `regression_baseline --check` | 逐字节等价 ✅ |
| 扩展自检 `verify_extensions_local` | 46/46 |
| 独立对抗（旧）`verify_extensions_adversarial` | 25/25（mtime 守卫已修） |
| 融合冒烟 `verify_fusion_smoke` | 14/14 |
| 无人值守升级 `verify_upgrades` | 36/36 |
| KB 容器 `verify_kb_container` | 9/9 |
| judge mock `verify_judge_llm_mock` | 13/13 |
| library MCP mock `verify_library_mcp_mock` | 11/11 |
| KB 管理者 `verify_kb_manager` | 30/30 |
| KB 管理者对抗 `verify_kb_manager_adversarial` | 63/63 |
| 项目大脑 `verify_project_cortex` | 31/31 |
| 项目大脑对抗 `verify_project_cortex_adversarial` | 44/44 |

---

## 八、返工闭环（如实记录）

1. **mtime 守卫争议**（P3 发现）：`verify_extensions_adversarial` 的 1.1 守卫硬编码"16 老模块 mtime ≤ 2026-11-20"，而设计明确授权改 `brain_hub.py`/`mcp_server.py`（mtime 变 11-22）。主理人 + 独立测试工程师双重核实：双循环 7 方法签名原样、MCP 旧 4 工具链完整、judge 现有函数全在、行为基线绿 → 判定为**代理指标过时，非功能退化**。测试工程师把这两个文件列入"授权白名单"（豁免 mtime，改校验签名存在+旧工具+baseline 绿），其余 14 模块 mtime 硬约束不变，未删守卫也未放宽日期 → 25/25。
2. **enabled 开关惰性**（P2 缺陷，返工第 1 轮）：独立测试 G06 发现 `output_review.enabled` 声明了但 `submit()` 不消费（true/false 行为逐字段相同）。主理人复现属实 → 退回编码者补实现。修复后 `enabled=false` 跳过 judge/总大脑审核、仅落库+摘要、decision=DEFERRED、review_deferred=True；默认 true 行为不变 → 对抗 47/47。

所有 FAIL 均定位根因并闭环，无一静默放过。

---

## 九、P4 交付引导（形态判定与运行说明）

**形态**：本地 Python 库/模块 + CLI 验证脚本 + 2 个 MCP 工具 —— 属于「CLI 工具 / 库 / 桌面脚本」档，**不涉及上线发布**，无需 sites/cloud-service。

**运行与接入说明**：
- 两个新 MCP 工具已注册进 `orchestrator/mcp_server.py` 的工具清单与 dispatch：`neuro_submit_output`（Codex 回写输出，触发三向同步）、`neuro_get_guidance(task)`（Codex 拉取决策支撑）。
- 正向流通道 A：宿主在任务前调 `ProjectAwareCortex.cycle_a_with_projects(task)` 注入决策支撑；通道 B：Codex 调 `neuro_get_guidance`。
- 反向流：Codex 调 `neuro_submit_output(content, project, mem_type, submit_to_curated, task_ref)`，返回 `SubmitAck` 回执。
- 配置：`config/lifecycle.yaml` 的 `output_review` 段（enabled 默认 true、阈值、需人审类目）。
- 自检：`python3 demo/verify_output_bridge.py`、`python3 demo/verify_output_bridge_adversarial.py`。

**未执行上线**：本形态无需发布；管家节点未要求线上交付。

---

## 十、确认状态标注

- **管家节点已确认的决策**：D1-D4 + 风险三档 + 正向双通道（本轮两问均选推荐）。
- **默认假设（可推翻，未经单独确认）**：judge 签名适配器（Cortex 的 `judge(content,mem_type)` 与 `judge.py` 的 `JudgeFn(prefix,tail)` 不混用）；待审队列当前用注入的 dict-like 内存 store（SQLite `pending_reviews` 持久化留后续）；默认 project=`default`；人审 reviewer 为字符串非真实鉴权。
- **未经管家终审的阶段**：交付终审（本报告即为呈交物）。P1 设计确认门已过。

---

## 十一、知识底座编译状态

项目 `.wiki-creator/` 仍只有空骨架（主题清单至今未确认）。按"不擅改 SCHEMA、新主题须经管家节点确认"的红线，**未擅自编译**。架构师本轮产出 2 条拟入库知识条目（① 裁决权分层：语义判定/确定性门/综合决策三者分离；② HITL 升级作为置信度门控的人档），待管家确认主题清单后统一编译。

---

## 十二、诚实边界

1. **未接真实凭证**：真实 DeepSeek（深度求索）API Key、真实资料库 MCP（模型上下文协议）均未接（无凭证）。judge 缺省时所有语义判断走 NEED_HUMAN 升级人工；摘要走抽取式降级并如实标注。**在接真实 judge 前，"总大脑自动审核"实际只能做确定性检查（格式/去重/风险分级），语义层面会大量堆积到人工待审队列**——这是"语义不硬编码、不伪造"原则的必然结果。
2. **MCP 被动性**：总大脑无法主动推送决策支撑，只能被拉取；文档与实现注释显式写"无推送"。
3. **无 judge 的承诺识别盲区**：无 judge 且 Codex 恶意把承诺内容伪装成 `mem_type=fact` 且不提交精选时，纯落库的承诺内容无法自动识别——已知未知区，靠"落库≠生效、精选必人审"收窄风险面，非彻底消除。
4. **人审无真实鉴权**：reviewer 为字符串，非 JWT（JSON Web Token）/SSO（单点登录）鉴权，面向真实用户前需补协议。
5. **待审队列未持久化**：当前内存 store，重启后待审队列不恢复（SQLite 持久化留后续）。
6. **长时/真实场景未测**：`--forever` 长时循环、真实联网抓取 + 真实 LLM 场景未做小时级实测；对抗测试证明的是结构与逻辑正确性，不保证真实 LLM 百分百不中提示注入。
