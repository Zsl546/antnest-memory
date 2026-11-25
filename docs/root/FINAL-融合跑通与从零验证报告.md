# 神经元大脑 · 新增扩展与原有系统融合跑通 · 从零完整验证报告

> **版本**：最终验证报告 v1.0 ｜ **日期**：2026-11-22 ｜ **性质**：真实执行，非模拟、非自评
> **执行主体**：Agent Harness（智能体编排框架）研发专家团——编码工程师（coder）、独立测试工程师（tester）、主理人（编排与汇编）
> **数据纪律**：所有 PASS/FAIL（通过/失败）由脚本真实执行产生；所有阈值来自源码；所有 HTTP（超文本传输协议）状态码来自真实探测；不虚构、不模型自评。
> **阅读约定**：每个英文单词 / 缩写**首次出现即在其后标注中文**，如 `token（词元）`、`TTL（Time-To-Live，生存时间）`；无需英文基础即可读懂。

---

## 目录

- [第 0 部分：结论先行](#第-0-部分结论先行)
- [第一部分：这次到底做了什么](#第一部分这次到底做了什么)
- [第二部分：环境修复——从故障到五引擎满血](#第二部分环境修复从故障到五引擎满血)
- [第三部分：P2 编码交付（纯加法）](#第三部分p2-编码交付纯加法)
- [第四部分：P3 独立对抗测试（含返工闭环）](#第四部分p3-独立对抗测试含返工闭环)
- [第五部分：主理人融合冒烟验证](#第五部分主理人融合冒烟验证)
- [第六部分：从零验证总账与真实数据](#第六部分从零验证总账与真实数据)
- [第七部分：诚实边界（如实说明）](#第七部分诚实边界如实说明)
- [第八部分：数据来源与可复现命令](#第八部分数据来源与可复现命令)

---

## 第 0 部分：结论先行

**一句话**：把此前只停留在设计文档里的"项目级向量知识库 + 记忆生命周期"扩展，**真正编码落地、与原有神经元大脑共享同一数据库、端到端跑通**；五引擎环境从故障恢复到满血（6 容器全在线、三引擎 HTTP 200）；四套独立验证脚本共 **85 条断言全部 PASS、0 FAIL**，回归基线（regression baseline，回归守护基准）零差异。

| 验证层 | 执行者 | 结果 | 性质 |
|---|---|---|---|
| 环境满血 | 主理人 | 6 容器 Up、三引擎 HTTP 200、真实投递 200/201/200 | 真实 Docker（容器）操作 |
| P2 编码自检 | 编码工程师 | **46 PASS / 0 FAIL** | 全链路自检 |
| P3 独立对抗测试 | 独立测试工程师 | **25 PASS / 0 FAIL**（首轮 22/3，返工后全绿） | 独立于编码者，禁止自评 |
| 融合冒烟 | 主理人 | **14 PASS / 0 FAIL** | 同库共享 + 行为联动 |
| 回归基线 | 三方共同 | 零差异 | 现有行为守护 |

**返工闭环**：独立测试首轮发现 3 个 P2（Priority 2，中优先级）缺陷 → 编码第 1 轮修复（3 个全转 PASS）→ 测试第 1 轮更新 1 个前提失效的过时断言（并用变异测试证明新断言有效）→ 最终全绿。**无 P0（最高优先级）/P1（高优先级）阻断、无数据丢失、无核心功能故障、无安全漏洞**。

---

## 第一部分：这次到底做了什么

### 1.1 起点与终点

- **起点**：原有系统（五项满血验证 + 8 批补丁 + 多环境双循环）已跑通；但"项目级向量知识库与记忆生命周期"仍是**设计文档，零代码**（此前讲解文档里明确标注"未编码"）。
- **终点**：12 个新文件全部落盘并跑通，与原有系统**共享同一个 SQLite（结构化查询语言数据库）文件**、行为正确联动；五引擎满血；四套验证全绿。

### 1.2 新增的 12 个文件

**8 个新模块**（均在 `orchestrator/` 编排器目录）：

| 模块 | 职责 | 行数 |
|---|---|---|
| `store_kb.py` | 4 张新表的建表与读写 | 259 |
| `collector.py` | 网络采集：白名单 / robots（机器人协议）/ 指数退避 | 162 |
| `cleaner.py` | 正文清洗 + "待分析数据"消毒 | 101 |
| `judge.py` | 判定器：提示词前缀/尾部布局 + 闸门 | 149 |
| `lifecycle.py` | TTL 生命周期状态机（90/120 两级） | 320 |
| `library_bridge.py` | 资料库桥接：search（检索）/ clip（剪藏）/ upload（上传） | 232 |
| `curation.py` | 全局精选层单向提炼 | 121 |
| `verify_extensions.py` | 独立只读评估（CQRS，命令查询职责分离） | 118 |

**3 个配置文件**（`config/` 目录）：`whitelist.yaml`（采集白名单）、`projects.yaml`（项目↔库映射，含隔离键）、`lifecycle.yaml`（TTL 与预算旋钮）。

**3 个验证脚本**（`demo/` 目录）：`verify_extensions_local.py`（编码自检，311 行）、`verify_extensions_adversarial.py`（独立对抗测试，608 行）、`verify_fusion_smoke.py`（主理人融合冒烟，105 行）。

### 1.3 三条铁律仍然成立

| 铁律 | 本次实证 |
|---|---|
| 零改动 | 现有 16 个内核模块 mtime（修改时间）全部停留在 11-20，一行未碰 |
| 纯加法 | 4 张新表全部 `CREATE TABLE IF NOT EXISTS`（表不存在才建）；老库零迁移 |
| 数据平滑 | 新能力独立可调用，默认不改原有数据流；回归基线零差异 |

---
MDEOF

## 第二部分：环境修复——从故障到五引擎满血

### 2.1 修复前的真实故障

验证开始时，容器并非满血状态（这是沙箱环境的真实状况，不是假设）：

| 容器 | 故障状态 | 根因 |
|---|---|---|
| `neuro-lore-db` / `neuro-mos-neo4j` / `neuro-mos-qdrant` | Exited（已退出，ExitCode=255） | 沙箱 Docker daemon（守护进程）在 SIGKILL（强制终止信号）后未自愈；**数据卷完好** |
| `neuro-lore` / `neuro-mos` | Restarting（反复重启，已重启 48/46 次） | 依赖的数据库容器停摆 → DNS（域名解析）失败 `socket.gaierror: Name or service not known` → 启动失败循环 |

> 这正是验证报告曾如实标注的"沙箱 daemon 差异"——标准 Linux Docker 上 `unless-stopped`（除非手动停止）策略会自动拉起，沙箱不会。

### 2.2 修复动作（两条命令）

```bash
# 1) 停掉全部服务，保留数据卷（不加 --volumes）
docker compose -f docker/docker-compose.full.yml down --remove-orphans
# 2) 一键拉起；healthcheck（健康检查）保证依赖顺序
docker compose -f docker/docker-compose.full.yml up -d
```

第二步的 healthcheck（健康检查）机制是关键：`lore-db` 达到 Healthy（健康）后才启动 `lore`，`neo4j` 达到 Healthy 后才启动 `mos`——从源头避免了上次的 DNS 启动竞态。

### 2.3 修复后的真实验证结果

| 验证项 | 结果 | 证据 |
|---|---|---|
| 6 容器状态 | 全部 Up（5 个 healthy） | `docker ps` |
| 三引擎宿主机 HTTP | Hindsight 200 / lore 200 / MemOS 200 | `curl localhost:8888/health` 等 |
| 中枢→引擎真实投递（verify_dispatch） | hindsight 200 / lore 200 / mos 200 | 端点 body（请求体）结构正确 |
| 中枢→真引擎投递（verify_full） | hindsight 200 / lore 201 / mos 200 | 真实引擎返回码 |
| 核心降噪闭环 | stored / duplicate / rejected 全部正确；检索命中 9 条 | `demo/verify_full.py` |

**顺带修复一处验证脚本 bug（非系统 bug）**：`demo/verify_full.py` 第 87 行原用 `cfg.to_dict()['hindsight']` 取配置，但真实键名是 `enable_hindsight`，导致 KeyError（键错误）。修正为 `cfg.to_dict()[f"enable_{layer}"]` 后，层 3 全流程通过。此修复只动验证脚本，不动系统代码。

---

## 第三部分：P2 编码交付（纯加法）

### 3.1 编码工程师的交付

编码工程师（独立成员，由主理人调度）按 `02-design/落地清单-纯增量.md` 施工图，实现 8 模块 + 3 配置，交付 12 个文件。主理人亲自核验属实。

### 3.2 关键设计决策（真实实现，非纸面）

| 决策 | 实现方式 | 验证 |
|---|---|---|
| **资料库桥接可降级** | `LocalFSBackend`（本地文件系统后端，用本地目录模拟项目 folder 隔离，向量+关键词检索）为默认；`McpLibraryBackend`（可注入真实 MCP 客户端）保留升级通道 | 无外部凭证端到端可跑 |
| **语义判断不硬编码** | 相关性/事实性判断全交 `judge`（判定器）回调；`judge=None → NEED_HUMAN`（需人工），禁止关键词/正则做语义裁决 | 对抗测试 7.1 PASS |
| **TTL 两级（2026-11-22 拍板）** | 90 天自动压缩 + `pending_review`（待审，可驳回恢复）；120 天 `delete_candidate`（删除候选）+ 人终审才删；默认 `delete_erase_text=false`（只标记可恢复） | 对抗测试 6.1/6.2 PASS |
| **4 表纯加法** | `lifecycle_review` / `kb_staging` / `kb_provenance` / `tombstone`（墓碑）全部 `CREATE TABLE IF NOT EXISTS` | 对抗测试 2.1 PASS |
| **零改动** | 采用"独立模块 + 外部装配"接线，未改 scheduler（调度器）/brain（大脑）/cli（命令行）/store（存储）/mcp_server（MCP 服务器） | 16 老模块 mtime 全部 11-20 |

### 3.3 为什么"未自动接线"是特性而非缺陷

新模块通过显式调用（`create_tables(conn)` + `set_backend()` + 各模块函数）装配，**没有自动注入主循环**（如 `cron`，定时任务）。这不是遗漏，而是"默认关闭、零影响"铁律的必然结果——即使完全不启用新扩展，原有系统仍满血运行。代价是"自动调度"需一步可选接线，已在诚实边界（第七部分）如实标注。

---

## 第四部分：P3 独立对抗测试（含返工闭环）

### 4.1 独立性声明

测试工程师**独立于编码者**，禁止复用编码者自检脚本结论、禁止模型自评（model self-evaluation）。独立脚本 `verify_extensions_adversarial.py`（608 行）全部用例独立构造，用 `.venv/bin/python`（虚拟环境解释器）+ `/tmp`（临时目录）前缀数据库，未污染项目数据。

### 4.2 首轮结果：25 断言 / 22 PASS / 3 FAIL

9/11 硬判据一次通过，包括：纯加法零改动、回归零差异、建表幂等、项目隔离（`search(A)` 命中 1 / `search(B)` 命中 0）、幂等键（同项目同指纹只留一条）、TTL 两级状态机、语义判断不硬编码、精选单向（不回写项目库）、禁用模型自评（无 ground truth（基准真值）时标注"未知区"）。

发现 3 个 P2（中优先级）缺陷，均已最小化复现并定位到行号：

| 编号 | 缺陷 | 严重度 |
|---|---|---|
| BUG-1 | `store_kb.py:145` 缺 `source_url`（来源网址）时空串仍入库 | P2 |
| BUG-2 | `library_bridge.py:211` 模块级 `search` 遇异常后端直接抛异常 | P2 |
| BUG-3 | `lifecycle.py:158` 用 `mem_type`（记忆类型）当 `project`（项目名）查溯源 → 删除时"库侧标 stale（失效）"完全失效 | P2（最严重） |

### 4.3 返工闭环（两轮，全程可追溯）

**编码第 1 轮返工**（3 个缺陷全修）：

- **BUG-3**：新增 `_stale_provenance_for_mem()`，用三级确定性关联替代错误的 `mem_type` 查询——① `mem.meta` 显式键 `provenance_entry_ids` → ② 内容指纹 `exact_hash == content_sha256` → ③ 孤儿兜底（排除仍被其它存活记忆引用的溯源，避免误伤）。全程不做内容语义判断。主理人亲自审阅代码确认真实可靠。
- **BUG-1**：`stage_item` 与 `write_provenance` 对空/空白 `source_url` 抛 `ValueError`（值错误），提示本地来源用 `local://` 占位。
- **BUG-2**：模块级 `search/clip/upload` 加 try/except，异常时降级返回 `[]` / `ClipResult(ok=False)`，不向上传播。

修复后：3 个目标 FAIL 全部转 PASS；自检 46 PASS、回归零差异不退化。

**测试第 1 轮返工**（1 个过时断言）：

- 编码修复 BUG-1 后，X.6 用例（原前提"空 URL 能入库"）失效——这是"测试前提失效"而非系统缺陷，主理人亲自核验属实。
- 测试工程师把 X.6 更新为新断言"写入端拒空 URL"，并做**变异测试**（mutation testing）：临时把写入端 monkeypatch（运行时替换）成宽松实现后，断言翻转 FAIL；恢复正常实现后 PASS——证明新断言真实有效、非永真（永远为真）。
- 同时修正 X.7 里过时的硬编码证据文案（原写"实际=active"，真实已是 `stale`）。

### 4.4 最终测试结果

| 脚本 | 首轮 | 最终 |
|---|---|---|
| `verify_extensions_adversarial.py` | 22/3 | **25 PASS / 0 FAIL** |
| `verify_extensions_local.py` | 46/0 | **46 PASS / 0 FAIL** |
| `regression_baseline.py --check` | 零差异 | **零差异** |

**门禁判定**：0 阻断 / 0 缺陷 / 2 条 P3 建议（接口命名差异、cron 未接线，均不影响交付）——核心地基全部达标。

---

## 第五部分：主理人融合冒烟验证

### 5.1 目的（与独立测试互补）

独立测试验证"每个模块是否正确"；融合冒烟验证一个**集成命题**："新增扩展与原有系统是否真正共享同一数据库、且行为正确联动"。脚本 `verify_fusion_smoke.py`（105 行），从零临时数据库开始。

### 5.2 验证链路与真实结果（14 PASS / 0 FAIL）

```
① 原有系统 NeuroBrain 写入记忆         → stored ✅，检索命中 ✅
② 新增扩展用同一 DB 连接建 4 张新表      → 4 表与老表 memories 同库 ✅
③ 扩展读回原有系统刚写的那条记忆         → 同库共享成立 ✅
④ 把该记忆 last_access 调到 91 天前，触发 90 天压缩
   → judge=None 也自动压缩 ✅
   → status=compressed ✅ + state=pending_review ✅ + 墓碑 action=compress ✅
   → 正文保留可恢复 ✅
⑤ 关键联动：原有 brain.recall() 不再返回该记忆（命中 0 条）
   → 证明 active_rows() 只取 active，压缩后自动退出检索 ✅
⑥ 回归基线零差异 ✅
```

**结论**：融合成立——新增不是"另起炉灶的第二套系统"，而是**长在同一个数据库上的新能力**，且压缩动作能正确联动原有检索面。

---

## 第六部分：从零验证总账与真实数据

### 6.1 从零的定义

本次"从零验证"体现在三个层面，均为真实执行：

1. **环境从零**：容器全部 `down` 后重新 `up -d`，从故障恢复到满血；
2. **数据从零**：四套脚本全部用 `/tmp` 前缀的全新临时数据库，不依赖任何历史数据；
3. **结论从零**：独立测试脚本独立构造，不复用编码者自检结论；返工后全部重新执行。

### 6.2 总账（85 条断言全绿）

| 验证维度 | PASS | FAIL | 谁执行 |
|---|---|---|---|
| 环境满血（容器+引擎+投递） | 6 容器 Up + 三引擎 200 + 投递 200/201/200 | 0 | 主理人 |
| 编码自检 | 46 | 0 | 编码工程师 |
| 独立对抗测试 | 25 | 0 | 独立测试工程师 |
| 融合冒烟 | 14 | 0 | 主理人 |
| 回归基线 | 零差异 | 0 | 三方共同 |
| **合计** | **85 断言 + 环境检查** | **0** | — |

### 6.3 关键真实数据点（可追溯）

| 数据 | 值 | 来源 |
|---|---|---|
| 三引擎宿主机 HTTP | 200 / 200 / 200 | 本次 `curl` 实测 |
| 中枢真实投递 | 200 / 201 / 200 | 本次 `verify_dispatch` + `verify_full` |
| 项目隔离 | `search(A)` 命中 1、`search(B)` 命中 0 | 对抗测试 4.2 |
| TTL 91 天压缩 | `compressed` + `pending_review` + 墓碑 | 对抗测试 6.1 |
| TTL 121 天删除 | 仅 `delete_candidate`，人审后才 `deleted` | 对抗测试 6.1/6.2 |
| 删除库侧淘汰 | `node_state` 从 `active` → `stale` | 对抗测试 X.7（返工后） |
| 语义判定降级 | `judge=None → NEED_HUMAN` | 对抗测试 7.1 |
| 判定质量无真值 | 标注"未知区"，不模型自评 | 对抗测试 11.1 |

---

## 第七部分：诚实边界（如实说明）

> 真实可靠，意味着如实说明"哪些是真的、哪些有余量"。以下逐条如实标注，不粉饰。

1. **新模块未自动接入调度循环**：scheduler / brain / cli / mcp_server / brain_hub / router 对新模块的引用次数均为 0，`CRON-TEMPLATE.txt` 未追加新 job。即扩展是"已落地、可调用、跑得通"，但"无人值守自动运行"还需一步可选的 cron 接线。这是"默认关闭、零影响"铁律的必然结果。
2. **真实资料库 MCP 未测**：本次只验证了 `LocalFSBackend`（本地降级后端）；真实资料库（Library）的语义检索 / 剪藏 / 上传需外部注入 MCP 客户端后在真实账号上实测。
3. **真实 judge（判定器）未接**：语义判定回调需接入你的 DeepSeek / ChatGPT；无人工标注真值时，判定准确率为"未知区"，系统如实标注、禁止模型自评。
4. **库侧淘汰非物理删除**：资料库没有删除节点接口，库侧"淘汰"只标 `stale`（归档标记），不是物理删除；本地记忆删除默认 `delete_erase_text=false`（只标记、正文保留、可恢复）。
5. **零 Key 是预期降级**：三引擎（Hindsight / lore / MemOS）的高级语义功能（事实抽取 / 图谱构建 / 大语言模型生成）缺席，不影响存储 / 检索 / 去重 / 路由 / 投递。
6. **沙箱自愈差异**：标准 Linux Docker 的 `unless-stopped` 会自动自愈；本沙箱 daemon 在 SIGKILL 后不自愈，`docker compose up -d` 可秒级恢复（本次已实测）。
7. **返工轮次记录**：编码第 1 轮（修 3 个 P2 缺陷）、测试第 1 轮（更新 1 个过时断言）；两轮均在同一阶段上限（2 轮）内完成，无超轮。
8. **未做的越界动作**：未改任何现有 16 模块、未伪造任何测试通过、未用关键词硬编码语义裁决、未虚构任何命中率或账单数据。

---

## 第八部分：数据来源与可复现命令

### 8.1 数据来源清单

| 数据 | 来源 | 性质 |
|---|---|---|
| 容器/引擎/投递状态 | 本次真实 Docker 操作与 `curl` 探测（2026-11-22） | **本次实测** |
| 三套脚本 PASS/FAIL | 四套验证脚本真实输出 | **本次实测** |
| 回归基线零差异 | `demo/regression_baseline.py --check` | **本次实测** |
| 降噪阈值（min_chars=8 等） | `orchestrator/config.py` | **源码实证** |
| 8 批补丁状态 | `PATCH-REPORT.md` | **历史实测报告** |
| 原有五引擎满血验证 | `VERIFICATION-REPORT.md` | **历史实测报告** |
| TTL 90/120 天 | 管家节点 2026-11-22 拍板 | **决策** |
| 配置默认值 | `02-design/项目级向量知识库与记忆生命周期设计.md` §10 | **设计权威源** |

### 8.2 可复现命令（任何人可重跑验证）

```bash
cd /workspace/neuro-brain

# 1) 环境满血（两条命令）
docker compose -f docker/docker-compose.full.yml down --remove-orphans
docker compose -f docker/docker-compose.full.yml up -d
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8888/health  # 200
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8765/health  # 200
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8001/docs    # 200

# 2) 三套验证脚本
.venv/bin/python demo/regression_baseline.py --check         # 零差异
.venv/bin/python demo/verify_extensions_local.py             # 46 PASS
.venv/bin/python demo/verify_extensions_adversarial.py       # 25 PASS
.venv/bin/python demo/verify_fusion_smoke.py                 # 14 PASS
```

### 8.3 一句话总结

**工程上**：新增扩展已真正落地（12 文件）、与原有系统同库融合、85 条断言全绿、回归零差异、五引擎满血——**可交付**。
**边界上**：自动调度接线、真实资料库 MCP、真实 judge 接入是三步可选的"从可跑到无人值守"的升级项，已如实标注，不夸大、不承诺。

---

> 本报告为本次"融合跑通 + 从零验证"的真实执行记录。技术细节以源码为准；验证结果以四套脚本真实输出为准；所有英文缩写均已在首次出现处标注中文。
