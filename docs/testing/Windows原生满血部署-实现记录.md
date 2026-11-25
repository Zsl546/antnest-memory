# Windows 原生满血部署 · 实现记录

> 状态：**方案与脚本已落盘，未在 Windows 实机运行**。本记录给出设计依据、移植映射、
> 差异取舍与可推翻点，供主理人与用户首跑后据此判定「零 Key 满血」是否达成。
>
> 交付物：`deploy/windows-native/{setup_native.ps1, start_native.ps1, selftest_native.ps1, README.md}`。
> 本轮只新增文件，未改 `orchestrator/`、未改 `demo/`、未改 `docker/`、未碰 `data/` 与 `obsidian-vault/`。

---

## 1. 方案设计：HTTP 解耦是可行基石

用户明确决定不要 Linux 镜像、不要 Docker/WSL/Hyper-V，要在 Windows 本机原生跑全部引擎。

关键事实（已核查，无需重新调研方向）：编排器通过 HTTP 调三个引擎，配置在
`orchestrator/config.py:85-88`：

| 配置项 | 默认值 |
|--------|--------|
| `hindsight_url` | `http://localhost:8888` |
| `lore_url` | `http://localhost:8765` |
| `mos_url` | `http://localhost:8001` |

`Config.degraded()` 仅由 `NEURO_ENABLE_HINDSIGHT / LORE / MOS` 三个开关决定，与
「对面是容器还是原生进程」无关。**因此编排层零改动**：只要在本机这三个端口上
提供等价的 HTTP 服务，编排器行为与 Docker 版完全一致。这是整套原生方案的立足点。

由此推出三步走流水线：

```
setup_native.ps1（建 venv / 装依赖 / 下离线模型）
        ↓
start_native.ps1（起 5 个原生进程 / 记 PID / 轮询 health）
        ↓
selftest_native.ps1（6 项自检 / 汇总表 / 退出码）
        ↓
demo/mount_to_codex.ps1（现有脚本，挂载 MCP 到 codex）
```

---

## 2. 五服务原生化映射表

| 服务 | Docker 形态 | 原生形态 | 端口 | 隔离手段 | 数据落点 |
|------|------------|----------|------|----------|----------|
| hindsight | `neuro-hindsight-full` 镜像（自定义 ONNX 补丁）+ 内置 pg0 | `pip install hindsight-api` 控制台脚本 `--host 127.0.0.1 --port 8888` | 8888 (+UI 9999) | `.venvs\hindsight` | 内置嵌入式 pg0（用户目录） |
| lore | `lore-ready` 镜像 + `lore-db`(pgvector) 容器 | lore-sdk 1.4.2 + uvicorn，`DATABASE_URL` 指向本机 pgvector | 8765 | `.venvs\lore` | 外部 PostgreSQL/pgvector（见 §5 风险） |
| mos | `neuro-mos-full` 镜像 | `MemoryOS==2.0.33` + 锁定依赖 + uvicorn | 8001 | `.venvs\mos` | Neo4j + Qdrant |
| Neo4j | `neo4j:5.26-community` 容器 | 官方 Windows zip / winget | 7687 bolt | 进程 | 安装目录 data\ |
| Qdrant | `qdrant/qdrant` 容器 | 官方单 exe | 6333 HTTP | 进程 | 安装目录 storage\ |
| （编排器 MCP） | 容器外宿主 Python | 根 `.venv` + orchestrator venv | stdio | 2 个 venv | `~/.neuro-brain/` |

三前端引擎的原生安装命令（已联网核查官方口径）：

- hindsight：`pip install hindsight-api` → `hindsight-api --host 127.0.0.1 --port 8888`
  （自带嵌入式 pg0 PostgreSQL，官方支持 Windows；亦有 slim 版，适合自带 embedding/reranker/DB 的场景）。
- lore：`pip install "lore-sdk[server,solo,mcp]==1.4.2" httpx==0.28.1 uvicorn` →
  `python -m uvicorn lore.server.app:app --host 0.0.0.0 --port 8765`。
- mos：`pip install --no-deps MemoryOS==2.0.33` 再按依赖清单逐项装 →
  `python -m uvicorn memos.api.server_api:app --host 0.0.0.0 --port 8001`。

---

## 3. 离线补丁移植说明（零 Key 的核心）

逐条对照 Dockerfile 里的补丁，给出 Windows 等价做法：

### 3.1 hindsight（`docker/Dockerfile.hindsight`）

