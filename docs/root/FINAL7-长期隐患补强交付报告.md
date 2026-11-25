# FINAL7 · 长期稳定性与准确性隐患 —— 全量补强交付报告

> 日期：2026-11-23 · 项目：neuro-brain 神经元大脑永久记忆系统
> 触发：用户裁决「解决所有隐患」· 权威设计：`02-design/长期隐患根治与缓解-补强设计.md`（1141 行）
> 口径：13 项隐患按「能根治的纯加法根治、固有的最强缓解并诚实标注」分类处置；英文及缩写就地中文标注。

---

## 一、交付结论

**13 项长期隐患全部处置完毕**：6 项根治 + 6 项强化 + 1 项运维标注，**无一项未关闭**。全程纯加法，红线 7 文件逐字零触碰，默认全关（opt-in 才生效），生产数据零污染。

| 门禁维度 | 结果 |
|---|---|
| 编码者自检 | **52/52 PASS**，EXIT=0 |
| 独立对抗验证（不复用编码者断言） | **70/70 PASS**，EXIT=0 |
| 13 项关闭状态 | 12 项机制验证生效 + 1 项（S4）诚实标注为运维缓解 |
| 缺陷清单 | 阻断 0 / 严重 0 / 一般 0 / 边界 1（S1 created_at 设计内标注，不阻塞） |
| 回归 | 既有 6+1 工具 7/7 不变，12 个既有脚本全 EXIT=0，`regression_baseline --check` 零差异 |
| 零污染 | `data/`、`~/.neuro-brain`、`.baseline.json`、`.wiki-creator/raw/` 哈希零漂移 |
| 纯加法红线 | brain/store/gate/dedup/fusion/output_bridge/mcp_server mtime 全为补强前旧时间 |
| 知识底座 | 45 页/6 主题/297 反链，15 项 lint 检查全空 |

---

## 二、13 项隐患处置总表

| 编号 | 隐患 | 处置 | 实现模块 | 关闭判定 |
|---|---|---|---|---|
| S1 | 内存态状态易失 | **根治** | `cortex_snapshot.py`（WAL 事件日志+启动回放） | 已根治（need_human 半 WAL 诚实标注） |
| S2 | TTL 空转 | **根治+运维依赖** | `ttl_selfheal.py`（水位+启动补跑） | 代码侧根治，常驻侧依赖 cron |
| S3 | 去重全库扫描退化 | **强化** | `fingerprint_index.py`+`bench_fingerprint.py`（LSH 预筛+万级基线） | 已缓解，默认全扫描不动 |
| S4 | 容器不自愈 | **标注** | `docker/neuro-readiness.sh`+`recover-neuro.sh`（默认 dry-run） | 诚实标注（环境边界，非代码缺陷） |
| S5 | outbox 堆积 | **根治** | `outbox_guard.py`（容量上限+老化+重放清理） | 已根治（队列膨胀），expired 需人工 reconcile |
| S6 | provenance 孤儿记录 | **根治** | `provenance_gc.py`（孤儿标 orphaned+GC 审计，不物理删） | 已根治 |
| A1 | 无反馈闭环 | **强化** | `feedback.py`（反馈采集+可选重排，默认关） | 已缓解，依赖真实反馈信号 |
| A2 | 事实失效不自动检测 | **强化** | `stale_scan.py`（确定性陈旧候选，只提示） | 已缓解（候选非结论） |
| A3 | 去重阈值固化 | **根治（opt-in）** | `dedup_policy.py`（配置化+有界自适应） | 已根治于补强路径，默认 0.6/5 不变 |
| A4 | RRF 马太效应 | **强化** | `fusion_strategy.py`（融合后重排，默认恒等） | 已缓解，默认零退化 |
| A5 | judge 降级堆积 | **根治** | `review_queue.py`（容量上限+老化归档可恢复） | 已根治（队列有界） |
| A6 | 模型更换标准漂移 | **强化** | `judge_audit.py`（理由/置信度/模型标识持久化） | 已缓解（审计可观测，无 Key 不伪造） |
| A7 | 拆条质量依赖调用方 | **强化** | `ingest_split.py`（超长段二级从句切分） | 已缓解 |

---

## 三、核心机制与纯加法保证

### 3.1 处置分类原则
- **根治类**（S1/S2 代码侧/S5/S6/A3/A5）：机制上彻底消除隐患，但 S2 持续执行仍依赖 cron、A3 需 opt-in 生效——均为诚实边界。
- **强化类**（S3/A1/A2/A4/A6/A7）：建立新机制或提供可选策略，**不动既有默认行为**；无真实信号（反馈/Key/语义）时如实标注，绝不伪造"已学习/已校验"。
- **标注类**（S4）：沙箱 Docker daemon 不自愈属环境问题，提供就绪探测+默认 dry-run 恢复脚本，注明边界。

### 3.2 纯加法红线（关键）
- 红线 7 文件（`brain.py`/`store.py`/`gate.py`/`dedup.py`/`fusion.py`/`output_bridge.py`/`mcp_server.py`）**逐字零触碰**，mtime 全部保持补强前旧时间。
- 唯一接入点：`hardened_runtime.install()` 在**运行时**替换 `mcp_server.brain`/`bridge` 可替换单例（装配而非源码修改）；仅在 `hardening.yaml.enabled=true` 且用 `mcp_server_hardened.py` 入口时生效，异常 fail-safe 回退原对象。
- **默认零退化**：`enabled=false`（默认）时 install 不替换任何对象，6+1 工具行为逐字不变——"装了等于没装，除非显式启用"。
- 6 张新表独立 DDL，**不并入** `store.SCHEMA`/`store_kb.KB_SCHEMA`/`ingest_provenance` schema；所有持久化由调用方注入连接/路径/时钟。

