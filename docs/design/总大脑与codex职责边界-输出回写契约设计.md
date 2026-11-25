# 总大脑与 Codex 职责边界 & 输出回写契约 —— Agent Harness 架构设计

> 设计台账：2026-11-22 · neuro-brain · v1 · 关键决策 4 项（D1-D4，管家节点已拍板）+ 设计子决策 9 项 · 未知区 6 项
> 轨别：**新建轨（纯加法扩展）**。本文只做设计，不含实现代码；所有接口签名/结构/配置均为"照此即可编码"规格。
> 状态标注：**「已确认」= 管家节点拍板（D1-D4）**；**「默认假设」= 架构师建议，可推翻**。

---

## 0. 速览（供管家节点 60 秒审阅）

### 一句话结论

**Codex 从来不是、也不必是总大脑；本次不拆任何现有结构，只做两件纯加法的事——(1) 新增一条 `codex 输出 → 总大脑默认审核 → (处理不了/高危)升级人终审 → 三向同步落库` 的回写契约（含三级分级裁决链）；(2) 显式写清四方职责边界。总大脑仍是逻辑独立、无业务库句柄的编排器，它"审核"= 编排 judge 语义裁决 + gate/dedup 确定性检查 + 风险分级，输出结构化裁决决策，而非自己凭空判语义。**

### 职责边界速览表

| 角色 | 本质 | 对体系的入口 | 裁决权 | 持有业务库句柄 | 本次变化 |
|---|---|---|---|---|---|
| **总大脑 Cortex** | 大脑体系内部"总负责人/总调度"，逻辑独立实体（纯 Python 类，非独立进程） | 内部：`cycle_a*` 产出决策支撑、`review*` 审核落库 | **默认裁决者**（第一道，新增）；取代原 judge 在落库链上的决定位置 | **否**（`holds_env_db_handle=False`，隔离命门） | **+1 方法** `review_output()` + 审核统计 |
| **Codex** | 体系**外**执行者，只通过单一 MCP 窗口使用整个体系 | 外部：调 MCP 工具 `neuro_*`（现 4 + 新 2） | 无裁决权；输出**先完整落库、再经审核**才可能进精选 | 否（只经工具，不接触库） | **+2 工具** `neuro_submit_output`（回写）+ `neuro_get_guidance`（拉取决策支撑） |
| **用户（人）** | 最高裁决者，仅在升级时介入 | `resolve_pending()` 人终审确认/驳回 | **终审权**（处理不了 / 高危类目） | 否（经工具/CLI） | 复用现有 HITL 队列，不改语义 |
| **项目本地库** | codex 完整输出的落地处 + 提炼摘要 + 待审隔离区 | `ProjectBrain.promote` / `KBManager.distill` | 无（纯存储） | 本身即存储，句柄由调用方**临时构造、用完即弃** | 新增"输出回写"记录类型 + 统计字段 |

### 三级裁决速览表

| 级别 | 名称 | 触发条件（可判定） | 动作 | 落点 |
|---|---|---|---|---|
| **第一道** | 总大脑审核（默认必过） | 所有 codex 回流输出，**无条件**先过一次 | 编排 judge 语义裁决 + gate 格式门 + dedup 重复门 + 风险分级 → `ReviewDecision` | PASS→按 risk 落库/提交；NEED_HUMAN→升级；REJECT→丢弃+审计 |
| **第二道** | 人工终审（升级） | ① judge 返回 NEED_HUMAN（无 judge / conf<0.6 / 异常 / 未知标签）② 与项目库高相似记忆语义冲突 ③ 不可逆/承诺类超边界 ④ 审核过程抛异常 ⑤ risk=CRITICAL/PROMOTE/DELETE | 人确认才生效；驳回则丢弃+审计 | 待审队列 `PendingReview` |
| （旁路） | 确定性短路 | gate 不过（噪音/过短）；dedup 命中且语义一致 | 不进语义审核，直接 rejected/duplicate | 审计 + 权重提升 |

### 端到端数据流时序（mermaid）

```mermaid
sequenceDiagram
    autonumber
    participant H as 宿主(轮询/拉取)
    participant C as Codex(体系外执行者)
    participant M as MCP Server(被动工具层)
    participant B as OutputBridge(回写协调器·新增)
    participant CB as 项目本地库(临时句柄)
    participant CT as 总大脑Cortex(默认裁决者)
    participant J as Judge回调(可注入)
    participant U as 用户(人·终审)

    Note over H,C: 【正向数据流】总大脑无法主动 push（MCP 被动性）
    H->>CT: 任务前主动调 cycle_a_with_projects(task) 取决策支撑
    CT-->>H: output(决策支撑)
    H->>C: 注入 output 作为任务上下文
    C->>C: 执行任务，产出完整输出

    Note over C,B: 【回写链】一次 neuro_submit_output 串起来
    C->>M: neuro_submit_output(content, project, mem_type, submit_to_curated, task_ref)
    M->>B: bridge.submit(OutputSubmission)
    B->>B: ① gate 格式门 + dedup 重复门(确定性)
    B->>CB: ② 临时句柄→落完整输出(project_kb), 用完即弃
    B->>CB: ③ distill 摘要(kb_manager, judge 语义或抽取式降级)
    B->>CT: ④ review_output(submission, verdict, checks, risk) 请求审核
    CT->>J: 语义裁决(stable_prefix + untrusted tail) → Verdict
    J-->>CT: PASS|0.9 / NEED_HUMAN / REJECT ...
    CT->>CT: 适配器折算 + 升级判定 + 风险门 → ReviewDecision
    alt PASS 且 risk 允许
        CT-->>B: PASS
        B->>CB: 按 risk 决定是否 promote 到精选层
    else NEED_HUMAN / 高危
        CT-->>B: NEED_HUMAN(escalation_reason)
        B->>B: 入待审队列 PendingReview
        U->>B: resolve_pending(id, approve=true/false)
        B->>CB: 确认后落库/提交；驳回则丢弃+审计
    else REJECT
        CT-->>B: REJECT(reason)
        B->>B: 丢弃 + 审计(不落正式库)
    end
    B-->>M: SubmitAck(落库/摘要/裁决/待审/计数)
    M-->>C: JSON 回执(三向同步)
```

---

## 1. 需求规格