| 容器里的做法 | 原生等价做法 | 位置 |
|-------------|-------------|------|
| `--target` 到镜像 venv 强制 `transformers==4.46.3` + `tokenizers==0.20.3`（镜像自带 0.23.3 与 transformers 4.x 冲突） | hindsight venv 内 `pip install transformers==4.46.3 tokenizers==0.20.3` 覆盖 | `setup_native.ps1` 步骤 2 |
| hf-mirror 下载 `Xenova/all-MiniLM-L6-v2` 的 5 文件到 `/opt/models/minilm-onnx` | 设 `HF_ENDPOINT=https://hf-mirror.com`，用 `huggingface_hub.hf_hub_download` 下到 `models\minilm-onnx\` | `setup_native.ps1` 步骤 3 |
| `LLM_PROVIDER=none` + `EMBEDDINGS_PROVIDER=onnx` + `RERANKER_PROVIDER=rrf` + `DIMENSIONS=384` 等 | 同名环境变量在启动 hindsight 前写入 Process 作用域（子进程继承） | `start_native.ps1` |
| 23MB 量化 ONNX（`onnx/model_quantized.onnx`），dim=384 | 同一份模型目录同时供 lore 使用 | 共享 `models\minilm-onnx\` |

**差异风险**：容器是「在 hindsight 自带 venv 里精准落补丁」；原生是「pip 装的发行版 +
环境变量」。若 hindsight-api 的 pip 版不读这些 `HINDSIGHT_API_EMBEDDINGS_ONNX_*`
变量，或 ONNX provider 需要额外 `onnxruntime` 依赖未被自动安装，则 LLM=none 下
embedding 会失败 → 需按 `logs\hindsight.err.log` 补装依赖或改用 `-slim` 发行版。

### 3.2 lore（`docker/Dockerfile.lore`）

| 容器里的做法 | 原生等价做法 |
|-------------|-------------|
| `lore-sdk[server,solo,mcp]==1.4.2` + `httpx==0.28.1` + `uvicorn` | 同版本同组合装进 `.venvs\lore` |
| 模型预置到 `~/.lore/models/all-MiniLM-L6-v2/` 与 `-code/`（复用 MiniLM，dim=384） | 原生版统一指向共享 `models\minilm-onnx\`；若 lore 硬编码读 `~/.lore/models/`，需把该目录复制/软链过去（首跑确认） |
| `LORE_ENRICHMENT_ENABLED / FACT_EXTRACTION / CLASSIFY / KNOWLEDGE_GRAPH / GRAPH_EXTRACTION_ENABLED = false`、`LORE_LLM_API_KEY=""`、`HF_HUB_OFFLINE=1` | 全部同名环境变量写入启动进程 |
| 不走 bootstrap（避免联网下模型），直接 serve | 直接 `uvicorn lore.server.app:app` |

**差异风险**：容器版 compose 另起 `lore-db`(pgvector) 并在 `DATABASE_URL` 里指向它；
本 5 服务方案未含第 6 个原生 PostgreSQL。原生 `start_native.ps1` 默认把
`DATABASE_URL` 指到 `localhost:5432`，并允许 `LORE_DATABASE_URL` 覆盖。
lore 1.4.2 的 `solo` extra 是否提供内置存储是**首要可推翻点**（见 §6）。

### 3.3 mos（`docker/Dockerfile.mos`）

| 容器里的做法 | 原生等价做法 |
|-------------|-------------|
| `pip install --no-deps MemoryOS==2.0.33`，再逐项装锁版本依赖（绕开 pip 回溯地狱） | 同样两步走，依赖清单逐项照抄（pydantic 2.x / transformers 4.46.3 / tokenizers 0.20.3 / huggingface_hub 0.36.2 / fastapi 0.115.14 / starlette 0.41.3 / qdrant-client / neo4j 等） |
| `sed -i 's/"tokenizer_or_token_counter": "gpt2"/...="character"/g' .../memos/api/config.py` | 内嵌 Python 脚本 `import memos.api.config` 定位 `__file__`，字符串替换 `gpt2 → character` 后写回（UTF-8），兼容 Windows 路径 |
| `NEO4J_URI=bolt://<容器>:7687`、`QDRANT_URL=http://<容器>:6333`、`EMBEDDING_DIMENSION=1536` | 把主机名换成 `localhost`；密码与 Neo4j 初始密码一致（`<LOCAL_NEO4J_PASSWORD>`） |
| `ENABLE_INTERNET=false`、`HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1` | 同名环境变量写入启动进程 |

---

## 4. 与 Docker 版的差异与取舍

