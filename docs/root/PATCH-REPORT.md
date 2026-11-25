# 神经大脑 · 隐患修补补丁报告

> 目标：在**不改变任何现有功能与内容**的前提下，补齐结构性隐患 + 补全规划框架。
> 原则：三条铁律 —— ① 现有函数签名/返回值/阈值/工具名/端点零改动；② 纯加法（新增文件+可选参数+读取时过滤）；③ 老数据平滑迁移。
> 对照基准：`demo/.baseline.json`（修补前行为快照），全程 `--check` 验证"现有行为零改动"。
> 日期：2026-11-20

## 一、总览：8 批次全部完成

| 批次 | 隐患/框架项 | 交付 | 验收 |
|---|---|---|---|
| 0 保护网 | 防回归 | `demo/regression_baseline.py` + `.baseline.json` | ✅ 全程回归零差异 |
| 1 引擎召回 | **P0 只写不读/假融合** | `engine_reader.py` + `recall()` 追加引擎命中 | ✅ 读回 hindsight 3 / lore 3 |
| 2 写入可靠性 | **P0 非事务无补偿** | `outbox` 表 + `outbox.py` worker + `reconcile()` | ✅ 失败入队→重放→done |
| 3 幽灵记忆 | **P0 correct 不撤回引擎** | `superseded_contents()` + 读回时过滤 | ✅ 旧版本剔除/新版本保留 |
| 4 数据层 | 日志膨胀/O(N)/并发 | FTS5 + `prune_logs()` + `busy_timeout` | ✅ FTS 命中/清理接入 maintain |
| 5 成本调度 | token_budget 死配置/无调度 | `budget.py` + `scheduler.py` + cron 模板 | ✅ 预算真实裁剪/tick 正常 |
| 6 框架补全 | 多环境/双循环未编码 | `brain_hub.py` + `hub_config.py`（总大脑 Cortex） | ✅ 循环 A/B 完整落库闭环 |
| 7 部署运维 | 镜像不可重建/密钥硬编码 | 2 个 Dockerfile + `.env.full.example` + healthcheck + `backup.sh` | ✅ 一键启动+健康探测全绿 |
| 8 软约束 | 记什么靠模型自觉 | `hooks.py`（recall-before-write，默认关） | ✅ 默认关闭零影响 |

## 二、三个 P0 结构性隐患的修补实证

### 2.1 引擎"只写不读" → 读取侧闭环
原 `recall()` 只有 `rrf_fuse({"local": ...})` 单一来源，三引擎写入的记忆从不参与检索，RRF 融合形同虚设。
- 新增 `engine_reader.py`：只读适配器，实测确认并适配三引擎真实端点：
  - Hindsight `POST /v1/default/banks/default/memories/recall`
  - lore `GET /v1/search?...&scope=all`（返回字段 `hits[].title`）
  - MemOS `POST /product/search`（返回 `data.text_mem[]`）
- `recall()` 以纯加法接入：内容文本作桥接键，引擎命中boost本地候选、引擎独有内容作影子条目附加。
- 引擎读回实测：`hindsight 3 条 / lore 3 条`；任何异常吞掉并退回原状（降级安全）。

### 2.2 写入非事务 → outbox 重试 + 对账
- `remember()` 成功路径**照旧同步 dispatch**，仅当返回 error 时落 outbox（改 3 行，纯加法）。
- 实测：端口不通时 `remember()` 仍返回 `stored`（语义不变），失败投递入队 `pending:1`；修正 URL 后 `drain_once()` 重放成功置 `done`。
- `reconcile()` 只报告未完成投递的记忆 id，不自动改写记忆。

### 2.3 correct 幽灵记忆 → 读回时过滤
- `correct()` 只标记本地 `superseded`，引擎旧版本不撤回 → 采用**读取时过滤**（比写入撤回更安全）。
- 实测：旧事实内容被识别为幽灵剔除，新事实保留。

## 三、框架补全（批次6，设计文档 3.7 从设计到可运行）

- **5 环境大脑 + 第 6 实体 Cortex**：`hub_config.py` 定义 chat/decision/exec/collect/global 五环境，各独立 DB（`NEURO_HUB_DB_ROOT`）。
- **双循环 A/B**：
  - 循环 A 产出：广播锚点 → 环境按画像呈递副本+签名 → 总大脑核验（复算签名，不读库）→ RRF 融合。
  - 循环 B 落库：提炼写 pending → 回传索引 → 审核 → PASS=COMMIT / REJECT / REDISTILL。
