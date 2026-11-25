# FINAL10 · 从 0 全量验证 + codex 挂载交付报告

> 日期：2026-11-23 · 编排：主理人（Agent Harness 团队）
> 本轮三条工作线：① 从 0 全量独立验证（P3）；② codex 本地挂载（Linux，轻量型）；③ codex 挂载 Windows 原生适配（轻量型）。

---

## 一、执行摘要

| 工作线 | 执行者 | 状态 | 核心结论 |
|---|---|---|---|
| 从 0 全量验证 | 独立测试工程师（agent-harness-tester） | ✅ 完成（主理人复核并更正 1 处报告错误） | 12 大模块全部满血跑通；30/32 PASS，2 项测试资产边界 |
| codex 挂载（Linux） | 编码工程师 + 主理人实挂验证 | ✅ 完成并真实验证 | 修复相对导入缺陷；11 工具可见可调 |
| codex 挂载（Windows） | 编码工程师 | ✅ 完成（无法实机验证，已如实标注） | PowerShell 脚本 + 单引号路径模板 |

**总判定**：系统从 0 全量跑通、所有模块满血运行；codex 挂载在 Linux 已端到端验证通过，Windows 已交付原生脚本待你首跑确认。

---

## 二、从 0 全量验证结果（P3）

**报告**：`04-test/从0全量验证报告-20261123.md`（162 行，完整命令/退出码/数字证据）

### 环境满血
- 6 容器全部 Up（5 healthy + hindsight/qdrant 无 healthcheck）
- 三引擎健康端点 200/200/200；真实投递 hindsight **200** / lore **201** / mos **200**
- 容器内 qdrant / neo4j / lore-db 健康确认（未映射宿主端口属正常）

### 逐模块（12/12 满血）
| 模块 | 关键证据 | 判定 |
|---|---|---|
| 核心编排 + 7 工具 + 双循环 | stored/duplicate/rejected 正确；融合 PASS=14 | PASS |
| 六道降噪 | 7 类噪音全拦；去重 4 扰动全 duplicate；回归零差异 | PASS |
| 五引擎真实投递 | 200/201/200 真实 HTTP | PASS |
| 生命周期 TTL 90/120 | 幂等 review_call_count=1；精选跳过 TTL | PASS |
| 输出回写 | 20/20 + 47/47 三级裁决/人审/注入防护 | PASS |
| 用户资料入库 | 24/24 + 29/29 provenance/ACCEPTED_DIRECT | PASS |
| 项目大脑 | 177 断言全 PASS | PASS |
| hardening 17 模块 | 52/52 + 70/70 红线零触碰 | PASS |
| Guardian 守护 | 43/43 + 49/49 并发零漏记/白名单 | PASS（A1 压测超时见 BUG-01） |
| MCP 双入口 | 原入口 7 工具、守护入口 11 工具真实握手 | PASS |
| SDK 校验 | 判 N/A（用 MCP SDK 非 CodeBuddy SDK）；静态校验全过 | N/A + 兜底全过 |
| 稳定性并发 | 100 workers 零冲突零漏记；内存零增长 | PASS |

### 计数
32 项：**PASS 30 / FAIL 1 / 超时 1 / SKIP 0**；700+ 断言仅 2 条非产品 FAIL。

### 漏洞与边界
- **BUG-01【测试资产缺陷，非产品缺陷】**：Guardian 对抗 A1 压测规模失控（16000 次 dispatch + 双后台线程争 RLock）导致超时（EXIT=124），SIGKILL 时守护后台线程遗留临时 `data/memory.db`（106KB）。已受控复现、清理恢复基线。建议修复测试脚本（参数化规模、受控线程、atexit 清理、基线常量对齐）。**不影响产品功能**（产品默认 DB 为 `~/.neuro-brain/memory.db`）。
- **已知边界 1（非缺陷）**：AC-V5-2 性能子项（judge 判定正确性 True，仅候选构造开销）。
- **已知边界 2（非缺陷）**：submit_output 测试夹具 TypeError（真实调用正常）+ 无 LLM Key 降级。

### 主理人复核更正（重要）
测试报告初稿把"基线差异"因果写反：它把中途 BUG-01 遗留临时库时的哈希 `fb7a47f4...` 误记为"开工既存状态"，并误判主理人开工基线 `fb20c4e9...` 为"过期快照"。

**主理人 17:09 开工实测 + 终局复验双重确认**：
- 真实开工基线 = `fb20c4e9...d1ca4`（data/ 为 2 个 json、无 memory.db）
- 终局哈希 = `fb20c4e9...d1ca4`（完全一致）
- `fb7a47f4...` 是压测中途临时态，已清理