| 取舍点 | 选择 | 理由 |
|--------|------|------|
| 隔离粒度 | venv 而非容器 | 用户硬性要求零虚拟化；venv 足以隔开 lore/lore-kb 与 mos 依赖树 |
| 数据库 | 保留 Neo4j/Qdrant 原生装；lore-db 需用户另装 pgvector | Neo4j/Qdrant 有官方 Windows 单文件发行；pgvector 无同等一键 Windows 包，故不代装、只给指引与环境变量覆盖口 |
| 密钥 | 全程零 Key | 与容器版一致的 LLM=none / 离线 tokenizer / 本地 ONNX 路线；OPENAI_API_KEY=EMPTY 仅为占位 |
| 编排层 | 零改动 | HTTP 端点未变，`orchestrator/` 一个字节都不动 |
| 进程管理 | Start-Process + PID 文件 + 日志 | Windows 无 compose；5.1 无 `-Environment`，故用 Process 作用域 env 继承 |
| 停止 | `-Stop` 按 PID 杀 | 简单可审计；Neo4j 可能残留 java 子进程，文档已注明用 `neo4j.bat stop` 兜底 |
| 数据 | 各引擎本机目录，与 Docker volumes 隔离 | 两套方案可并存、互不覆盖；切回 Docker 不改编排层 |

---

## 5. 自检口径（相对 `demo/selftest_windows.ps1` 的改动）

沿用 6 项结构与全部临时库/零污染铁律（`NEURO_DB_PATH` 指向 `$env:TEMP`、
`finally` 清理、`data/` 前后哈希），仅把「容器口径」换成「原生口径」：

1. **venv 与依赖**：检查 5 个 venv 关键模块可导入（hindsight/huggingface_hub、
   lore.server.app、memos.api.config、mcp+orchestrator.brain、根 .venv 的 mcp）。
2. **原生服务**：读 `.pids\*.pid` 逐个查 `Get-Process`，再探 8888/8765/8001 health。
3. **MCP 握手**：仍发 `initialize` + `notifications/initialized` + `tools/list`，
   判定 11 工具（7 基础 + 4 守护 `neuro_guard_*`）、无 `AttributeError`；解释器换成
   orchestrator venv 的 python。
4. **codex 挂载**：`codex mcp list` 含 neuro-brain 且非 disabled；`-SkipMount` 可跳。
5. **并发零漏记**：临时库 20×20=400 并发写 + RLock 竞态，期望 400/0、1+19/0、integrity=ok。
6. **零污染**：`data/` 组合哈希前后一致。

---

## 6. 实测边界（未实机验证）与可推翻点

### 6.1 实测边界

- 脚本在 **Linux 沙箱生成，未在 Windows 实机运行**。仅做静态校验：PowerShell 5.1
  语法/参数兼容性人工复核；两个内嵌 Python 探针直接复用已验证版本。
- 未验证项包括：Windows 路径分隔符与中文编码、`Start-Process` 对 `.bat` 的 PID 语义、
  两个重定向日志文件同时写入、pip 离线镜像在 Windows 的行为、各引擎 pip 发行版
  对环境变量的真实响应。

### 6.2 可推翻点（首跑按此顺序排查）

1. **hindsight pip 版是否吃 ONNX 环境变量**（最大风险）：若 `LLM=none` 下 embedding
   初始化失败 → 补装 `onnxruntime`，或换 `hindsight-api-slim`，或改用官方 Windows
   二进制发行。失败则「hindsight 零 Key」不成立。
2. **lore 是否真能脱离 pgvector**：若 1.4.2 `solo` extra 不含内置存储且本机无
   pgvector，则必须安装 PostgreSQL+pgvector 并把 `LORE_DATABASE_URL` 指过去；
   否则「5 服务原生」需扩成「6 服务原生」。
3. **lore 模型路径**：若 lore 硬编码从 `~/.lore/models/` 加载而非读共享目录，
   需把 `models\minilm-onnx\` 复制/软链到 `~/.lore/models/all-MiniLM-L6-v2(+ -code)/`。
4. **mos tokenizer 补丁覆盖面**：`gpt2 → character` 只改了 `memos/api/config.py`；
   若其他模块另有硬编码或 `character` 在该 chonkie 版本不可用，联网下载会复活。
5. **Python 版本**：hindsight-api / lore-sdk 1.4.2 在 3.10/3.12 的兼容性未验证；
   首选 3.11。
6. **codex 挂载 env**：`start_native.ps1` 的 `NEURO_ENABLE_*` 只在自身进程有效；
   要让 codex 拉起的 MCP 启用三引擎，须把这些变量写进 codex config.toml 的
   `[mcp_servers.neuro-brain.env]` 或系统环境变量持久化。

**判定口径**：首跑后跑 `selftest_native.ps1`，若 6 项全 PASS（或仅 codex 项 SKIP），
且三引擎 health 200、11 工具可见、data 零污染，则可认为「零 Key 满血」在原生方案
达成；任一引擎因上述风险点无法离线启动，即按对应可推翻点补补丁或回退 Docker 方案
（`docker/docker-compose.full.yml` 完整保留）。