### 3.3 源码复核校正（避免伪码照搬）
设计阶段以源码为准纠正隐患文档若干表述：TTL 真实 API 是 `lifecycle.review_once`（非 compress_once/expire_once）；Cortex 真实内存字段 `_anchors`/`_pending`/`_need_human`；A7 源码 `split_conservative` 已实现基础切分+长度保护，故按"强化"非"根治"；A3 注入新 `DedupConfig` 即可不改 dedup.py。

---

## 四、验证详情（独立测试工程师，非编码者自评）

### 4.1 独立对抗脚本 `demo/verify_hardening_adversarial.py`（70 条，1024 行）
不复用编码者 52 条断言、不采信其结论，逐项独立设计反例：
- **S1**：崩溃清空内存回放后 anchors/pending/need_human 逐字段还原；compact 31→31 锚点在途零丢；裸 Cortex 对比行为一致。
- **S4**：全程假 docker 桩，**真容器零操作**；健康 rc=0/不健康 rc=1；默认 dry-run 零容器调用。
- **S5/S6**：`PRAGMA table_info`/`sqlite_master` 对比证明不改表结构、不建外键。
- **A4**：默认 rrf 策略逐字节恒等；无真实反馈信号时 changed=False、不伪造。
- **A6**：judge=None 记 model_id=none 不伪造；judge 异常仍上抛不吞错。
- **全局**：`enabled=false` 零替换 / `enabled=true` opt-in 生效 / fail-safe 回退原对象均实测通过；4 处生产目录哈希零漂移。

### 4.2 诚信声明
独立对抗首轮 7 个 FAIL 经诊断**全部为对抗脚本自身 bug**，修复且**未弱化断言**（如实写入报告 §4.2）；编码者"52/52、零触碰、零污染"三项声明经独立复核**全部属实**，无夸大、无造假。

---

## 五、知识底座收尾

补强设计作为新资料编译入 wiki（`cost-and-verification` 主题新增 `long-term-risk-hardening` 页，与 `long-term-risk-analysis` 双向互链，并补齐同主题级联交叉引用）。最终 **45 页/6 主题/297 反链，15 项 lint 检查全空**。

---

## 六、诚实边界与未覆盖项（非缺陷）

| 项 | 边界性质 | 说明 |
|---|---|---|
| S2 常驻侧 | 运维依赖 | 代码侧根治"启动补跑自愈"，但"持续按时执行 TTL"依赖 cron/守护进程（环境），需部署 `config/CRON-HARDENING.txt` |
| A1 反馈 | 依赖真实信号 | 无 codex/用户采纳反馈时权重中性，不伪造"已学习" |
| A6 裁决 | 无 Key 标注 | 零 Key 环境记 model_id=none/judge_present=0，不伪造模型裁决 |
| A2 陈旧检测 | 候选非结论 | 确定性判据只提示可能过时，不自动纠错，需人工/codex 复核 |
| S4 容器 | 环境边界 | 沙箱 Docker daemon 不自愈，恢复脚本默认 dry-run，需 `--apply`+白名单才真执行 |
| 1 条边界标注 | 设计内 | S1 anchor `created_at` 回放取注入固定时钟而非墙钟值，语义字段全还原，不影响验收 |
| 未覆盖场景 | 环境限制 | 真实 DeepSeek Key、真实资料库 MCP、cron 长期常驻、数十万条规模压测仍未在本环境实测 |

---

## 七、交付物清单

| 类型 | 文件 |
|---|---|
| 交付报告 | `FINAL7-长期隐患补强交付报告.md`（本文） |
| 权威设计 | `02-design/长期隐患根治与缓解-补强设计.md`（1141 行） |
| 编码实现记录 | `04-test/长期隐患补强-实现记录.md` |
| 独立对抗报告 | `04-test/长期隐患补强-独立对抗测试报告.md`（205 行） |
| 编码自检脚本 | `demo/verify_hardening.py`（52 条） |
| 独立对抗脚本 | `demo/verify_hardening_adversarial.py`（70 条） |
| 新增源码 | `orchestrator/hardening/` 17 模块 + `mcp_server_hardened.py` |
| 配置/运维 | `config/hardening.yaml`、`config/CRON-HARDENING.txt`、`docker/neuro-readiness.sh`、`docker/recover-neuro.sh` |

---

## 八、后续建议（可选，非本次范围）

1. **部署 cron**：按 `config/CRON-HARDENING.txt` 把 `ttl_selfheal`/`outbox_guard`/`review_queue`/`provenance_gc` 挂到守护循环，否则 S2 常驻侧/S5 expired reconcile/A5 老化仍需在工具调用时触发。
2. **真实信号接入**：A1 反馈通道、A6 真实 judge 需真实 Key/codex 采纳信号才能从"机制就绪"转为"产生价值"。
3. **规模压测**：S3 已建万级基线脚本 `bench_fingerprint.py`，可在真实数据规模上跑一次确认延迟。

---

（文档完 · 13 项隐患全量补强交付 · 纯加法 · 独立对抗验证 70/70 PASS）
