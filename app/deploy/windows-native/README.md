# neuro-brain Windows 原生满血部署（零 Docker / 零虚拟化）

> **如实标注**：本套脚本在 **Linux 沙箱生成**，`.ps1` 本体**未在 Windows 实机运行**。
> 已做的静态校验：PowerShell 语法结构与 5.1 兼容性人工复核；两个内嵌 Python 探针
> 直接复用 `demo/selftest_windows.ps1` 中已在 Linux 临时库冒烟通过的版本。
> **首次 Windows 运行的真实输出为准**，尤其「零 Key 满血」是否达成取决于离线模型
> 补丁在原生 pip 版上的移植效果，需首跑确认（详见末节风险）。

---

## 1. 与 Docker 方案的本质区别

| 维度 | Docker 方案（`docker/docker-compose.full.yml`） | 本原生方案 |
|------|-----------------------------------------------|-----------|
| 运行形态 | 6 个容器 + 虚拟网络 `neuro-net` | 5 个**本机进程** + 本机端口 |
| 虚拟化 | 需要 Docker Desktop / WSL2 / Hyper-V | **完全不需要**，零镜像零虚拟化 |
| 隔离方式 | 容器文件系统 / 网络命名空间 | 4 个独立 venv + 根 venv 做依赖隔离 |
| 编排层 | `orchestrator/config.py` | **零改动**（同样连 8888/8765/8001 三个 HTTP 端点） |
| 数据落地 | Docker named volumes | 各引擎在本机用户目录（hindsight 内置 pg0；Neo4j/Qdrant 用安装目录） |
| 启动命令 | `docker compose up -d` | `start_native.ps1`（Start-Process 后台 + PID + 日志） |

**可行基石**：编排器只认三个 HTTP 端口，不关心对面是容器还是原生进程
（`orchestrator/config.py:85-88`）。所以业务代码一行都不用改，只需在本机把
hindsight/lore/mos 三个 HTTP 服务拉起来。

---

## 2. 服务与 venv 映射表

| 服务 | 原生实现 | 端口 | 解释器 / 程序 | PID 与日志 |
|------|----------|------|--------------|-----------|
| Neo4j | 官方 Windows zip（community 5.x） | 7687 (bolt) | `C:\neo4j\bin\neo4j.bat console` | `.pids\neo4j.pid` / `logs\neo4j.*.log` |
| Qdrant | 官方单 exe | 6333 (HTTP) | `C:\qdrant\qdrant.exe` | `.pids\qdrant.pid` / `logs\qdrant.*.log` |
| hindsight | `pip install hindsight-api` 控制台脚本 | 8888 | `.venvs\hindsight\Scripts\hindsight-api.exe` | `.pids\hindsight.pid` |
| lore | `pip install "lore-sdk[server,solo,mcp]==1.4.2"` + uvicorn | 8765 | `.venvs\lore\Scripts\python.exe -m uvicorn lore.server.app:app` | `.pids\lore.pid` |
| mos | `MemoryOS==2.0.33` + 锁定依赖 + uvicorn | 8001 | `.venvs\mos\Scripts\python.exe -m uvicorn memos.api.server_api:app` | `.pids\mos.pid` |
| orchestrator（MCP） | `pip install -e .` + `mcp` | stdio | `.venvs\orchestrator\Scripts\python.exe` | 由 codex 拉起 |
| codex 挂载兼容 | 根 `.venv`（`demo/mount_to_codex.ps1` 硬编码路径） | - | `.venv\Scripts\python.exe` | - |

共 **5 个 venv**：`.venvs\hindsight`、`.venvs\lore`、`.venvs\mos`、`.venvs\orchestrator`，
外加项目根 `.venv`。独立 venv 的必要性：lore 与 lore-kb 包名冲突、mos 依赖树会污染编排层。

---

## 3. 目录结构（本次新增，均为新文件）