| 维度 | 内容 | 状态 |
|---|---|---|
| 目标与用途 | 重新划分"总大脑 / codex / 用户 / 项目本地库"职责边界；补一条端到端输出回写契约，核心是新增三级分级裁决链 | 已确认 |
| 成功标准 | codex 输出先完整落项目库 + 提炼摘要；经总大脑默认审核；处理不了/高危升级人；三向同步回执；纯加法零退化 | 已确认 |
| 验收来源（oracle） | `demo/verify_*.py` 现有测试全绿 + 新增 `verify_output_bridge*.py`（见 §22 验收标准 12 条）；旧断言 `holds_env_db_handle=False` 保持 | 已确认 |
| 任务结构 | 一次 `neuro_submit_output` = 确定性门 → 落库 → 摘要 → 审核 → 按裁决提交/升级 → 回执（固定管线 + 条件分支），非动态 function-calling | 已确认 |
| 数据/资源边界 | 项目本地库（`.node.json`/SQLite）；总大脑内存态（anchor/pending/need_human）；不碰外部真实 LLM/资料库 | 已确认 |
| 硬约束 | D1 逻辑独立实体（**不建独立进程/HTTP 服务**）；D2 完整输出+摘要双写；D3 纯加法新 MCP 工具不改现有 4 工具；D4 三级裁决链复用现有 `judge.py` 底座 | 已确认 |
| 用户与场景 | 管家节点（人）为最终决策者；codex 为体系外调用者；总大脑为内部默认裁决者 | 已确认 |
| 边界（不做什么） | 不改双循环 7 方法签名/行为；不改 `kb_manager` 现有方法；不改 `judge.py` 现有行为；不接真实 LLM；不做独立进程 | 已确认 |
| 技术栈约束 | Python 3.11、现有 `orchestrator/` 模块、MCP SDK（可选，未装可 dispatch）、PyYAML；纯标准库优先 | 已确认 |
| 模型策略与成本 | 无真实 LLM：judge 可注入、缺省 NEED_HUMAN；语义摘要有 judge 用 judge，无则抽取式降级（如实标注）；决策型模型档位为未来扩展点 | 已确认（默认假设档位） |
| 效率与体感 | 单次 submit 同步返回；judge 调用 ≤1 次/输出；无流式要求；无前缀缓存硬要求（但 judge prompt 用稳定前缀，继承现有 `build_prompt`） | 已确认 |

### 已拍板决策台账（D1-D4，管家节点逐字拍板）

| 编号 | 决策 | 来源轮次 | 落地约束 |
|---|---|---|---|
| D1 | 总大脑形态 = **逻辑独立实体**（Cortex 独立模块/服务接口，不要求独立进程/daemon） | 澄清 2 | 禁止设计独立进程/HTTP 服务；纯加法可立即验证 |
| D2 | 回流内容 = **完整输出 + 提炼摘要** | 原始+澄清 | 完整输出存项目库；`KBManager.distill` 生成摘要；裁决通过后可提交全局精选层 |
| D3 | 回流通道 = **新增 MCP 写回工具** `neuro_submit_output` | 原始+澄清 | 纯加法，不改现有 4 工具（remember/recall/correct/status） |
| D4 | **三级分级裁决链**：总大脑默认审一次；处理不了/高危升级人 | 澄清 3（最新最关键） | 复用 `judge.py`（Verdict/gate/lifecycle.yaml），总大脑取代 judge 在落库链的决定位置；语义不硬编码 |

---

## 2. 架构范式 P

| 子维度 | 决策 | 理由 |
|---|---|---|
| 扩展方式 | **依赖注入 + 纯加法插件式**（bridge 注入 cortex/kb_manager_factory/judge/risk_policy；新工具挂到现有 dispatch） | 承袭现有 `ProjectAwareCortex.attach_registry`、`KBManager(judge=...)` 的注入风格；不改内核，能力靠注入，可推翻可逆 |
| 配置方式 | **声明式（YAML）为主 + 结构化字段为辅**：风险分级、升级条件、需人审类目写入 `config/lifecycle.yaml`（扩展新段，不改原字段语义） | 复用现有 `require_human_for`/`judge_confidence_min`；阈值可调度，无需改代码 |
| 部署拓扑 | **单机、同进程**（D1：逻辑独立实体，非独立进程） | 纯加法、零运维增量；隔离靠"无 DB 句柄 + 临时句柄"而非进程边界 |
| 编排模式 | **中心化调度**：总大脑为唯一默认裁决者，体系对外只一个窗口（MCP）；正向数据流靠宿主拉取（非推送） | 与用户"多了一个总负责人""codex 只通过这一个窗口使用整个体系"逐字一致 |

**范式取舍的量化权衡**：
- 选"逻辑独立实体"而非"独立进程"：进程隔离收益（崩溃隔离/资源配额）在本场景**用不上**（总大脑无状态库句柄、纯编排），却带来 IPC 序列化 + 部署 + 调试成本。D1 已拍板，且"纯加法可立即验证"权重最高。
- 选"中心化裁决"而非"各大脑自裁决"：避免 N 个大脑 N 套裁决标准导致语义漂移；代价是总大脑成为单点——通过"judge 可注入 + 升级兜底"缓解，且现有系统已是此拓扑。

---

## 3. 技术栈选型

| 项 | 选型 | 理由 |
|---|---|---|
| 语言 | Python 3.11 | 与现有 `orchestrator/` 一致 |
| 运行时/框架 | 现有 `NeuroBrain` 门面 + `Cortex`/`ProjectAwareCortex` + 新增 `OutputBridge` | 复用门面与双循环，bridge 为纯编排类 |
| 关键依赖 | `mcp`（可选）、`PyYAML`、标准库 `dataclasses/json/hashlib/time` | 与 `mcp_server.py`/`judge.py` 现有依赖一致 |
| 运行环境 | 同进程 import；MCP stdio（可选）；无网络、无外部凭证 | 凭证不进执行环境（无凭证概念）；写操作半径 = 项目本地库目录 |

**模型组合**（四分类档位；当前无真实 LLM，档位为接入位，不虚构规格）

| 档位 | 候选模型 | 职责 | 单价量级（注明核实日期） | 预估 token 占比 |
|---|---|---|---|---|
| 确定性代码 | — | gate 格式门、dedup(SHA256+SimHash64+Hamming≤5+Jaccard≥0.6)、风险分级路由、升级判定、状态机、审计 | — | 0（不经模型） |
| 决策型模型（System One） | 未接入（扩展点：知识库 model 条目 Jev/CLM-8B，需用户确认） | 未来承接"是否升级人"的窄决策 | 未核实（当前 N/A） | 0（当前） |
| 快速低价 LLM | 可注入 judge 回调（用户/宿主提供），无真实 LLM 时为 None | 语义裁决（PASS/REJECT/NEED_HUMAN）+ 语义摘要 | 未核实（当前 N/A） | 当前 0；接入后主要 token |
| 强力 LLM | —（codex 自身在体系外，不在本 harness 预算内） | — | — | — |

> 诚实边界：**当前无任何真实 LLM 接入**。`judge=None → NEED_HUMAN`（`judge.py`/`kb_manager` 既有行为），摘要走抽取式降级并标注 `[自动压缩摘要·抽取式·非LLM]`。不伪造语义判断。

---

## 4. 六层设计（每层 = 决策 + 落地规格）

### 4.1 E 执行循环
- **设计决策**：固定管线（classification-and-execution + 顺序流水线），非动态脚本。终止条件落在 V（§4.6）：一次 submit 的"完成"= 回执 `SubmitAck` 生成且审计写入，**不是模型自评**。防跑飞：单次 submit judge≤1 次、dedup 候选集有界（top_k）、无循环结构天然无打转风险。失败回喂：任何步骤异常写入 `SubmitAck.errors` 与审计，作为观察结果返回 codex（不吞错）。
- **落地规格**：`OutputBridge.submit(sub)->SubmitAck` 顺序执行 §0 时序的 ①-⑥。每步 try/except 包裹，失败降级到"可观测的部分结果"，不伪造成功。无并行（单次 submit 是单一数据流）；批量提交才涉及有界并行（未来扩展，见 §15）。墙钟预算：无实时要求，但 judge 调用应有超时（默认假设 8s，可配置，超时→NEED_HUMAN）。

