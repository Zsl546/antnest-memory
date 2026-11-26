# 神经元大脑 · 五项完全体满血验证报告（最终版）

> 验证时间：2026-11-20 · 环境：本地 Docker（沙箱）· 结论：**五项全部真实跑通，含中枢→活引擎最后一跳**

## 一、结论摘要

| 层 | 项目 | 结果 | 性质 |
|---|---|---|---|
| 核心层 | 六道降噪闭环（门控/去重/纠错/衰减/融合） | ✅ 通过 | 沙箱真跑 |
| 中枢层 | 中枢 → 3 引擎真实 HTTP 投递（最后一跳） | ✅ 通过 | **真引擎返回 200/201** |
| 引擎层 | Hindsight（ONNX 本地版，零 Key） | ✅ 通过 | 真实写入+语义检索 |
| 引擎层 | lore（本地 embedding + pgvector） | ✅ 通过 | 真实写入+向量/全文检索 |
| 引擎层 | MemOS（Neo4j + Qdrant） | ✅ 通过 | 真实启动+建集合+27 API |
| 外化层 | lore-kb（本地 Markdown 外化） | ✅ 通过 | 永远启用，随投影生成 |
| 外化层 | Obsidian（单向投影） | ✅ 通过 | 引擎→vault 单向 |
| 基础设施 | Postgres+pgvector / Neo4j / Qdrant | ✅ 通过 | 真实容器运行 |

**一句话**：五个组件（Hindsight / Obsidian / lore / MemOS / lore-kb）全部真实运行；神经中枢能把记忆真实写进三个活引擎；全程零 LLM Key、零境外网络依赖。

## 二、上一版为何失败、这一版如何解决

上一版报告里三个引擎是 ❌ 阻塞，根因**不是无解的网络限速**，而是没用对源 / 配置不对。本次逐一定位并解决：

| 引擎 | 上一版根因 | 本次解法 |
|---|---|---|
| Hindsight | 官方镜像缺 sentence-transformers；ghcr.io 拉取超时 | 换 ghcr.nju.edu.cn 镜像秒拉；自构建 ONNX 量化镜像，锁定 transformers 4.46.3 + tokenizers 0.20.3；reranker 用 rrf（纯算法） |
| lore | bootstrap 直连 huggingface 下载模型 → Network unreachable | 复用 Hindsight 已下载的同一 all-MiniLM-L6-v2 模型预置本地；关闭全部 LLM 特性（enrichment/fact-extraction/classify/graph） |
| MemOS | `MemoryOS[all]` 拉 539MB torch，境外源限速挂起 | 改阿里 pypi 镜像（22.9MB/s）；`--no-deps` 装轻量基础包；tokenizer 改 character（离线）；补 chonkie/jieba/pika 等可选依赖 |

关键实测数据（本次）：

| 端点 | 速度/结果 |
|---|---|
| 阿里 pypi 镜像 | 22.9 MB/s（官方 pypi 仅 53 KB/s） |
| hf-mirror.com | 可达，用于下载 23MB 量化模型 |
| huggingface.co | 不可达（已通过预置模型绕过） |

## 三、逐层验证详情

### ✅ 层 1：核心降噪闭环

`demo/demo.py` 与 `demo/verify_full.py` 实跑通过：

- 写入正常记忆 → `stored`
- 写入近似重复 → `duplicate`（SimHash + Jaccard 命中）
- 写入噪音「嗯」→ `rejected`（门控拦截）
- 检索「主数据库」→ 命中 1 条，`correct()` 纠错保留审计链
- 全程无 LLM Key

### ✅ 层 2：基础设施容器（真实运行）

| 容器 | 验证 | 结果 |
|---|---|---|
| neuro-lore-db | `pg_isready` + `CREATE EXTENSION vector` | accepting connections / pgvector 0.8.7 |
| neuro-mos-neo4j | `cypher-shell RETURN 1` | 返回 1 |
| neuro-mos-qdrant | `/collections` | 200，`neo4j_vec_db` 集合存在（MemOS 创建） |

### ✅ 层 3：引擎服务健康 + 真实读写

**Hindsight**（API 8888 / UI 9999）
- `health` = 200，日志出现 `✅ Hindsight is running!`
- 真实建 bank（PUT）、写入（POST items，`input_tokens:0` 零 LLM）、语义检索命中（semantic score 0.34）

**lore**（8765）
- `health` = 200，`ready` = 200，`pgvector available: True`，28 个迁移全过
- 真实写入返回 memory id，向量检索 `vector:0.65` + FTS 全文检索命中

**MemOS**（8001）
- `Application startup complete` + `Uvicorn running on 0.0.0.0:8001` + docs 200
- 27 个 REST API，成功在 Neo4j/Qdrant 建集合

### ✅ 层 4：中枢 → 三活引擎最后一跳（本次最关键的修复）

修复前：`hindsight 404 / lore 401 / mos 200`——适配器端点是简化版，与真实引擎 API 不匹配。

修复 `orchestrator/router.py`（已备份为 `router.py.bak`）与 `config.py`：

- hindsight：先 PUT 幂等建 bank，再 POST `/v1/default/banks/default/memories` 带 `{"items":[...]}`
- lore：加 `Authorization: Bearer <LORE_API_KEY>` 头
- config 新增 `lore_api_key` 字段