```
deploy/windows-native/
├── setup_native.ps1      # 步骤1：建 venv、装依赖、下模型、打印 Neo4j/Qdrant 指引
├── start_native.ps1      # 步骤2：起 5 个服务、记 PID/日志、轮询 health；-Stop 停服
├── selftest_native.ps1   # 步骤3：6 项原生口径自检 + 汇总表 + 退出码
└── README.md             # 本文件
04-test/Windows原生满血部署-实现记录.md   # 设计/移植/差异/边界/可推翻点

运行后生成（脚本可重建，可安全删除）：
.venvs\                   # 4 个独立 venv
.venv\                    # codex 挂载兼容 venv
models\minilm-onnx\       # 离线 ONNX 模型（hindsight 与 lore 共用）
.pids\*.pid               # 进程 PID
logs\*.out.log / *.err.log# 服务日志
```

**绝不改动**：`orchestrator/` 下任何 `.py`、`demo/` 现有脚本、`docker/`、`data/`、
`obsidian-vault/`。

---

## 4. 前置条件

- Windows 10/11 + **PowerShell 5.1**（系统自带 `powershell.exe` 即可，无需装 PS7）。
- **Python 3.11** 优先（`py -3.11` 启动器可用最佳；3.10/3.12 也可尝试）。安装时勾选 Add to PATH。
- 网络：首次装 pip 包与下载模型需联网；脚本用阿里 pypi 镜像与 hf-mirror 加速。
- **Neo4j**（手动装，脚本只给指引）：
  - `winget install Neo4j.Neo4j`
  - 或下载 `neo4j-community-5.26-windows.zip` 解压到 `C:\neo4j`
  - 首次启动前设初始密码：`C:\neo4j\bin\neo4j-admin dbms set-initial-password <LOCAL_NEO4J_PASSWORD>`
- **Qdrant**（手动装）：下载 `qdrant-x86_64-pc-windows-msvc.zip`，解压得 `qdrant.exe`
  放到 `C:\qdrant\qdrant.exe`（单 exe，HTTP 6333，无需安装）。
- （可选）codex CLI：用于 MCP 挂载与自检第 4 项；未装可加 `-SkipMount`。

> 若 Neo4j/Qdrant 装在别处，用参数覆盖：
> `-Neo4jHome 'D:\neo4j' -QdrantExe 'D:\qdrant\qdrant.exe'`。

---

## 5. 三步走（在项目根打开 PowerShell）

```powershell
# 步骤 1：环境准备（建 venv、装依赖、下模型）
powershell -ExecutionPolicy ByPass -File .\deploy\windows-native\setup_native.ps1

# 步骤 2：启动五个原生服务（轮询 8888/8765/8001 健康）
powershell -ExecutionPolicy ByPass -File .\deploy\windows-native\start_native.ps1

# 步骤 3：原生部署自检（把完整输出贴回主理人）
powershell -ExecutionPolicy ByPass -File .\deploy\windows-native\selftest_native.ps1

# 步骤 4：把 MCP 挂到 codex（复用现有脚本，无需改动）
powershell -ExecutionPolicy ByPass -File .\demo\mount_to_codex.ps1
codex mcp list
```

常用变体：

```powershell
# 已手动放好模型，跳过下载
setup_native.ps1 -SkipModelDownload
# 未装/未挂载 codex，只测核心 5 项
selftest_native.ps1 -SkipMount
# 停止所有已记录 PID 的服务
start_native.ps1 -Stop
```

---

## 6. 离线模型说明（零 Key 的关键）

补丁来源是 `docker/Dockerfile.hindsight` 与 `Dockerfile.lore`：无 LLM Key 时，
用 **23MB 量化 MiniLM-L6-v2 ONNX**（`Xenova/all-MiniLM-L6-v2`，dim=384）+ `LLM=none`
的 chunks-only 模式 + RRF reranker 跑通 hindsight；lore 则预置同款模型并关闭所有 LLM 特性。

- 模型落地：`models\minilm-onnx\`，hindsight 与 lore **共用同一份**。
- 加速：脚本内设置 `HF_ENDPOINT=https://hf-mirror.com`。
- 需 5 个文件：`onnx/model_quantized.onnx`、`config.json`、`tokenizer.json`、
  `tokenizer_config.json`、`vocab.txt`。
