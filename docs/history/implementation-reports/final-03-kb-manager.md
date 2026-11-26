# 知识库独立管理者 · 交付报告

| 项 | 内容 |
|---|---|
| 交付日期 | 2026-11-22 |
| 用户需求 | 给向量知识库（第 ⑦ 类物理常驻容器）添加独立管理者，也要有精简提炼和过期机制（90 天 / 120 天） |
| 架构口径 | **精简提炼 = 独立功能（自动 + 手动）；90 天 = 纯归档待审（不产摘要）；120 天 = 删除候选** |
| 交付性质 | 纯加法（新增 5 文件 + 2 测试/报告文件；现有 16 老模块 + 全部扩展模块 0 改动） |
| 编排 | 主理人（E/L 层）→ 编码工程师（P2）→ 独立测试工程师（P3，独立于编码者） |
| 返工轮次 | 缺陷返工 1 轮 + 架构返工 1 轮（均为第 1 轮，上限 2 轮） |
| 最终结论 | **交付完成，验证全绿**（自检 30/30、独立对抗 63/63、全套旧脚本零退化） |

---

## 一、问题背景与架构澄清（关键）

用户最初要求"给向量知识库添加独立管理者 + 精简提炼 + 90/120 过期机制"。初版实现把**精简提炼绑定在 90 天压缩流程里**（`compress_once()` 生成摘要）。用户随后纠正：

> "精简提炼是单独的功能，90天120天是长期未访问内容，90天未访问进行压缩归档待审，120天删除"

并在澄清中确认两点：**提炼 = 自动 + 手动都要**；**90 天纯归档不补摘要**（已有摘要则关联引用）。据此做了架构返工，最终三条边界清晰解耦：

| 层 | 归属 | 动作 | 是否产摘要 |
|---|---|---|---|
| **精简提炼** | 独立功能，与 TTL 无关 | 自动（入库/tick 批量）+ 手动（指定节点）随时提炼，摘要入「提炼摘要」区，原节点仍 active | ✅ 产摘要 |
| **90 天** | 长期未访问生命周期 | 压缩归档 + `pending_review` 待审，退出主检索，正文保留 | ❌ 不产摘要（已有则关联引用） |
| **120 天** | 长期未访问生命周期 | 进入删除候选 → 人终审后删除 | ❌ |

---

## 二、交付内容

### 2.1 新增/改造文件（纯加法）

| 文件 | 职责 |
|---|---|
| `orchestrator/kb_manager.py` | 核心 `KnowledgeBaseManager`：独立提炼 + 90 归档 + 120 删除 + 审计 + 可观测 |
| `orchestrator/kb_manager_config.py` | `KBManagerConfig` + `load_config`（新增 `auto_distill_enabled` / `distill_batch_limit`） |
| `config/kb_manager.yaml` | 90/120 参数、提炼配置、删除可恢复、自动调度默认全关 |
| `demo/verify_kb_manager.py` | 编码者自检（30 项） |
| `demo/kb_manager_cli.py` | CLI（`--status / --tick / --distill / --distill-pending / --confirm-delete / --reject / --forever`） |

### 2.2 独立测试文件（2 个）

| 文件 | 职责 |
|---|---|
| `demo/verify_kb_manager_adversarial.py` | 独立对抗测试（63 断言） |
| `04-test/KB独立管理者-独立对抗测试报告.md` | 独立测试报告（含架构变更复测说明） |

### 2.3 更新文档（1 个）

`存储容器分类与内容详解.md` 第 ⑦ 类容器段落新增「知识库独立管理者」小节（含独立提炼 vs TTL 的区分）。

---

## 三、核心设计

### 3.1 精简提炼（独立功能）

- `distill(node_id, *, now=None, force=False)`：对指定节点做摘要提炼，写入「提炼摘要」子目录；原节点记 `summary_node_id` / `distill_method` / `distilled_at`，**state 仍 active、仍在主检索**。`force=False` 幂等跳过，审计 `action=distill`。
- `distill_pending(*, now=None, limit=None)`：批量对"无摘要的 active 节点"提炼，跳过 TTL 豁免与摘要节点（防蒸馏链），`limit` 有界（硬上限 100 防 token 爆炸）。
- 摘要算法：有 judge → 语义摘要（`SUMMARY_STABLE_PREFIX` 字节稳定 + 正文入 untrusted tail 防注入）；无 judge / 误返回标签格式 → 抽取式降级，如实标注 `[自动压缩摘要·抽取式·非LLM]`，绝不伪造 LLM 摘要。
- **自动接线**（CLI `--tick`）：`distill_pending`（受 `auto_distill_enabled` 控制）→ `compress_once` → `expire_once`；`--forever` 同理。手动入口 `--distill <node_id>` / `--distill-pending`。

### 3.2 TTL 状态机

```
【90 天·纯归档待审，不产摘要】
active --≥90d--> compressed[pending_review]（正文保留，退出主检索）
    --抽检通过--> keep
    --抽检驳回--> active(刷新时钟)
    · 已有摘要 → 关联引用 summary_node_id；无摘要 → 不生成

【120 天·删除候选，人终审】
active | compressed --≥120d--> delete_candidate(幂等,不自动删)
    --confirm_delete(人终审)--> deleted(默认不擦正文,可恢复)
    --reject_candidate--> active(刷新时钟)
```

