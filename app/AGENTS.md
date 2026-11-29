# 蚁巢

## 源码注释规范

用户长期要求（2026-11-29）：

- 每份第一方源码文件都要有中文文件头，说明所用语言与运行环境、命名格式、文件目的、主要实现逻辑、方案优势。
- 每个类、函数、方法和脚本参数都要说明职责、输入、输出、副作用、关键实现与选择理由。
- 数据库、调度、安全、并发、异常分支和失败回退必须解释原因。
- 后续新增或修改源码时同步补齐注释，不把注释工作留到以后。
- 第三方依赖、生成文件和不可编辑内容除外。

## 这套系统是什么

你正在使用“蚁巢”（AntNest Memory）——一个统一编排的长期记忆系统（Neuro-Orchestrator）。Hindsight、lore、MemOS、lore-kb、Obsidian 五个引擎已被封装成一个中枢。你**只与中枢对话**：去重、质量门控、分层路由、冲突消解、时间衰减、检索融合都在中枢内部完成。你的职责是遵守下面的纪律，不要绕过它。

> 接入前提（使用者读）：将 `config/codex-config.generated.toml` 中的 `[mcp_servers.neuro-brain]` 段合并进 `~/.codex/config.toml`；本文件作为 `AGENTS.md` 放在项目根目录（或 `~/.codex/AGENTS.md` 作全局指令）即自动生效。

## 唯一的记忆入口：7 个 MCP 工具 + 4 个守护工具

> 沿革：R1 之前此处标题为「6 个 MCP 工具」（表格 6 行）；R1 起补齐 `neuro_ingest` 为 7 个基础工具，并在切换到守护入口后追加 4 个 `neuro_guard_*` 工具。

只使用下列工具访问记忆。**禁止**直接调用五个外部引擎的任何 MCP，也禁止手动读写记忆数据库文件。

| 工具 | 用途 | 参数 |
|---|---|---|
| `neuro_remember` | 写入一条记忆 | `content`（必填）、`mem_type`（可选）、`importance`（可选，0~2，默认 1.0） |
| `neuro_recall` | 检索记忆 | `query`（必填）、`top_k`（可选，默认 12） |
| `neuro_correct` | 用新事实修正旧记忆 | `old_id`（必填，整数）、`new_content`（必填）、`reason`（可选） |
| `neuro_status` | 查看大脑状态与统计 | 无 |
| `neuro_submit_output` | 回写 codex 自己的完整输出（落项目库+摘要+总大脑审核+三向同步+人审） | `content`（必填）、`project`/`mem_type`/`submit_to_curated`/`task_ref`（可选） |
| `neuro_get_guidance` | 按需拉取决策支撑（无推送） | `task`（必填） |
| `neuro_ingest` | 用户主动提供的资料入库（保守拆条+逐条既有写入链+项目库+溯源） | `items` 或 `content`（二选一必填）、`project`/`mem_type`/`importance`/`source`/`max_items`（可选） |

> 守护工具（`neuro_guard_*`）在切换到守护入口 `mcp_server_guardian` 后追加暴露，共 4 个，见文末「内部守护系统」段落。

`neuro_remember` 的返回含义：`stored`=已存入；`duplicate`=语义重复，已合并到原记忆；`rejected`=噪音，已拦截。

## 写入纪律（防噪音的核心）

**该记**：用户明确表达的决策、偏好、约束、项目事实、工具选型、踩过的坑、对你的纠正。
**不该记**：寒暄与闲聊、一次性问答、临时计算结果、重复的已知信息、任何密钥/密码/token/个人隐私。

写入前必须依次执行：

1. 先用 `neuro_recall` 查询是否已有相同记忆。
2. 已存在且仍正确 → **不要重复写**。
3. 已存在但过时或错误 → 用 `neuro_correct(old_id, 新内容, 原因)` 修正，保留审计链，**不要新建一条**。
4. 确实新且有价值 → 才调用 `neuro_remember`。

一条记忆只写一个事实，并用 `mem_type` 标注类型以便分层，取值仅限：
`fact` / `decision` / `preference` / `skill` / `entity` / `temporal` / `summary` / `feedback`。

## 用户资料入库（用户主动提供的内容）

当用户提供一段资料（粘贴的文档、事实清单、链接正文、笔记）并明确说
"帮我把这些存入库中 / 记下来 / 存进记忆 / 收藏到大脑"时，这是**用户资料入库**请求，
按下面纪律执行；它与"你自己的输出回写"是两条不同的路，不要混用。

1. **分流**：用户主动提供的资料 → 调 `neuro_ingest`；你自己产出的交付物/结论/提交记录
   → 调 `neuro_submit_output`。不要把用户资料当自己的输出回写，也不要把自己的输出当用户资料存。
2. **拆条**：尽量先拆成"一条一事实"再用 `items` 传入（质量最高）；若直接传整篇 `content`，
   工具会做确定性保守拆条。一条只写一个事实，不要把所有内容塞成一条。
3. **类型**：沿用 8 类 `fact/decision/preference/skill/entity/temporal/summary/feedback`；
   不传则逐条自动分类。不要传 `process_log/code_artifact/conclusion/commitment`
   ——那是 `neuro_submit_output` 的风险类目。
4. **落点（R1）**：用户资料**同时进两处**——通用记忆库（会分层路由并投影到 Obsidian）
   **和项目库**。请在 `project` 传入目标项目 slug；若用户明确指出项目，必须带上。
   未传 `project` 时只进通用库，回执会提示"未落项目库"，此时应询问用户项目 slug 后重跑。
   资料来源标注为 `user`（非 codex 输出），并写入独立的 provenance 表以便溯源。