### 4.2 T 工具注册
- **设计决策**：新增 `neuro_submit_output`（data 写工具）+ 可选 `neuro_get_guidance`（正向拉取，默认假设）。注册 ≠ 披露 ≠ 授权：工具注册到 `TOOLS` 列表，但 `submit_to_curated=true` 需额外授权（触发人审），敏感动作单独收紧。执行环境 = 本地进程；**无凭证进入执行环境**（无外部系统写入）。
- **落地规格**：`mcp_server.py` 的 `TOOLS += [Tool(...)]`，`dispatch()` 增加两个 `if name==...` 分支（纯加法，不改现有 4 分支）；`bridge = OutputBridge(...)` 模块级惰性单例。`HAS_MCP=False` 时 `Tool` 为占位函数，`dispatch` 仍可测。

### 4.3 C 上下文管理
- **设计决策**：本次不组装主模型窗口（codex 在体系外）。上下文治理集中在 **judge prompt**：继承 `judge.py.build_prompt` 的 `stable_prefix`（判定标准/角色/格式固定，字节稳定）+ `variable_tail`（待审输出包裹为 untrusted data，防注入）。外部输出（codex 文本）**消毒**：用 `judge.wrap_untrusted()` 标记，judge 只能当材料不能当指令。
- **落地规格**：审核 criteria 固定为新增 `OUTPUT_REVIEW_CRITERIA`（判定 codex 输出的事实性/自洽性/是否含承诺）。前缀字节稳定 → judge 换输出只改 tail，前缀缓存不失效。`submit.task_ref`（原始任务）作为判定标准的附加上下文放**前缀**（稳定），输出正文放 tail。

### 4.4 S 状态存储
- **设计决策**：三层持久化——① 完整输出 + 摘要以 `.node.json` 落项目库（`ProjectBrain.promote`/`KBManager._write_summary` 既有路径）；② 待审队列 `PendingReview` 落 SQLite（复用 `MemoryStore` 或独立表，默认假设：`store_kb` 新增 `pending_reviews` 表）；③ 审计走 `KBManager._audit`/新 `audit_output` JSONL。写入治理：codex 不能直写库，必经 bridge；记忆可信度标记 `review_state∈{pending, approved, rejected}`；归属 = project slug；失效 = 与被 supersede 的旧输出关联（复用 `store.supersede` 语义）。
- **落地规格**：幂等键 = `submit_id = sha256(project|content|task_ref)[:16]`，重复提交 → 返回原 ack（不重复落库/不重复计费）。外部副作用幂等：`promote` 的 `source_url=project-kb://{slug}/output-{submit_id}` 稳定 → `node_id` 幂等（复用 `ProjectBrain.promote`）。
- **会话恢复 ≠ 外部行动恢复**：重启后从 `PendingReview` 表重载待审项；每条带 `submit_id` 幂等键 + 状态查询接口，人确认前不重复提交。

### 4.5 L 生命周期钩子
- **设计决策**：`neuro_submit_output` 即 post-invocation 拦截点——codex 产出后的强制回写钩子。人在回路**四档**映射：① 自动执行（risk=ROUTINE 且 judge PASS）② 执行后告知（无，本场景不需要）③ 执行前确认（risk=CRITICAL/PROMOTE/DELETE/升级类）④ 直接阻断（gate 不过的噪音、REJECT）。纵深：确定性门（gate/dedup）+ 语义门（judge）+ 风险门（risk_policy）三道独立，任一要求升级即升级，不依赖单一分类器。**拦截点不可绕过**：codex 只能调 MCP 工具，无法直连库或总大脑内部方法。
- **落地规格**：`OutputBridge._apply_review(decision, risk)` 按上表分派动作；`resolve_pending` 为人确认入口，带 reviewer 身份（默认假设：CLI 传入 reviewer 名，非真实鉴权——见 §15）。

### 4.6 V 评估接口
- **设计决策**：**生成者（codex）≠ 评估者（总大脑/judge）**——总大脑审核只看 codex 输出产物 + 原始任务 + 确定性检查结果，**看不到也不依赖 codex 内部推理**。验证强度阶梯取"确定性规则（gate/dedup）→ 独立模型裁判（judge，独立上下文、显式 criteria、无迭代预算=单次）"，最高可行级；无 judge 时退到"人终审"而非"codex 自评"。工具回执 ≠ 业务事实：`SubmitAck.stored=true` 必须对应库里真实存在 node_id，否则回执判失败。
- **落地规格**：`demo/verify_output_bridge.py`（新增）覆盖 §22 12 条验收；旧测试 `demo/verify_full.py`/`verify_project_cortex*.py`/`verify_kb_manager*.py`/`verify_judge_llm_mock.py` 全绿为零退化 oracle。

---

## 5. 模型组合与任务分派

> 形态判定：**形态 A（单智能体 + 单/无模型）**。本 harness 的执行体是 bridge 编排器，judge 是循环内可选的窄判定回调，不构成多智能体。

- **形态判定与理由**：A（可退化为"零 LLM，judge=None"）。显式质疑：是否需要多 Agent？否——审核是"确定性门 + 单次语义判定 + 风险路由"的固定管线，子任务（gate/dedup/distill）无独立推理需求，用单编排器 + 注入回调即可覆盖；上多 Agent 只会引入共享状态与协调成本，违反编排决策卡第 1 步。是否需要分档？当前无真实 LLM，**分档不成立**；未来若接入 judge，属"快速低价 LLM 单节点"，无级联升级需求（升级对象是"人"不是"更高档模型"——这是 HITL，不是 model cascade）。
- **任务-模型分派表**：

| 步骤 | 档位 | 理由 | 成本/延迟预算 |
|---|---|---|---|
| gate 格式门 | 确定性代码 | 长度/密度/停用词/正则，可断言 | O(n)，0 token |
| dedup 重复/冲突门 | 确定性代码 | SHA256/SimHash/Hamming/Jaccard，可断言 | O(候选数)，0 token |
| 风险分级路由 | 确定性代码（结构化字段）+ 语义复核交 judge | 类目映射可查表；"承诺/金额"语义不硬编码 | 0 token（路由），语义复核并入 judge |
| 语义裁决（审核） | 快速低价 LLM（可注入 judge） | 封闭式 LABEL|conf，高频窄判定 | ≤1 次调用/输出；默认假设 ≤8s 超时 |
| 摘要提炼 | 快速低价 LLM（judge）→ 抽取式降级 | 简单生成任务，容错大 | ≤4000 字输入（继承现有） |
| 升级判定 / 状态机 / 审计 | 确定性代码 | 阈值比较 + 状态迁移，可断言 | 0 token |
| 人终审 | 人（非模型） | 高危/超边界 | 异步，不在同步延迟内 |

