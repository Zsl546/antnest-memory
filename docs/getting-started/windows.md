# neuro-brain · Windows 快速开始（给本地 agent 的入口指引）

> 这份文档是**新会话 agent 的入口**：拿到本源码包后，从零到跑通验证，照本文顺序执行即可。
> 目标：在 Windows 本机恢复源码 → 起环境 → 挂载 codex → 跑自检 → 把结果回传诊断。
> 生成时间：2026-11-23；源码包在 Linux 沙箱打包，**Windows 侧脚本未在实机运行**，以首次真实输出为准。

---

## 0. 给 agent 的一句话任务

> 在这台 Windows 上恢复 neuro-brain 源码包，建 venv 装依赖，用 Docker Desktop 起 6 容器，
> 跑 `demo\selftest_windows.ps1` 自检，把**完整输出原样回传**。不要改产品代码；有失败项先回报，等远程诊断。

---

## 1. 前置条件（缺哪项先装哪项）

| 项 | 版本/要求 | 安装/确认 |
|---|---|---|
| Python | 3.11（3.10+ 亦可） | `py -3.11 --version` |
| Docker Desktop | 已启动、能跑 Linux 容器 | 任务栏图标为 Running |
| codex CLI | 可选（挂载项需要） | `powershell -c "irm https://chatgpt.com/codex/install.ps1 \| iex"` |
| PowerShell | 5.1（系统自带即可） | `$PSVersionTable.PSVersion` |

无 LLM Key 属正常降级，不影响验证。

---

## 2. 恢复源码 + 建环境

```powershell
# 2.1 解压（假设包在当前目录，解压到 C:\neuro-brain；换盘符自行调整）
Expand-Archive -Path .\neuro-brain-windows-ready-20261123-234605.zip -DestinationPath C:\neuro-brain

# 2.2 建虚拟环境 + 装 MCP SDK（备份排除了 .venv，必须重建）
cd C:\neuro-brain
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install mcp

# 2.3 起 6 容器（编排全用命名卷，Windows 可直接用，无需改路径）
cd docker
docker compose -f docker-compose.full.yml up -d
cd ..

# 2.4 校验包完整性：把输出与「交付消息中给出的 SHA256」比对
Get-FileHash .\neuro-brain-windows-ready-20261123-234605.zip -Algorithm SHA256
# 注：包内文档自身也在包里，故此处不写死 SHA（会自引用）；以交付消息为准。
```

> 若 `py` 命令不存在，用 `python --version` 确认，把上面 `py -3.11` 换成对应可执行名。

---

## 3. 挂载 codex（可选但推荐）

```powershell
# 默认守护入口（7 业务工具 + 4 守护工具 = 11 工具）
powershell -ExecutionPolicy ByPass -File .\demo\mount_to_codex.ps1

# 确认挂载：应列出 neuro-brain 且状态 enabled
codex mcp list
```

- 若 codex 版本对 `--env` / `-m` 参数解析报错，改用备选：
  `powershell -ExecutionPolicy ByPass -File .\demo\mount_to_codex.ps1 -UseTomlEdit`
- 只想要 7 基础工具（不要守护），改配置模板入口为 `-m orchestrator.mcp_server`（见 `config/codex-config.windows.toml` 注释）。

---

## 4. 跑自检（核心验证，约 30 秒–1 分钟）

```powershell
# 完整 6 项
powershell -ExecutionPolicy ByPass -File .\demo\selftest_windows.ps1

# 未装/未挂载 codex 时，跳过挂载项只测核心 5 项
powershell -ExecutionPolicy ByPass -File .\demo\selftest_windows.ps1 -SkipMount

# 项目不在 C:\neuro-brain 时
powershell -ExecutionPolicy ByPass -File .\demo\selftest_windows.ps1 -ProjectRoot '你的路径'
```

### 6 个检查项

| # | 项 | 通过标准 |
|---|---|---|
| 1 | 环境 | codex / venv python / mcp / PS 版本就绪 |
| 2 | 容器/端口 | 6 容器 + 8888/8765/8001 三端点 200 |
| 3 | **MCP 握手 + 11 工具** | 工具数=11（含 4 个 `neuro_guard_*`），无 `AttributeError` |
| 4 | codex 挂载 | `codex mcp list` 含 neuro-brain 且非 disabled |
| 5 | **并发零漏记（Windows 关键）** | 临时库 400 写：`stored=400 / error=0 / integrity=ok` |
| 6 | 零污染 | `data/` 前后哈希一致 |

**零污染设计**：所有探针写 `%TEMP%` 临时库，生产 `data/` 只读哈希，`finally` 强制清理。可放心跑。

---

## 5. 回传结果（闭环的关键）

把终端里 `========== 自检汇总 ==========` 前后的**整段输出**（每项 `[通过]/[失败]/[跳过]` + 关键数字 + 末尾汇总表 + 退出码）原样复制，贴回给主理人。

- 主理人从第 1 项环境信息（python 路径是否 `C:\...\Scripts\python.exe`、PS 版本）确认是否真在 Windows 跑。
- 哪里红，主理人给精确修复指令，本地 agent 改完重跑，直到全绿。

---

## 6. 诚实边界（不夸大）

- **Windows 侧脚本未在实机运行**：`.ps1` 在 Linux 沙箱静态编写，做过 TOML 解析校验、括号配平、内嵌探针语法编译与并发业务数字冒烟，但真实 Windows 首跑为准。
- **两个只能在 Windows 复测的风险**：① SQLite WAL 在 Windows 的文件锁语义（第 5 项专测）；② codex 对 `--env` / `--` 后 `-m` 的参数解析（异常走 `-UseTomlEdit`）。
- **核心 Python 源码跨平台**：无 `fcntl`/`SIGKILL`/`chmod` 等 Unix 专属调用，路径用 `pathlib`/`expanduser`，`~/.neuro-brain` 会解析到 `C:\Users\<你>\.neuro-brain`。

---

## 7. 更多细节文档

- `04-test/自检脚本-Windows用法.md` — 自检脚本逐项说明、失败项处理
- `04-test/codex挂载-Windows实现记录.md` — 挂载差异、命令、可推翻点
- `备份清单与恢复说明.md` — 备份内容清单与恢复步骤
- `AGENTS.md` — 系统全局指令（7 基础 + 4 守护工具口径）
