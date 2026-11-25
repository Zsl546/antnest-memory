# 项目向量库大脑接入总脑 · 交付报告

| 项 | 内容 |
|---|---|
| 交付日期 | 2026-11-22 |
| 用户需求 | 向量库升格为与 5 环境大脑并列的一类新大脑；每项目一个、独立维护；广播时认领自己那部分并向上提交；角色是 codex 决策时的专业支撑 |
| 任务类型 | 全流程任务（想法型，含实质架构决策） |
| 编排 | 主理人编排 → P1 架构师设计 → 设计确认门（管家确认）→ P2 编码 → P3 独立对抗测试 |
| 设计 | `02-design/项目向量库大脑接入总脑-架构设计.md`（420 行，16 章，结构自检全绿） |
| 最终结论 | **交付完成，验证全绿**（自检 31/31、独立对抗 44/44、全套旧脚本零退化、生产库零污染） |

---

## 一、需求与定位

用户（管家节点）原话：

> "向量库要和另外几个大脑一样，只不过他只负责某一个项目相关资料及知识的存储，也就是说每建立一个项目都会同步建立一个只存储该项目相关资料和知识的向量库，都有自己独立的大脑维护，主大脑在任务广播时，向量库也会同步认领自己那部分，并向上提交，也就是说其他几个大脑是帮助codex提升决策能力而所有的向量库大脑是codex在做决策时的专业支撑"

拆解为 5 条硬需求：
1. 向量库 = 与 5 个环境大脑**并列的第六类大脑实体**；
2. **一个项目 = 一个向量库大脑**（1:1），新建项目同步建库；
3. 每个向量库有**独立维护者**（即上一轮交付的 `KnowledgeBaseManager`）；
4. 主大脑广播任务时，向量库大脑**认领自己那部分并向上提交**（接入双循环）；
5. **角色区分**：环境大脑=提升 codex 通用决策能力；项目向量库大脑=决策时的**专业支撑**。

## 二、架构设计（P1，已经管家确认）

**一句话结论**：项目向量库 = 第六类大脑，用 `env="kb:{slug}"` 前缀编码身份、复用现有签名公式 `sha(content|env|anchor)` 与 `verify`/`RRF` 原语零改动接入；通过新子类 `ProjectAwareCortex` 的 `present_project`/`submit_project`/`commit_project` 实现"认领呈递→融合为专业支撑（循环 A）/ 新沉淀提交→审核→落全局精选层（循环 B）"；全程总大脑不持项目库句柄，旧双循环零退化。

### 7 个关键决策

| # | 决策点 | 结论 |
|---|---|---|
| 1 | 新大脑类型建模 | `BrainRef(kind,id,slug)`，`kind∈{environment,project_kb}`；项目 `env=kb:{slug}`、`mem_type=project_knowledge`；**签名公式与 verify 一行不改** |
| 2 | 1:1 建库 | `ProjectBrainRegistry` 声明式驱动（projects.yaml 单一事实源）+ `ensure_project_brain` 幂等 + 每项目独立 `KnowledgeBaseManager` |
| 3 | 认领（循环 A） | 显式 `TaskSpec.project` 绑定优先 + `targets=[slug]` 向量召回命中即认领；judge 语义复核默认关（无 LLM 不伪造） |
| 4 | 向上提交（循环 B） | A 循环=呈递融合为决策支撑；B 循环=新沉淀提交 pending 审核；**`commit_project` 独立实现，绝不复用 `commit`**（否则污染 `envs/kb:slug.db`）；白名单 `{self,global_curated}` |
| 5 | 隔离命门 | 不持项目库/环境库句柄，按需临时构造；`status()` 双断言 `holds_env_db_handle=False` + `holds_project_kb_handle=False` |
| 6 | 角色可观测 | `brain_kinds` 区分通用决策/专业支撑，产出带 `source_kind` |
| 7 | 双循环兼容 | 只增新子类方法 + override `status`；现有 7 方法签名与行为一行不改 |

### 管家确认门（设计阶段）

两个待拍板项经管家节点确认，已回填设计文档：
- **D1 提交落点 = 全局精选层**（`global_curated`），符合"向上提交"语义、不污染 5 环境通用库；
- **D2 物理隔离 = 共享 KB 根 + `targets=[slug]` 目录隔离**，兼容现有已落盘数据、无需迁移。

## 三、编码产出（P2，4 个新增文件，纯加法）

| 文件 | 职责 |
|---|---|
| `orchestrator/project_brain_registry.py`（347 行） | 身份编解码、`BrainRef/ProjectSpec/ProjectBrain/ProjectBrainRegistry`、幂等建库、依赖注入 |
| `orchestrator/project_cortex.py`（244 行） | `ProjectAwareCortex(Cortex)`：认领/提交/双循环新入口 + override `status` |
| `config/project_cortex.yaml` | 行为策略（submit_target=global_curated、top_k、max_workers、relevance_judge_enabled=false），projects.yaml 一字未改 |
| `demo/verify_project_cortex.py` | 编码者自检（31/31，E1-E8 + E9 零污染） |