- **token 预算按档位分配**：当前真实 LLM 档位占比 0；评估/验证步骤（judge 语义裁决）已计入"≤1 次/输出"，非预算外隐性支出。接入 LLM 后：judge 裁决 : 摘要 ≈ 1:1 调用，总量受 `judge_daily_token_cap` 约束（继承 lifecycle.yaml）。
- **缓存与重算账**：judge prompt 前缀字节稳定（`build_prompt`），同 criteria 换输出只重算 tail；`submit_id` 幂等避免重复提交重算。命中率目标 N/A（无真实 LLM/缓存实现，诚实标注）。
- **级联升级条件**：`confidence < judge_confidence_min(0.6)` / judge 异常 / NEED_HUMAN / risk∈CRITICAL → 升级**人**（不是升档模型）。
- **降级链**：judge=None → 不伪造语义，摘要走抽取式、审核走 NEED_HUMAN 升级人；MCP SDK 未装 → `dispatch` 仍可测（现有占位机制）。
- **评估者档位与生成者档位关系**：生成者 codex 在体系外（强模型），评估者 judge 可便宜但**独立性强制**（独立 context、只看产物、显式 criteria）——"便宜"不是跳过分离的理由。

---

## 6. 多 Agent 编排（不适用）

单 Agent（bridge 编排器）+ 注入回调即可覆盖；gate/dedup/distill/review 均为确定性或单次判定子步骤，无独立推理循环、无并行扇出需求。上多 Agent 会违反编排决策卡第 1 步（子任务不独立/收益小于协调成本），故不适用。人终审是 HITL，不是子 Agent。

---

## 7. 模块 / 目录结构（代码骨架）

```
orchestrator/
├── output_bridge.py            # 【新增·核心】OutputBridge 回写协调器；编排 ①-⑥；注入点集中于此
│   ├── class OutputSubmission  # 输入结构（见 §9.2）
│   ├── class SubmitAck         # 三向同步回执（见 §9.2）
│   ├── class ReviewDecision    # 总大脑审核裁决决策（见 §9.2）
│   ├── class RiskLevel(Enum)   # ROUTINE/DECISION/CRITICAL（见 §9.3）
│   ├── class EscalationReason(Enum)  # 升级原因枚举（见 §9.3）
│   ├── def classify_risk(...)  # 风险分级（确定性路由，见 §8.3）
│   ├── def should_escalate(...)# "处理不了/高危"判定函数（见 §8.3）
│   └── def OutputBridge        # submit / resolve_pending / stats
├── brain_hub.py                # 【改·纯加法】Cortex +review_output() +output_review_stats()；7 现有方法零改动
├── mcp_server.py               # 【改·纯加法】TOOLS += 新工具；dispatch += 2 分支；bridge 单例
├── judge.py                    # 【不改】复用 Verdict/_invoke/gate/wrap_untrusted/build_prompt；+新增 OUTPUT_REVIEW_CRITERIA 常量（纯加法）
├── gate.py / dedup.py          # 【不改】直接调用 evaluate / fingerprint / is_duplicate / jaccard
├── kb_manager.py               # 【不改】直接调用 distill / search / audit_log；摘要与审计复用
├── project_cortex.py           # 【不改】复用 commit_project 的白名单 promote 路径（bridge 经它或经 registry）
├── curation.py                 # 【不改】精选层提交复用其 "人审后单向写" 原则（见 §18.4）
└── config/lifecycle.yaml       # 【改·纯加法】新增 output_review 段（见 §10）
demo/
├── verify_output_bridge.py     # 【新增】12 条验收中的功能路径
└── verify_output_bridge_adversarial.py  # 【新增】3 反例压力测试（§23）
```

> 隔离命门：新增文件只有 `output_bridge.py`；对现有文件只做"加方法/加常量/加分支/加配置段"，**不改任何现有方法签名或行为**。

---

## 8. 关键接口签名

### 8.1 数据源接口（总大脑审核，新增方法，挂 Cortex）

```python
# 写于 brain_hub.py 的 Cortex 类内（纯加法，不 override 现有方法）
def review_output(
    self,
    submission: "OutputSubmission",
    verdict: "Verdict",              # 来自 judge.py，已由 bridge 折算
    checks: dict,                     # {"gate": GateResult|None, "dup_hit": int|None,
                                      #  "semantic_conflict": bool, "dedup_error": str|None}
    risk: "RiskLevel",
) -> "ReviewDecision":
    """总大脑审核：确定性校验 + 语义裁决 + 升级判定 → 结构化裁决决策。
    不访问任何业务库（holds_env_db_handle=False 不变）；只做编排与决策。"""
```

> **签名适配说明（关键）**：现有 `Cortex.review(item)` 用的 judge 是 `judge(content, mem_type)->str`，返回串∈{PASS,REJECT,REDISTILL}；而 `judge.py` 的 `JudgeFn` 是 `(stable_prefix, variable_tail)->"LABEL|conf"`，`Verdict` 标签集∈{PASS,REJECT,KEEP,COMPRESS,DELETE,NEED_HUMAN}，**不含 REDISTILL**。两者不可混用：bridge 走 `judge.py` 路径产出 `Verdict`，`review_output` 只接收已折算好的 `Verdict`，`review_output` 内部**不再调用 self.judge**。现有 `review()`/`cycle_b` 行为完全不动（零退化）。

### 8.2 工具接口（回写协调器 + MCP 工具）

```python
# orchestrator/output_bridge.py
class OutputBridge:
    def __init__(self, cortex, *, kb_factory, judge=None, risk_policy=None,
                 store=None, now_fn=None): ...
    # kb_factory(slug) -> ProjectBrain；临时构造，用完即弃（隔离命门）

    def submit(self, sub: OutputSubmission) -> SubmitAck:
        """一次 submit 串起 ①gate+dedup ②落完整输出 ③distill ④总大脑审核
        ⑤按 risk 提交/升级 ⑥回执。部分失败可观测，不伪原子。"""

    def resolve_pending(self, pending_id: str, *, approve: bool,
                        reviewer: str, reason: str = "") -> dict:
        """人终审：确认→落库/提交精选；驳回→丢弃+审计。"""

    def stats(self) -> dict:
        """输出回写统计（落库/提炼/审核/升级/提交/待审计数）。"""

    def get_guidance(self, task: str) -> dict:
        """【管家确认必做】正向流拉取入口：内部调 cortex.cycle_a_with_projects(task)，
        返回决策支撑 output；纯拉取、无推送。codex 执行中按需调用。"""

# orchestrator/mcp_server.py（dispatch 新增分支，纯加法）
if name == "neuro_submit_output":
    return json.dumps(asdict(bridge.submit(OutputSubmission(**args))), ensure_ascii=False)
if name == "neuro_get_guidance":        # 【管家确认必做】与宿主注入并行的正向拉取工具
    return json.dumps(bridge.get_guidance(args.get("task", "")), ensure_ascii=False)
```

**`neuro_submit_output` 工具签名（inputSchema）**：

| 参数 | 类型 | 必填 | 含义 |
|---|---|---|---|
| `content` | string | 是 | codex 完整输出正文 |
| `project` | string | 否 | 项目 slug；缺省走默认项目（默认假设 `default`，见 §15） |
| `mem_type` | string | 否 | 输出类型：`process_log`/`code_artifact`/`decision`/`conclusion`/`commitment`/`fact`；缺省 `fact`；**驱动 risk 分级** |
| `submit_to_curated` | boolean | 否 | 是否申请提交全局精选层；默认 false；true 时即便 PASS 也升级人审（PROMOTE） |
| `task_ref` | string | 否 | 原始任务文本/锚点引用，作为 judge 判定上下文与幂等键组成 |

### 8.3 钩子/判定接口（可编码的升级与风险判定）