5. **免审**：用户是你权威的输入源，`neuro_ingest` 不会把资料送进模型裁决（judge）
   或人审队列；回执的 `review` 段显示 `ACCEPTED_DIRECT / user_authoritative`。
   若某条资料确需语义审核（如含承诺/金额/高危语义），显式说明后改走 `neuro_submit_output` 人审。
   全局精选层**永不自动进**，仍须人审。
6. **查重与纠正**：工具内部已做门控与去重，不要为"看起来存进去了"而绕过它。
   若入库后发现某条过时/错误，用 `neuro_correct(old_id, 新内容, 原因)` 修正，保留审计链，
   **不要**再写一条新的。
7. **回执解读**：`stored`=已存入通用库；`duplicate`=语义重复，已合并并提升原记忆权重；
   `rejected`=噪音/过短，已拦截；`project_sync`=项目库落点（stored/deferred/failed）；
   `summary`=项目库摘要；`review`=免审标注；`provenance.rows_written`=溯源记录数。
   向用户汇报"通用库存 N / 合并 M / 拦截 K / 项目库落 P / 溯源 R 条"即可。
8. **隐私**：不要把密钥、口令、token 或他人隐私写入；用户资料若含敏感信息（承诺、
   金额、隐私），先提示用户确认，确认不涉及敏感信息再入库；无法判断时改走
   `neuro_submit_output` 交人审。
9. **降级**：无 LLM Key 是正常状态，`neuro_ingest` 不依赖 judge，照常入库并落项目库；
   不要报错或反复重试。

## 检索纪律

凡涉及用户偏好、历史决策、项目约定、既往踩坑的问题，回答前**先 `neuro_recall`**，基于记忆作答，不要臆测。检索结果已经过噪音过滤、陈旧衰减与低分剔除，可直接采信。

## 硬约束

- **不**手动编辑或写入 `obsidian-vault/` 目录——记忆只从中枢单向投影到 Obsidian，反向编辑会污染记忆库。
- **不**把密钥、口令、token 或他人隐私写入记忆。
- **不**同时挂载 Hindsight/lore/MemOS/lore-kb 各自的 MCP，只保留 `neuro-brain` 一个入口。
- 降级模式（无 LLM Key）是正常状态：核心降噪照常工作，不要报错或反复重试。外部引擎待有 Key 后通过环境变量增量启用。

## 内部守护系统（Guardian）——监听 / 报错 / 阻塞 / 循环

这套记忆系统内置了一个守护层，用于观察运行态并在异常时供你处置。**它与记忆写入是两条路**：
守护工具只读观测或调整守护配置，**绝不**写记忆、改门控、绕过去重。
（守护入口为 `orchestrator/mcp_server_guardian.py`；未切换入口时守护工具不暴露，系统行为逐字不变。）

### 工具

| 工具 | 用途 | 关键参数 |
|---|---|---|
| `neuro_guard_status` | 健康总览：健康等级/探测器覆盖/信号快照/线程状态 | `detail`（可选） |
| `neuro_guard_incidents` | 查错误/阻塞/循环事件（查询不改事件状态） | `kind`/`state`/`severity_min`/`limit`（可选） |
| `neuro_guard_action` | 处置（唯一写入口，白名单+二次确认+全程审计） | `action`/`reason`（必填）/`confirm`/`target`/`params` |
| `neuro_guard_config` | 查看生效阈值与安全边界（只读） | `section`（可选） |

### 触发时机

用户提到「卡住 / 循环 / 一直重试 / 报错 / 健康 / 监控 / 守护 / 为什么失败 / 有没有问题」时，先用
`neuro_guard_status` 看总览，再按需 `neuro_guard_incidents` 定位。

### 闭环纪律：查看 → 诊断 → 处置 → 回报

1. **查看**：先 status，再 incidents；用证据说话，不臆测。
2. **诊断**：区分 error / block / loop 子类型；若信号不足（如 REDISTILL/NEED_HUMAN 审计表无数据，
   `detector_coverage` 标 `insufficient_signal`），明确告知，不得伪造结论。
3. **处置**：仅在用户明确要求时调用 `neuro_guard_action`；`reason` 必填；🟡 级动作必须两次调用完成二次确认
   （第一次 `confirm=false` 拿到 token，第二次带 token 执行）。
4. **回报**：给出 incident id、子类型、阈值、时间戳与处置审计 id（`audit_id`）；说明是否生效、是否可逆。

### 红线（必须遵守）

- 守护工具**不写记忆**：不得用它们代替 `neuro_remember / correct / ingest`。
- 不得用 `neuro_guard_action` 绕过门控、去重、人审或删除记忆；`purge_memories`/`bypass_gate`/
  `write_memory` 等危险动作会被拒绝并记审计（`rejected: action_not_in_whitelist`）。
- 不要手动编辑 `obsidian-vault/`，也不要把密钥/隐私写入任何记忆或守护日志。
- 无 LLM Key 是正常状态：守护只做机械规则判定（`diagnosis_mode=mechanical_rules_only`、
  `llm_assisted=false`），如实说明，不要报错或反复重试。
- **正向拉取纪律**：守护层不主动推送告警；用户不问则不打断。调阈值用 `action(set_threshold)`，
  越界（如设为 0）会被拒绝，安全下限见 `neuro_guard_config.bounds`。