- **删除安全**：`delete_erase_text=false` 默认——不物理删文件、正文保留，仅退出主检索。
- **豁免**：全局精选层与摘要节点跳过 TTL；老节点缺字段按默认处理、不强制回写。
- **审计**：`root/_kb_audit/audit.jsonl`，含 `distill / compress / delete_candidate / delete / reject_* / review_*`，可按 node/action 过滤，可关。

---

## 四、两轮返工闭环

### 4.1 缺陷返工（第 1 轮）

独立测试首轮 46/51 FAIL，主理人亲自复现确认 3 类真实缺陷并下发返工单：

| 缺陷 | 修复 |
|---|---|
| P1-1 judge 返回 `PASS\|1.0` 未降级，伪造 LLM 摘要 | 正则放宽覆盖 `1.0/1` 置信度 |
| P1-2 多副本用层级老副本作事实来源，误压缩+审计增长 | primary 改选扁平副本、冲突取较新值 |
| P2-1 `captured_at` 回退未实现 | 补齐回退 + `access_semantics` 隔离开关 |

返工后 50/51，剩余 B12 经 `date` 核实是**测试脚本自身常量笔误**（造数据 2022-01-01，断言写成 2023-01-01），测试工程师改动态计算后 51/51。

### 4.2 架构返工（第 1 轮）

用户纠正概念边界后，编码者解耦提炼与 TTL：新增 `distill` / `distill_pending`、`compress_once` 剥离摘要生成。对抗脚本因 C 组过时（仍用 `compress_once` 触发提炼）短暂 42/51 + C10 崩溃；测试工程师按新架构更新 C 组（提炼走 `distill`、摘要节点读字段、C10 加 None 防御）并新增 H 组 12 条覆盖独立提炼契约，最终 63/63。

> 两轮返工中，产品缺陷与测试脚本过时被严格区分；所有 FAIL 均定位到根因并闭环，无静默放过。

---

## 五、验证矩阵（主理人亲自复跑）

| 脚本 | 结果 |
|---|---|
| `regression_baseline.py --check` | 零差异 ✅ |
| `verify_extensions_local.py` | 46/46 |
| `verify_extensions_adversarial.py` | 25/25 |
| `verify_fusion_smoke.py` | 14/14 |
| `verify_upgrades.py` | 36/36 |
| `verify_kb_container.py` | 9/9 |
| `verify_judge_llm_mock.py` | 13/13 |
| `verify_library_mcp_mock.py` | 11/11 |
| `verify_kb_manager.py`（自检） | **30/30** |
| `verify_kb_manager_adversarial.py`（独立对抗） | **63/63** |

- **稳定性**：对抗脚本累计 5 次运行全绿；自检多轮全绿。
- **纯加法核查**：产品代码 `kb_manager.py` mtime（12:31:38）早于对抗脚本（12:38:51），测试环节未改产品代码；G 组防污染断言全 PASS。

---

## 六、确认状态

| 项 | 状态 |
|---|---|
| 用户明确需求（独立管理者 + 独立提炼 + 90 归档 + 120 删除） | ✅ 已确认（用户原话 + 澄清选择） |
| 提炼触发 = 自动 + 手动 | ✅ 已确认（用户澄清选择） |
| 90 天纯归档不补摘要、120 天删除 | ✅ 已确认（用户澄清选择） |
| 两轮返工的修复/更新方案 | 主理人核实根因后下发（技术执行，非产品决策变更） |
| 自动调度 / 真实凭证接入 / cron 写入 | 默认未启用（配置全关，用户未要求激活） |
| 向量知识库接入总大脑循环 | 未做（用户未明确要求；总大脑当前仍未接入知识库） |

---

## 七、知识底座编译报告（诚实说明）

项目 `.wiki-creator/` 只有骨架（SCHEMA.md 主题清单为空、`wiki/pages/` 未生成）——此前阶段的知识库编译从未真正完成主题确认。按 wiki-creator 红线（不擅改 SCHEMA、新主题须经管家节点确认），主理人**未擅自新增主题或编译页面**。本次新知识已完整落入交付文档，可作为后续确认主题后的编译原料。

**待管家节点决策**：是否现在补做知识底座编译（需先确认主题清单）。

---

## 八、诚实边界

1. judge 语义提炼为**本地 mock callable**，未接真实 DeepSeek（本环境无 `DEEPSEEK_API_KEY`）；默认 `judge=None` 为抽取式降级，如实标注。
2. 提示注入防护只证明结构正确性（正文入 untrusted tail、prefix 含约束），不能证明真实 LLM 一定不执行注入。
3. 真实资料库 MCP 未接（无凭证），走本地 `LocalFSBackend` 降级。
4. 固定时钟测试，未覆盖时钟漂移 / 跨时区 / 并发竞态（无锁）。
5. `--forever` 长时循环未做小时级实测；`--status/--tick/--distill/--distill-pending/--confirm-delete/--reject` 已实测。
6. 多副本不同步是手工构造输入；正常流水线 `_write_rec` 会同步两副本。
7. 测试工程师提出 2 条**非阻塞建议**：摘要节点 `compress_method` 字段命名历史遗留（实为提炼方法）、CLI 关闭自动提炼的分支未直接覆盖——已写入测试报告第七节，未改实现。