- 手动放置（`-SkipModelDownload`）：按上面文件名放进 `models\minilm-onnx\` 即可。
- 版本锁：hindsight venv 强制 `transformers==4.46.3` + `tokenizers==0.20.3`
  （镜像里自带 0.23.3 与 transformers 4.x 冲突，原生版同样锁死）。
- mos 离线 tokenizer：`setup_native.ps1` 会把 `memos/api/config.py` 中
  `"tokenizer_or_token_counter": "gpt2"` 改成 `"character"`（chonkie 内置，零网络）。

---

## 7. 常见问题

| 现象 | 原因 / 处理 |
|------|------------|
| `hindsight-api.exe` 未生成 | pip 装 hindsight-api 失败；换网络或手动 `pip install hindsight-api`。也可在 start 脚本里改用 `python -m hindsight_api`（若能导入）。 |
| lore 启动报数据库连接失败 | **Docker 版有 `lore-db`(pgvector) 容器，本 5 服务方案未含它**。原生版需本机 PostgreSQL+pgvector，并设 `LORE_DATABASE_URL=postgresql://lore:lorepass@localhost:5432/lore`；或确认 lore 1.4.2 的 `solo` extra 是否提供内置存储后去掉 `DATABASE_URL`。这是首要「可推翻点」。 |
| mos 启动报 gpt2 下载失败 | tokenizer 补丁未生效；重跑 setup 的 mos 补丁步，检查 `memos\api\config.py` 是否含 `character`。 |
| Neo4j 7687 连不上 | 首次启动需先 `neo4j-admin dbms set-initial-password <LOCAL_NEO4J_PASSWORD>`；密码与 `start_native.ps1` 里的 `NEO4J_PASSWORD` 保持一致。 |
| 8888/8765/8001 非 200 | 看 `logs\*.err.log`；引擎首次冷启动较慢，start 脚本已轮询 60 秒。 |
| codex 挂载看不到 neuro-brain | 先跑 `demo/mount_to_codex.ps1`；它使用根 `.venv\Scripts\python.exe`，setup 已保证该 venv 存在。 |
| 零污染失败 | 探针疑似写了生产库；立即停用并贴回输出，**不要手动改 `data/`**。 |
| PowerShell 执行被拦截 | 用 `-ExecutionPolicy ByPass -File`；不要改系统策略。 |

---

## 8. 如何切回 Docker 方案

原 Docker 方案**完整保留**，随时可切回：

```powershell
# 先停原生服务
powershell -ExecutionPolicy ByPass -File .\deploy\windows-native\start_native.ps1 -Stop
# 再按原文档构建/启动自构建镜像与原 compose
docker compose -f docker/docker-compose.full.yml up -d
```

切回后 `orchestrator/config.py` 无需任何改动（三端点 URL 相同）。
两套方案的数据目录彼此独立，互不覆盖。

---

## 9. 实测边界与风险（首跑前必读）

1. **未实机验证**：脚本在 Linux 沙箱生成，未在 Windows 实机运行；PowerShell 5.1
   的 Start-Process 环境变量继承、`-RedirectStandardOutput/-RedirectStandardError`
   并行写文件、中文编码等均需首跑确认。
2. **零 Key 满血是「待确认」而非「已保证」**：三个引擎的官方 pip 版能否等价于
   容器里的离线补丁，取决于 (a) hindsight-api 是否接受 `ONNX_*` 环境变量并吃到
   23MB 模型，(b) lore 的 `solo` extra 是否真能脱离 pgvector，(c) mos 的
   `character` tokenizer 补丁是否覆盖全部调用路径。**任一不成立即需按日志补补丁**。
3. **Neo4j 进程停止**：`-Stop` 杀的是 `neo4j.bat` 的 cmd 包装 PID，可能残留 java
   子进程；如 7687 仍占用，用 `neo4j.bat stop` 或任务管理器结束 java.exe。
4. **codex 的环境变量**：`start_native.ps1` 设置的 `NEURO_ENABLE_*` / URL 仅在其
   进程作用域有效；若要让 codex 拉起的 MCP 也启用引擎，需把这些变量写进 codex
   `config.toml` 的 `[mcp_servers.neuro-brain.env]`（或用系统环境变量持久化）。

完整设计取舍与「可推翻点」见 `04-test/Windows原生满血部署-实现记录.md`。