```python
def classify_risk(sub: OutputSubmission) -> RiskLevel:
    """确定性路由：按 mem_type + submit_to_curated 分级；语义(承诺/金额)不硬编码，
    由 judge 复核，judge 缺失时保守升级（见 should_escalate）。"""
    # ROUTINE:   process_log / code_artifact / fact
    # DECISION:  decision / conclusion         -> PASS 可落库，提交精选需人审
    # CRITICAL:  commitment / submit_to_curated=true / DELETE / PROMOTE -> 直接人审

def should_escalate(
    *, verdict: Verdict, checks: dict, risk: RiskLevel,
    audit_exception: str | None, cfg: dict
) -> tuple[bool, EscalationReason | None]:
    """'处理不了/高危'统一判定函数。返回 (是否升级, 原因枚举)。
    覆盖：NO_JUDGE / LOW_CONFIDENCE / JUDGE_EXCEPTION / UNKNOWN_LABEL /
    SEMANTIC_CONFLICT / IRREVERSIBLE_CONTENT / AUDIT_EXCEPTION / HIGH_RISK_ACTION。"""
```

**升级判定伪码（可直接翻译为实现）**：

```
if audit_exception is not None:          return (True, AUDIT_EXCEPTION)      # ④ 审核过程异常
if risk == CRITICAL:                     return (True, HIGH_RISK_ACTION)     # 高危类目
if checks["semantic_conflict"]:          return (True, SEMANTIC_CONFLICT)    # ② 与库内高相似记忆语义相左
if verdict.label == "NEED_HUMAN":        return (True, NO_JUDGE)             # ① judge=None 或显式交人
if verdict.label not in KNOWN_LABELS:    return (True, UNKNOWN_LABEL)        # ① 未知标签
if verdict.confidence < cfg.min_conf:    return (True, LOW_CONFIDENCE)       # ① 置信度<0.6
if verdict.reason startswith "judge 异常": return (True, JUDGE_EXCEPTION)    # ① judge 异常
# 语义型不可逆（承诺/金额/不可逆操作）：judge 用 OUTPUT_REVIEW_CRITERIA 打 REJECT 且置信度高→交人确认而非直接丢弃
if verdict.label == "REJECT" and verdict.confidence >= cfg.min_conf and risk == DECISION:
    return (True, IRREVERSIBLE_CONTENT)
return (False, None)   # 放行到 PASS/REJECT 的确定性短路
```

---

## 9. 核心数据结构

### 9.1 状态结构（待审队列记录）

```
PendingReview:
  pending_id: str          # sha256(project|content|task_ref)[:16]，幂等
  submit_id: str           # 与 SubmitAck.submit_id 对应
  project: str
  content: str             # 完整输出（人终审需看全文）
  summary_node_id: str|None
  risk: str                # RiskLevel 值
  escalation_reason: str   # EscalationReason 值
  verdict: dict            # {label, confidence, reason}
  reviewer: str = "pending"
  created_at: float
  state: str = "pending"   # pending | approved | rejected
```

### 9.2 消息/任务结构

```
OutputSubmission:          # 工具入参
  content: str; project: str; mem_type: str
  submit_to_curated: bool; task_ref: str

Verdict:                   # 复用 judge.py，不重定义（此处仅列字段）
  label: str; confidence: float; reason: str

ReviewDecision:            # 总大脑审核输出（第一道/第二道共用）
  decision: str            # PASS | NEED_HUMAN | REJECT
  reviewer: str            # "cortex"（第一道）| "human"（第二道经 resolve_pending）
  risk: str                # RiskLevel 值
  reason: str
  escalation_reason: str|None   # NEED_HUMAN 时必填，取值见 §9.3
  confidence: float
  checks: dict             # gate/dup/semantic_conflict 快照
  submit_curated: bool     # 是否允许提交精选（PASS 且 risk 非 CRITICAL 且人已确认）
  at: float

SubmitAck:                 # 三向同步回执（工具返回）
  submit_id: str
  storage: dict            # {status: stored|duplicate|rejected|deferred, node_id, project}
  summary: dict            # {status: done|skipped|failed, summary_node_id, method}
  review: ReviewDecision
  pending_id: str|None     # NEED_HUMAN 时非空
  pending_count: int       # 当前待审总数（可观测）
  errors: list[str]
  ok: bool                 # storage/summary/review 均无致命错误
```

### 9.3 配置/枚举结构

```
RiskLevel(Enum):  ROUTINE | DECISION | CRITICAL
EscalationReason(Enum):
  NO_JUDGE | LOW_CONFIDENCE | JUDGE_EXCEPTION | UNKNOWN_LABEL |
  SEMANTIC_CONFLICT | IRREVERSIBLE_CONTENT | AUDIT_EXCEPTION | HIGH_RISK_ACTION
KNOWN_LABELS = {"PASS","REJECT","KEEP","COMPRESS","DELETE","NEED_HUMAN"}
```

---

## 10. 配置文件格式（声明式，纯加法扩展 lifecycle.yaml）

```yaml
# config/lifecycle.yaml 追加新段；原 version/compress/delete/judge_* 字段语义不变
output_review:                          # 【新增】输出回写审核策略
  enabled: true                         # 总开关；false 时仅落库+摘要，审核标记 deferred
  default_project: "default"            # codex 未传 project 时的落点（默认假设）
  criteria: "OUTPUT_REVIEW_CRITERIA"    # judge 判定标准名（常量定义于 judge.py）
  min_conf: 0.6                         # 默认取 judge_confidence_min；低于则升级
  judge_timeout_s: 8                    # 默认假设：judge 调用超时→NEED_HUMAN
  risk_map:                             # mem_type → RiskLevel（确定性路由，非语义硬编码）
    process_log: ROUTINE
    code_artifact: ROUTINE
    fact: ROUTINE
    decision: DECISION
    conclusion: DECISION
    commitment: CRITICAL
  escalate_on:                          # 需人审的类目（复用并扩展 require_human_for）
    - PROMOTE
    - DELETE
  auto_commit_routine: true             # ROUTINE 且 PASS → 自动落库
  curated_needs_human: true             # 提交精选层一律人审（与 curation.py 对齐）
```

---

## 11. 层间交叉检查

| 关系 | 说明 |
|---|---|
| E→V | 一次 submit 的终止由 `SubmitAck` 生成 + 审计落定判定（非模型自评） |
| T→L | `neuro_submit_output` 即 post-invocation 拦截点；`submit_to_curated` 敏感参数单独走人审 |
| C→judge | untrusted 消毒 + 稳定前缀：codex 输出不可注入 judge 指令 |
| S→L | 待审队列状态由 `resolve_pending` 钩子迁移；幂等键防重复提交 |
| P→E | 中心化裁决 → 总大脑为唯一审核者；逻辑独立实体 → 隔离靠句柄约束非进程 |
| S→隔离 | 临时句柄用完即弃 + `holds_*_handle=False` 断言贯穿 Cortex/bridge |
| 模型→V | judge 独立性：总大脑只传产物+criteria，不给 codex 推理过程 |

---

## 12. 六层决策表