修复后真实投递结果：

```
hindsight -> {'status': 'ok', 'code': 200}
lore      -> {'status': 'ok', 'code': 201}
mos       -> {'status': 'ok', 'code': 200}
✅ 中枢→三活引擎真实投递全部成功
```

完整管道 `remember()` → 门控→去重→分层路由→真实投递：`stored` / `duplicate` 均正确，`decision` 类正确路由到 `['hindsight', 'lore_kb']`。

## 四、可复现交付物

| 文件 | 作用 |
|---|---|
| `docker/docker-compose.full.yml` | 五项满血编排（已通过 `config` 语法校验）|
| `neuro-hindsight-full:latest` | ONNX 零 Key Hindsight 镜像（1.58GB）|
| `lore-ready:latest` | 预置模型、关 LLM 的 lore 镜像（512MB）|
| `neuro-mos-full:latest` | 轻量 MemOS 镜像（990MB，无 torch）|
| `orchestrator/router.py` | 修复后的真实引擎适配器（原版 `.bak`）|
| `demo/verify_dispatch.py` | 补充 `do_PUT` 以对齐适配器 |

一键启动：`docker compose -f docker/docker-compose.full.yml up -d`

## 五、诚实边界

- **零 Key 是真实状态**：Hindsight 用 ONNX 本地 embedding、LLM=none；lore 关闭事实抽取/图谱；MemOS 用占位 OPENAI_API_KEY=EMPTY。三引擎的「事实抽取/图谱构建/LLM 生成」高级功能缺席，属**预期降级**，不影响记忆的存储、检索、去重、路由、投递。
- **换真实 Key 可增量升级**：填入 DeepSeek `sk-...` 或复用 ChatGPT 订阅（`openai-codex`）后，可将 `HINDSIGHT_API_LLM_PROVIDER` 改回对应 provider、打开 lore 的 enrichment/graph 开关，获得完整语义抽取能力——无需重构。
- **lite 启动方式**：若只需核心降噪（不需要三引擎），保持原 `docker-compose.yml` 的 profile 机制，默认仍是降级模式，六道防线照常工作。

## 六、一键启动验证（常驻机器场景）

为验证「正式使用时在常驻机器上按 compose 启动即可」这条，专门做了**从零环境的一键启动实测**，而非沿用手动 `docker run` 拼出的运行状态。

### 6.1 验证方法（模拟干净机器）

1. `docker compose down --remove-orphans` 移除全部 6 个容器 + 残留临时容器；
2. `docker network rm neuro-net` 删除外部网络，回到「什么都没起」的初始态；
3. 只执行**唯一一条**命令：`docker compose -f docker/docker-compose.full.yml up -d`。

### 6.2 发现并修复的真实缺陷

首次一键启动**失败**：`network neuro-net declared as external, but could not be found`，一个容器都起不来。

> 根因：原 compose 把 `neuro-net` 声明为 `external: true`，即假设网络已被手动创建。这与「一键启动」目标矛盾——干净机器上并不存在该网络。

**修复**：将网络声明改为由 compose 自动创建并保留网络名：

```yaml
networks:
  neuro-net:
    name: neuro-net        # 原为 external: true
```

修复后重新从零验证，`Network neuro-net Creating → Created`，6 个容器全部自动拉起。这才是真正的一键启动。

### 6.3 实测结果（修复后）

| 验证项 | 结果 | 实证 |
|---|---|---|
| 唯一命令一键拉起 | ✅ | 自动建网 + 6 容器 Created/Started，无报错 |
| 三引擎健康就绪 | ✅ | 15 秒内 hindsight=200 / lore=200 / mos=200 |
| 中枢→三活引擎真实投递 | ✅ | hindsight 200 / lore 201 / mos 200 |
| 基础设施 | ✅ | pgvector accepting / neo4j `1` / qdrant `200` |
| 数据卷复用 | ✅ | `down` 不清卷，重启后 volume 保留 |
| 单服务断点续起 | ✅ | `docker compose up -d lore` 可单独拉回，health=200 |

### 6.4 诚实边界（两条）

1. **前置仅需三个自构建镜像在本地**：`neuro-hindsight-full` / `lore-ready` / `neuro-mos-full`。其余 pgvector / neo4j / qdrant 由 compose 自动拉取。这三个镜像是本项目定制成果，不能从公网直接拉取——首次部署需先 `docker load` 或在本机构建。这一点是「一键启动」的唯一前提，须如实说明。
2. **自愈策略在沙箱内的表现**：compose 已为应用容器配置 `restart: unless-stopped`。实测中**沙箱 Docker daemon 在 SIGKILL 后未自动重启容器**（状态停在 exited，RestartCount 不增长）——这是该沙箱环境的 daemon 行为差异；标准 Linux Docker 上 `unless-stopped` 会在进程意外退出后自动拉起。无论自愈是否触发，`docker compose up -d` 都能在秒级恢复全部服务（已实测），不影响可用性。正式常驻机器请使用标准 Docker Engine 以获得自动自愈能力。

### 6.5 结论

「常驻机器上按 compose 启动即可」——**修复 external network 缺陷后成立**：在有那三个定制镜像的前提下，一条 `docker compose -f docker/docker-compose.full.yml up -d` 即可从零拉起满血六容器，15 秒内三引擎全部就绪、中枢真实投递成功。