→ **零污染结论成立，且更稳固**。报告 §2.3、§七已更正，因果改为"中途污染→已清理"。

---

## 三、codex 挂载交付

### 3.1 修复的真实缺陷
历史 9 轮只验证了"模块方式能启动 MCP"，从未真正挂到 codex。原配置 `python3 .../mcp_server.py` 直接执行会因相对导入失败（`ImportError: attempted relative import with no known parent package`）。已改为**模块启动 + PYTHONPATH**。

### 3.2 Linux 版（已真实挂载验证）
| 文件 | 作用 |
|---|---|
| `config/codex-config.toml` / `.generated.toml` | 修复后的配置模板，默认守护入口 11 工具 |
| `demo/mount_to_codex.sh` | 一键挂载（幂等、备份、保护其它配置、不覆盖用户指令） |
| `04-test/codex挂载-实现记录.md` | 缺陷根因、启动方式、实测证据、可推翻点 |

端到端验证（主理人亲自执行）：codex CLI 已装（`codex-cli 0.171.0`）；真实挂载写入 `~/.codex/`；`codex mcp list` 显示 enabled；**11 工具全部可见**；实调 `neuro_guard_status` / `neuro_status` 均返回正确结果。二次执行幂等跳过。

### 3.3 Windows 版（你的实际环境，已交付待首跑）
| 文件 | 作用 |
|---|---|
| `config/codex-config.windows.toml` | 占位符模板，**单引号路径**规避 `\U` 转义坑；TOML 解析校验通过 |
| `demo/mount_to_codex.ps1` | PowerShell 一键挂载，默认 `codex mcp add` 原生命令（数组 splatting 传 `-m`），`-UseTomlEdit` 行级合并备选 |
| `04-test/codex挂载-Windows实现记录.md` | 前置条件、命令、验证、可推翻点 |

**Docker 编排 Windows 兼容**：6 容器编排全部用命名卷、无硬编码 Linux 路径，Windows Docker Desktop 可直接用。

**前置条件（你需准备）**：
1. Python 3.11 + `.venv` + `pip install mcp`
2. Docker Desktop 跑起 6 容器
3. codex CLI：`powershell -c "irm https://chatgpt.com/codex/install.ps1 | iex"`

**挂载与验证**：
```
powershell -ExecutionPolicy ByPass -File .\demo\mount_to_codex.ps1
codex mcp list        # neuro-brain 应 enabled
codex                 # /mcp 查看 11 工具
```

**如实标注的边界**：沙箱无 PowerShell / 无你的 Windows 环境，脚本依据 codex 官方 Windows 规范静态编写 + TOML 解析校验，**未在 Windows 实机运行**。主要风险：codex 版本对 `--env` 与 `--` 后 `-m` 的解析差异、执行策略限制、6 容器可达性。异常时改用 `-UseTomlEdit` 绕开 CLI 解析。

---

## 四、知识底座收尾

- 本轮 3 份新产出（codex 挂载 Linux/Windows 实现记录、从 0 全量验证报告）已纳入 `.wiki-creator/raw/`
- 增量编译：47 页 / 6 主题 / 347 反链，零悬空链接、零重复 slug
- lint 唯一提示 `missing_source_section: internal-guardian` 为历史既有单页来源段落提示，非本轮引入
- 按红线"新主题需管家节点确认"，本轮**未擅自新建 wiki 主题页**，待终审裁决

---

## 五、决策标注（透明交付）

| 项 | 性质 |
|---|---|
| 默认挂载守护入口（11 工具） | **默认假设（可推翻）**，依据历史"激进全开"裁决；改一行 args 可降为 7 基础工具 |
| 三引擎开关默认 "0"（降级） | **默认假设（可推翻）**，有 Key 后改 "1" |
| 三项挂载/验证产出 | **管家节点待终审**（本报告呈交即触发） |
| BUG-01 修复 | **只报不改**，建议改测试脚本，未动产品代码 |
| Windows 脚本 | **未经实机验证**，已明确标注 |

---

## 六、交付物清单

- `04-test/从0全量验证报告-20261123.md`（主理人已更正基线因果）
- `config/codex-config.toml` / `codex-config.generated.toml` / `codex-config.windows.toml`
- `demo/mount_to_codex.sh`（Linux）/ `demo/mount_to_codex.ps1`（Windows）
- `04-test/codex挂载-实现记录.md`（Linux）/ `04-test/codex挂载-Windows实现记录.md`
- `FINAL10-从0全量验证与codex挂载交付报告.md`（本报告）