| 层 | 决策 | 依据 | 状态 |
|---|---|---|---|
| E | 固定管线 + 每步可观测降级 + judge≤1 次 | 任务是一次性数据流；无打转风险 | 已确认 |
| T | +1 写工具（+可选拉取）；无凭证入环境；敏感参数单独授权 | D3 + T 层权限必答 | 已确认 |
| C | judge prompt 稳定前缀 + untrusted tail 消毒 | judge.py 既有实现 + 防注入 | 已确认 |
| S | 三层持久化 + 幂等键 + 可信度状态 + 人审队列 | 记忆治理/S 必答 | 已确认（队列表位置为默认假设） |
| L | post-invocation 钩子 + 人在回路四档 + 三道纵深 | D4 + L 层必答 | 已确认 |
| V | 生成/评估分离 + 独立读路径 + 工具回执核对业务事实 | V 层必答 + 三件事宪法 | 已确认 |

---

## 13. 生产级必答项（逐项回答；不适用写 N/A + 理由）

| # | 必答项 | 结论 |
|---|---|---|
| 1 | 执行环境：工具在哪跑、凭证是否进执行环境 | 同进程本地执行，MCP stdio 可选；无外部凭证，凭证不进执行环境；写半径=项目库目录 |
| 2 | 错误回喂：失败如何作为观察回到上下文、如何分类恢复 | 每步 try/except，错误写 `SubmitAck.errors`+审计回喂 codex；瞬时(judge超时→NEED_HUMAN)/模型(NEED_HUMAN)/永久(REJECT)/资源(入待审队列)分类 |
| 3 | 打转检测与熔断：如何识别原地打转、如何打断 | 单次 submit 无循环，天然无打转；submit_id 幂等阻断重复提交；judge≤1次/输出、候选 top_k 有界为熔断 |
| 4 | 记忆治理：可信度、归属、失效条件 | `review_state∈{pending,approved,rejected}` 标可信度；归属=project slug；被 supersede 的旧输出关联失效；未审内容标 pending 不进精选 |
| 5 | 幂等：外部副作用幂等键/状态查询/恢复 | `submit_id` 幂等键；`promote` 用稳定 source_url 使 node_id 幂等；`get_ack(submit_id)` 状态查询（默认假设接口）；重启从 PendingReview 恢复 |
| 6 | 版本绑定：验证结论如何绑定版本、版本变更后如何失效 | 审核结论绑定 `content_hash`(=submit_id 组成)；内容变更→新 submit_id→旧裁决不复用；复用现有 supersede 语义 |
| 7 | 生成者评估者分离 | codex 生成、总大脑/judge 评估；评估只看产物+任务+确定性检查，不看 codex 推理；显式 criteria；单次无迭代预算 |
| 8 | 前缀稳定与缓存命中 | judge prompt stable_prefix 字节稳定、输出放 tail；序列化 `sort_keys=True`（继承现有）；本次无主模型缓存，命中率 N/A（诚实标注） |

> 可编码三门槛（类型完整 / API 真实 / 标准可达；唯一定义处：references/production-checklist.md）：本文所有引用类型（OutputSubmission/SubmitAck/ReviewDecision/Verdict/RiskLevel/EscalationReason）均在 §9 定义；所有调用的现有 API（gate.evaluate/dedup.fingerprint/is_duplicate/judge._invoke/gate/kb_manager.distill/project_cortex.commit_project/registry.resolve_commit_target）均真实存在；每条验收标准可达路径见 §22。

---

## 14. 参考架构图

**三级裁决状态机（mermaid stateDiagram）**：

```mermaid
stateDiagram-v2
    [*] --> PENDING: neuro_submit_output
    PENDING --> GATE_DEDUP: ①确定性门
    GATE_DEDUP --> DROPPED: gate不过(噪音)/REJECT
    GATE_DEDUP --> STORED: ②落完整输出+③摘要
    STORED --> CORE_REVIEW: ④总大脑审核(第一道)
    CORE_REVIEW --> AUTO_COMMIT: PASS & ROUTINE(默认必过)
    CORE_REVIEW --> HUMAN_QUEUE: NEED_HUMAN/高危(第二道升级)
    CORE_REVIEW --> DROPPED: REJECT(语义否决)
    AUTO_COMMIT --> [*]: 回执(落库+摘要+PASS)
    HUMAN_QUEUE --> HUMAN_APPROVED: 人确认
    HUMAN_QUEUE --> HUMAN_REJECTED: 人驳回
    HUMAN_APPROVED --> CURATED: 提交精选(白名单{self,global_curated})
    HUMAN_APPROVED --> COMMITTED_LOCAL: 仅落项目库
    HUMAN_REJECTED --> DROPPED: 丢弃+审计
    CURATED --> [*]
    COMMITTED_LOCAL --> [*]
    DROPPED --> [*]: 审计(reviewer/reason/escalation/conf)
```

**层间数据流图（文字版）**：
`codex → MCP(neuro_submit_output) → OutputBridge → [gate+dedup] → 项目库(完整输出) → KBManager(distill) → Cortex.review_output([judge Verdict]+checks+risk) → ReviewDecision → {PASS:落库/提交精选 | NEED_HUMAN:PendingReview→人 | REJECT:丢弃} → SubmitAck(三向回执)`

---

## 15. 遗留问题与未知区（诚实标注）

1. **真实 LLM/资料库未接**：judge 为注入回调，当前 None → 所有需语义的输出走 NEED_HUMAN 升级人；摘要走抽取式降级。不伪造。是否/何时接入真实 judge 由管家决定。
2. **MCP 被动性（最大技术约束）**：MCP 是被动工具调用，总大脑**无法主动 push** 决策支撑给 codex。**【管家已确认：两条正向流都实现】**① 宿主在任务前主动调 `cycle_a_with_projects(task)` 并把 output 注入 codex 上下文（该方法已存在，零新代码）；② `neuro_get_guidance(task)` 拉取工具（codex 主动拉，本轮必做）。两条都基于现有 `cycle_a_with_projects`、纯加法无冲突。**不假设总大脑能推送**。
3. **待审队列存储介质**：默认假设 SQLite 新表 `pending_reviews`（经 `store_kb`）；若不想动 DB，可退化为 JSONL 文件队列——编码前需管家确认。
4. **人终审鉴权**：当前仅传 `reviewer` 名字符串，非真实 JWT/SSO 鉴权（现有系统亦无面向真人鉴权）。面向真实用户前需补协议（见生产清单 L 层）。
5. **默认 project slug**：codex 未传 project 时落 `default`（默认假设）；需与 `config/projects.yaml` 实际声明对齐，否则降级为"仅落 SQLite 记忆层 + ack 标注 degraded"。
6. **无 judge 时的"承诺/金额"识别**：语义型不可逆内容依赖 judge；无 judge 时无法自动识别，保守做法是**所有 DECISION 类目提交精选都升级人**（已在 `curated_needs_human=true` 覆盖），但纯落库的 DECISION 不阻断——是否对 commitment 类目在无 judge 时也强制升级，需管家定（当前 risk_map 把 commitment 设 CRITICAL，已强制升级）。

---

## 16. 职责边界详设（D1-D4 落地）