- **隔离命门**：`status().holds_env_db_handle == False`，总大脑只持广播锚点/呈递副本/回传索引三类内存态数据，从不读环境 DB。
- **裁决权归属（遵守三件事分工宪法）**：语义裁决交给 `judge` 回调（真实场景=LLM）；无 judge 时进 `NEED_HUMAN` 交管家节点终审；**不硬编码关键词/正则做语义裁决**。
- 实测闭环：循环 A 从 decision 环境呈递 1 条→核验 1 条→融合产出；循环 B judge=PASS→COMMIT 落库（环境记忆数 2→3）。

## 四、部署加固（批次7）

- **可重建镜像**：从验证记录反推 `Dockerfile.lore`（固化 lore-sdk 1.4.2 + httpx + 模型预置）、`Dockerfile.mos`（固化 MemoryOS 2.0.33 + 版本锁 + gpt2→character patch），解决"两个镜像只有 commit 产物、换机无法重建"隐患。**现有三个镜像内容与标签均未改动**。
- **密钥外置**：compose 改用 `${LORE_API_KEY:-<LOCAL_LORE_KEY>}` 带默认值语法——不配 `.env` 时渲染值与原来一字不差（真零改动），配 `.env` 即可改密钥。附 `.env.full.example`。
- **健康探测**：lore-db/neo4j/lore/mos 加 healthcheck，`depends_on` 升级 `service_healthy`（qdrant 无探测工具退回 started）。实测改动后一键 `up -d` 成功，4 容器 healthy。
- **备份**：`backup.sh`（SQLite `VACUUM INTO` 在线热备 + 卷 tar 备份）。

## 五、最终全量验收结果

| 验收项 | 结果 |
|---|---|
| 回归基线 `--check`（现有行为零改动） | ✅ 完全一致 |
| 项目自带 `verify_full.py` 核心闭环 | ✅ 通过，三引擎可达 200 |
| 项目自带 `verify_dispatch.py` 投递链路 | ✅ 全部真实可达 |
| 7 个新模块导入 | ✅ 全部 OK |
| 端到端全链路（写入→门控→去重→三引擎投递→读回→预算） | ✅ 通过 |
| compose 改动后一键启动 + 健康探测 | ✅ 4 healthy |
| 三引擎健康 + 中枢真实投递 | ✅ 200 / 200 / 201 / 200 |
| 容器稳定性 | ✅ 6 容器稳定 |

## 六、诚实边界（如实标注）

1. **Mos 读回当前为空**：适配器已实现并经原始返回验证解析路径正确（`data.text_mem[]`），但当前 MemOS 实例内 `text_mem` 为空（占位 Key 未做语义写入），故读回 0 条。填入真实 Key 产出记忆后即可读到。
2. **沙箱自愈限制**：`restart: unless-stopped` 在沙箱 daemon 的 SIGKILL 下未自动重启（标准 Linux Docker 会）；`docker compose up -d` 可秒级恢复，不影响可用性。
3. **批次6 judge 为接口预留**：本补丁提供 judge 回调签名与 NEED_HUMAN 通道，但真实 LLM 判定实现需接入你的 DeepSeek/Codex；语义裁决刻意不硬编码。
4. **FTS5 可选**：当前 SQLite 编译含 FTS5（已验证命中）；不含时自动回退原 SimHash 路径。
5. **回退**：所有改动逐模块独立，原文件可用 `.bak` 或 git 回退；回归基线全程守护"功能不变"。

## 七、新增/修改文件清单

**新增模块**：`orchestrator/` 下 `engine_reader.py`、`outbox.py`、`budget.py`、`scheduler.py`、`brain_hub.py`、`hub_config.py`、`hooks.py`、`CRON-TEMPLATE.txt`
**新增测试/运维**：`demo/regression_baseline.py`、`docker/Dockerfile.lore`、`docker/Dockerfile.mos`、`docker/.env.full.example`、`docker/backup.sh`
**修改的现有文件**：`orchestrator/brain.py`、`orchestrator/store.py`、`orchestrator/mcp_server.py`、`orchestrator/cli.py`、`docker/docker-compose.full.yml`（均为纯加法）