**红线达成**：只新增文件，未改任何现有 33 个模块、5 个契约模块或双循环 7 方法；签名公式与 `verify`/`rrf_fuse` 原语零改动。

**编码者主动修复的真实 bug**：初版 `_init_dirs` 调 `init_kb_containers(cfg)` 会走全局生产 root，忽略注入 root，把测试 slug 写进生产 `data/knowledge-base`；已改为按注入 kb_root 自建目录树并清理误建目录，新增 E9 断言守住。

## 四、独立对抗验证（P3）

脚本 `demo/verify_project_cortex_adversarial.py`、报告 `04-test/项目向量库大脑-独立对抗测试报告.md`。

- **结果：44/44 PASS，1 项能力缺口（GAP），退出码 0**；E1-E8 全部独立复验通过，R1-R5 反例全防住。
- **缺陷：P0=0、P1=0、P2=2**（均为非阻塞建议）。
- **修正编码者自检盲点**：编码者 E2 用语义可分种子（score=0）形成盲点；对抗测试用高相关诱饵把"跨项目零串味"证明做实——`recall` 硬编码 `targets=[folder_node_id]`，跨项目串味结构上不可能，B 目录放高相关诱饵实测 A 泄漏=0。
- **对编码者 4 项遗留的判定**：
  - 向量假阳性：不构成真实跨项目串味、不违反 E2；是**项目内**本地 backend 降级边界（如实标 `vector_only`），真实 MCP backend 不受影响——记为 P2 建议。
  - REDISTILL 未实现：非 E1-E8 验收项，记为 P2 缺口（建议补编排或标注未启用），非必须补。
  - 污染 bug：已修复，多重回归通过。
  - present 静默失效：独立入口生效，未误用父类 `present`。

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
| `verify_kb_manager.py` | 30/30 |
| `verify_kb_manager_adversarial.py` | 63/63 |
| `verify_project_cortex.py`（新·自检） | **31/31** |
| `verify_project_cortex_adversarial.py`（新·对抗） | **44/44** |

- **零污染核查**：生产 `data/knowledge-base` 顶层始终 3 个条目（api-microsaas-chrome / NeuroBrain项目库 / 全局精选），无测试 slug；`~/.neuro-brain/envs/` 无 `kb:*.db`。
- **纯加法核查**：产品代码 `project_cortex.py` mtime（13:04）早于对抗脚本（13:12），测试环节未改产品代码。

## 六、确认状态

| 项 | 状态 |
|---|---|
| 引入第六类大脑、1:1 建库、认领提交、专业支撑定位 | ✅ 管家明确需求 |
| D1 提交落点=全局精选层、D2 共享根+目录隔离 | ✅ 管家设计确认门拍板 |
| 其余默认假设（judge 复核默认关、并行度/top_k 等） | ⚙️ 架构师默认，可推翻 |
| REDISTILL 重试编排 | ⚠️ 未实现，P2 缺口（非验收项） |
| 真实 DeepSeek / 真实资料库 MCP / cron 接入 | 未启用（无凭证，用户未要求） |

## 七、知识底座编译报告（诚实说明）

项目 `.wiki-creator/` 仍只有空骨架（SCHEMA.md 主题清单为空、`wiki/pages/` 未生成）——此前阶段的知识库编译从未真正完成主题确认。按 wiki-creator 红线（不擅改 SCHEMA、新主题须经管家节点确认），主理人**未擅自新增主题或编译页面**。本次设计文档 + 交付报告 + 测试报告已完整落盘，可作为后续确认主题后的编译原料。**待管家节点决策**：是否现在补做知识底座编译（需先确认主题清单）。

## 八、诚实边界

1. judge 语义认领复核默认关；无真实 LLM 时走向量召回 + NEED_HUMAN，不伪造语义判断。
2. 本地 `LocalFSBackend` 64 维 hash 投影存在**项目内**假阳性召回边界（高频中文 bigram），已如实标 `vector_only`；跨项目因 `targets` 硬隔离不受影响；真实 MCP backend 不在此限。
3. 真实资料库 MCP 与 DeepSeek/真实 LLM 未接，全部以本地 backend + 注入 judge 接口验证。
4. REDISTILL 最多 2 次转 NEED_HUMAN 的迭代预算已定义但未编排实现（P2 缺口）。
5. 未做多进程并发压测；项目大脑 present 阶段零 LLM、有界并行 `max_workers=4`。