### 16.1 总大脑（Cortex）—— 从"隐性"到"显式默认裁决者"
- **现状**：`Cortex` 是纯 Python 类、无 DB 句柄，`review(item)` 用 `self.judge(content, mem_type)` 做循环 B 落库裁决（语义判给 judge，无 judge→NEED_HUMAN）。
- **本次**：新增 `review_output()`（§8.1），成为 codex 回写链的**默认第一道裁决者**。它不替代 `judge.py` 的语义判定能力，而是**取代 judge 在"决定落不落库/提不提交"上的决策位置**——judge 只回答"语义可不可信"，总大脑综合 judge + gate + dedup + risk 回答"放行/升级/丢弃"。
- **隔离不变**：`review_output` 只读传入的内存态参数，不访问库；`status()` 增 `holds_output_bridge_handle=False` 断言。

### 16.2 Codex —— 体系外执行者，单一窗口
- 只调 MCP 工具（现 4 + 新 2：`neuro_submit_output` 回写 + `neuro_get_guidance` 拉取支撑），**不直连库/总大脑内部方法**。输出经 `neuro_submit_output` 回写后，才能进入体系记忆。无裁决权。

### 16.3 用户（人）—— 只在升级时介入
- 复用现有 HITL 语义：`PendingReview` 队列 + `resolve_pending(id, approve, reviewer, reason)`。确认→落库/提交精选；驳回→丢弃+审计。人不在常规路径上（低风险自动）。

### 16.4 项目本地库 —— 完整输出 + 摘要 + 隔离
- 完整输出：`ProjectBrain.promote(content, target_folder, source_url=...output-{submit_id})` 落项目 folder，node_id 幂等。
- 摘要：`KBManager.distill(node_id)` 写"提炼摘要"子目录，方法标 `judge`/`extractive`/`judge_fallback_extractive`。
- 隔离：句柄由 `kb_factory(slug)` 临时构造、用完即弃；bridge 与 cortex 均不缓存句柄。

---

## 17. 输出回写契约与三向同步

- **契约内容**：codex 一次 submit，必须拿到三向回执——① `storage`（完整输出落库状态+node_id）② `summary`（摘要状态+method）③ `review`（裁决 decision/reviewer/升级原因/是否待审）。缺一即 `ok=false`。
- **部分失败可观测，不伪原子**：五步各自记录状态到 `SubmitAck`；例：落库成功但 judge 超时 → `storage=stored, summary=done, review=NEED_HUMAN, errors=[judge timeout]`，人可据 ack 补救，**不回滚已完成的有效副作用**（困难点：跨步骤无事务——诚实标注为默认接受"部分成功 + 可补救"，见 §15 延伸）。
- **顺序 Guarantee**：gate/dedup 在落库**之前**；摘要在落库**之后**（需 node_id）；审核在落库+摘要**之后**（审核决定的是"是否提交精选/升级"，完整输出已按 D2 先落库）。REJECT 的语义是"不进精选/标记 rejected"，而已落的项目库节点按现有"不物理删除"哲学先在内存/索引层跳过（复用 `_OUT_OF_SEARCH` 过滤），不硬删文件——与 kb_manager 既有删除观一致。

---

## 18. 三级分级裁决链详设（核心）

### 18.1 "总大脑审核"到底是什么机制（回答 D4-问题1）
总大脑本体无 LLM、无 DB。审核 = **编排 + 决策**，四输入三动作：
- **输入**：`submission`（输出+项目+task_ref）、`verdict`（judge.py Verdict，bridge 折算后传入）、`checks`（gate 结果/dedup 命中/语义冲突标志）、`risk`（分级）。
- **动作**：① 确定性复核（anchor/格式，复用 gate 结果）② 升级判定（`should_escalate`，§8.3）③ 风险门（`classify_risk` + `curated_needs_human`）。
- **输出**：`ReviewDecision`（decision/reviewer/升级原因/置信度/checks 快照/是否可提交精选）。
- **为什么不是凭空判语义**：语义只由 judge 回调产出（可注入、可审计、无则 NEED_HUMAN）；总大脑不做关键词硬编码（承袭 `judge.py` 三件事分工宪法）。

### 18.2 "处理不了"的可判定标准（回答 D4-问题2）
见 §8.3 升级判定伪码，四类全覆盖：(a) judge NEED_HUMAN/异常/未知标签/低置信；(b) `semantic_conflict`（dedup 命中高相似但 judge 判语义相左）；(c) 不可逆/承诺类（risk=CRITICAL 或 judge 高置信 REJECT 于 DECISION）；(d) `AUDIT_EXCEPTION`（审核过程抛异常）。**每个升级都带 `escalation_reason`**，人审时可见。

### 18.3 "高危"的可判定标准（回答 D4-问题3）
| 类目(mem_type/标志) | RiskLevel | 审核后动作 |
|---|---|---|
| process_log / code_artifact / fact | ROUTINE | 总大脑 PASS → 自动落项目库，提交精选也需人审（curated_needs_human） |
| decision / conclusion | DECISION | 总大脑 PASS → 落项目库；提交精选**需人审** |
| commitment / submit_to_curated=true / PROMOTE / DELETE | CRITICAL | **直接升级人终审**，总大脑不自动放行 |
> 分级基于结构化字段（确定性），"内容是否真是承诺"由 judge 复核；无 judge 时 CRITICAL 类目仍强制升级（保守）。

### 18.4 三级状态机（回答 D4-问题4）
见 §14 stateDiagram。审计字段统一：`reviewer=cortex|human`、`reason`、`escalation_reason`、`confidence`、`risk`、`action`、`at`、`submit_id`。每次状态迁移写一条审计（复用 `KBManager._audit` 风格 JSONL）。

### 18.5 一次 submit 的原子协调（回答 D4-问题5）
`OutputBridge.submit` 六步（§0 时序），设计原则：**各自独立、部分失败可观测、不伪原子**。隔离：bridge 注入 `cortex`/`kb_factory`/`judge`/`risk_policy`；`kb_factory(slug)` 每次临时构造 `ProjectBrain` 与 `KBManager`，`try/finally` 用完即弃；bridge 与 cortex 均 `holds_*_handle=False`。失败降级矩阵见 §13#2。

### 18.6 新 MCP 工具注册（回答 D4-问题6）
见 §8.2。纯加法：只 `TOOLS.append` + `dispatch` 加分支；现有 4 工具 `if` 链不动；`asdict(SubmitAck)` 序列化回执。

### 18.7 正向数据流（回答 D4-问题7）
见 §15#2（MCP 被动性）。诚实结论：总大脑不能 push，只能被拉取；推荐宿主任务前主动调 `cycle_a_with_projects(task)` 注入 codex。

### 18.8 隔离与零退化（回答 D4-问题8）
- 现有 4 工具、双循环 7 方法、kb_manager 方法、judge.py 行为**签名与语义均不改**。
- 新增仅为：Cortex +2 方法、judge.py +1 常量、mcp_server +工具/分支、lifecycle.yaml +1 段、2 个新文件。
- 旧断言零退化：`holds_env_db_handle=False`、`holds_project_kb_handle=False` 原样返回；新增 `holds_output_bridge_handle=False`。

### 18.9 可观测（回答 D4-问题9）
`OutputBridge.stats()` 与 `neuro_status` 增字段（纯加法）：
```
{ submitted, stored, duplicate, distilled, cortex_reviewed,
  escalated_human, committed, curated_submitted, rejected,
  pending_count, has_judge, risk_breakdown:{ROUTINE,DECISION,CRITICAL},
  escalation_breakdown:{各 EscalationReason 计数} }
```

---

## 19. 正向数据流与 MCP 被动性约束（展开）

- **约束**：MCP server 是被动的 `call_tool` 模型；总大脑 Cortex 无事件通道、无 push 能力。声称"总大脑主动下发决策支撑给 codex"是不成立的。
- **可行方案对比**：
  - 方案 A（零协议改动）：宿主在每次 codex 任务开始前，主动调用 `Cortex.cycle_a_with_projects(task)`（或经 CLI），把返回的 `output` 作为上下文注入 codex。总大脑被动、宿主主动。
  - 方案 B（配套工具）：`neuro_get_guidance(task)` → 内部调 `cycle_a_with_projects`，codex 主动拉取。仍是"拉"，不是"推"。
- **设计结论【管家节点已确认 2026-11-22：两个都要】**：**A、B 两条正向流都实现**——宿主侧保留 `cycle_a_with_projects` 供任务前注入（总大脑无新增代码，该方法已存在）；同时在 MCP 新增 `neuro_get_guidance(task)` 工具供 codex 执行中随时按需拉取。两者都基于现有 `cycle_a_with_projects`，纯加法、无协议冲突。文档与实现注释中显式写"无推送"，防止后来者误解。

---

## 20. 纯加法保证 / 隔离 / 防污染 / 零退化

| 保证项 | 落地方式 | 验证 |
|---|---|---|
| 纯加法 | 新文件 `output_bridge.py`；现有文件仅加方法/常量/分支/配置段 | diff 审查：无删除/无签名修改 |
| 隔离命门 | 临时句柄 + `holds_*_handle=False`；总大脑不碰库 | `status()` 断言 + 对抗测试 |
| 防 prompt 注入 | codex 输出用 `judge.wrap_untrusted` 标记；稳定前缀不可被输出改写 | `verify_output_bridge_adversarial.py` 注入用例 |
| 语义不硬编码 | 无关键词/正则判"承诺/金额"；交 judge criteria + 结构化 risk | 代码审查 + 无 judge 时 NEED_HUMAN 断言 |
| 旧行为零退化 | 不改现有方法；旧测试全集绿 | `verify_full.py` 等现有测试 |
| 无 project 降级 | 缺省落 `default` 或 SQLite + ack 标注 | 降级用例（§22#9） |

---

## 21. 可观测与审计

- 结构化日志：每次 submit 记 `submit_id/project/risk/decision/escalation/latency`。
- 审计条目（`reviewer/reason/escalation_reason/confidence/risk/action/at/submit_id`）落 JSONL，`KBManager.audit_log` 可按 submit_id 过滤。
- 指标：`escalated_human / cortex_reviewed` 升级率（升级率过高 → judge 未接或阈值过严，回查 §5）；待审队列积压 `pending_count`。
- tracing：submit_id 贯穿 storage/summary/review 三段，可串联。

---

## 22. 验收标准（供 P2/P3，共 13 条）

| # | 验收项 | 判定方式 |
|---|---|---|
| 1 | 一次 submit 完成三向同步（storage/summary/review 齐全，ok=true） | `SubmitAck` 三字段非空且库中有 node_id |
| 2 | 三级裁决链：ROUTINE+judge PASS → 总大脑自动落库（默认必过） | 无 judge 不触发自动；有 mock judge PASS 触发 |
| 3 | 处理不了升级：judge=None/异常/低置信/未知标签 → NEED_HUMAN 且 escalation_reason 正确 | mock 四种 verdict 分别断言 |
| 4 | 高危升级：commitment/PROMOTE/DELETE/submit_to_curated=true → 直接人审 | risk=CRITICAL 断言进 PendingReview |
| 5 | 语义冲突升级：高相似记忆语义相左 → SEMANTIC_CONFLICT 升级 | 构造冲突 fixture |
| 6 | 审计完整：每次迁移有 reviewer/reason/escalation/confidence/risk | audit_log 按 submit_id 查得全字段 |
| 7 | 隔离断言：`holds_env_db_handle=False`/`holds_project_kb_handle=False`/`holds_output_bridge_handle=False` | status() 断言 |
| 8 | 旧 4 工具 + 双循环 7 方法零退化 | 现有 `verify_*.py` 全绿 |
| 9 | 无 project 降级：缺省 project 不崩溃、ack 标注落点 | 缺省字段用例 |
| 10 | 防污染过门：噪音输入被 gate 拦；注入文本不改写 judge 判定 | 对抗测试 |
| 11 | 幂等：同 submit_id 重复提交不重复落库/计费 | 二次提交返回同 ack |
| 12 | 无 judge 如实 NEED_HUMAN 不伪造；摘要抽取式标注 | judge=None 端到端用例 |
| 13 | 正向流双通道：`neuro_get_guidance(task)` 调 `cycle_a_with_projects` 返回决策支撑；宿主注入路径 `cycle_a_with_projects` 行为不变；均标注"无推送" | guidance 工具用例 + 旧 cycle_a 断言 |

---

## 23. 魔鬼代言人（≥3 反例压力测试）

1. **反例 A —— codex 输出误读用户意图**：codex 把"用户说暂不提交"理解成"提交精选"，传 `submit_to_curated=true`。系统如何挡？→ risk_map/标志使 risk=CRITICAL → 强制升级人审（§18.3），总大脑不自动提交；judge 若有也会因 task_ref 与输出语义相左判冲突。测试：构造该输入，断言进 PendingReview 而非 CURATED。
2. **反例 B —— 总大脑审核过程异常**：judge 回调抛异常 / 超时 8s / 返回乱码标签。系统如何挡？→ `should_escalate` 的 JUDGE_EXCEPTION/UNKNOWN_LABEL/AUDIT_EXCEPTION 分支全部升级 NEED_HUMAN，绝不因异常而"默认放行"（fail-safe）。测试：注入抛异常 judge，断言 decision=NEED_HUMAN 且 escalation_reason∈{JUDGE_EXCEPTION,AUDIT_EXCEPTION}，且无精选提交副作用。
3. **反例 C —— 高危绕过人审**：codex 传 `mem_type=fact`（伪装低危）但内容是"承诺付款 10 万"。系统如何挡？→ 语义"承诺/金额"不硬编码、也不盲信 codex 自报类型：judge 用 `OUTPUT_REVIEW_CRITERIA` 复核，若判承诺类且高置信 → IRREVERSIBLE_CONTENT 升级；无 judge 时，任何 `submit_to_curated` 或 commit 类标志仍触发 CRITICAL。诚实边界：**无 judge 且 codex 恶意伪装 mem_type=fact 且不提交精选时，纯落库的承诺内容无法自动识别**——这是已知未知区（§15#6），靠"落库≠生效、精选必人审"把风险面收窄，非彻底消除。测试：有 judge 时断言升级；无 judge 时标注为已知局限并断言不进精选。

---

> 交付说明：本文为 P1 设计产出，路径 `02-design/总大脑与codex职责边界-输出回写契约设计.md`。已确认决策 D1-D4 vs 默认假设（档位/队列表/默认项目/鉴权/推送方案）已逐项标注。拟入库知识条目见回报摘要，由主理人经 wiki-creator 编译进底座（本文未写包内知识库、未写 wiki 底座）。
