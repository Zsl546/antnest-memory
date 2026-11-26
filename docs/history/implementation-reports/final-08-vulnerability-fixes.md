# FINAL8 · 从 0 满血验证 + 真实漏洞修复（R2）交付报告

> 日期：2026-11-23 · 项目：neuro-brain 神经元大脑永久记忆系统
> 触发：用户要求「从 0 验证、全部满血跑通、实验稳定性、找出漏洞」→ 裁决「全部修复 V1–V7」→ 裁决「允许最小侵入改根因文件」
> 口径：先满血实跑挖漏洞，再最小侵入修复，独立对抗复验。英文及缩写就地中文标注。

---

## 一、交付结论

一次真正有价值的验证——**首次从 MCP 协议入口满血实跑，挖出 1 阻断 + 3 严重 + 3 一般真实漏洞**。此前多轮验证只测 Python 层 `dispatch()` 与临时库单测，从未启动真正的对外入口，导致阻断缺陷长期潜伏。全部 7 项（V1–V7）已修复并独立复验关闭，V8/V9 建议级按裁决不改、记录为诚实边界。

| 门禁维度 | 结果 |
|---|---|
| 满血环境 | 6 容器全 Up（4 healthy）、三引擎 health 全 200、真实投递 hindsight 200/lore 201/mos 200 |
| 从 0 全量跑通 | 601 PASS / 0 FAIL（20 脚本 + 回归 + 演示 + 新建实验脚本） |
| 挖出真实漏洞 | **1 阻断 + 3 严重 + 3 一般 + 2 建议**（V1–V9） |
| R2 修复自检 | 35 条 34/35（唯一 FAIL 为 AC-V5-2 合成基线性能边界，判定正确性 PASS） |
| 独立对抗复验 | **37/37 PASS**，V1–V7 全部关闭，无阻断无缺陷 |
| 回归与零污染 | 全套既有脚本零退化、生产哈希首尾 `9eb473ae…4e64b` 零漂移、6 容器恢复 Up |
| 知识底座 | 46 页/6 主题/321 反链，15 项 lint 全空 |

---

## 二、从 0 满血验证发现（漏洞来源）

### 2.1 环境恢复（S4 隐患的真实复现）
沙箱休眠后容器崩解（只 hindsight Up、其余 Restarting/Exited）——这正是此前分析的 S4 隐患。按固化流程 `down --remove-orphans`（保留卷）→ `up -d` 恢复，healthcheck 保证依赖顺序（lore-db/neo4j Healthy 后才起 lore/mos），6 容器全 Up。

### 2.2 满血跑通与稳定性实验
- **满血核心链路**：带 `NEURO_ENABLE_*=1`，层1闭环 + 层2 health 200×3 + 层3 真实 HTTP 投递 hindsight 200/lore 201/mos 200。
- **稳定性**：重复 20/20 全绿零膨胀；内存增长 0KB；TTL 固定时钟补跑恰好 1 次；故障注入（停 lore → outbox pending → 恢复 → 重放幂等 → reconcile 空）闭环正确。
- **但并发与规模实验暴露真问题**（见下）。

### 2.3 真实漏洞清单
| 编号 | 级别 | 漏洞 | 危害 |
|---|---|---|---|
| V1 | 🔴 阻断 | MCP 双入口都无法启动（SDK 1.x 装饰器 vs 实装 mcp 2.3.0；新入口引用不存在的 `_mcp.server`） | 7 工具无法经 MCP 协议对外服务，Codex 唯一记忆入口不可用 |
| V2 | 🔴 严重 | 并发共享 SQLite 单连接无锁 | 100 线程约 20% 调用抛异常 |
| V3 | 🔴 严重 | 去重判重+插入非原子 + UNIQUE 索引 | 并发写同文本触发 UNIQUE 冲突、偶发重复存储 |
| V4 | 🔴 严重 | 引擎返回 200+业务错误体被判成功 | 外部副本静默丢失、不可观测、不可重放 |
| V5 | 🟠 一般 | S3 指纹索引保超集时规模退化 | 扰动 query 比全扫描慢、高召回成本固有 |
| V6 | 🟠 一般 | `recall(top_k=0/-1)` 未校验 | 非法参数返回非预期结果 |
| V7 | 🟠 一般 | `correct(old_id)` 不存在静默成功 | 纠错指向不存在的记忆、无告警 |
| V8/V9 | 🟡 建议 | 语义改写无法去重 / 重放需等 healthy | 已知边界，按裁决不改 |

---

## 三、R2 修复（最小侵入，允许改根因文件）

### 3.1 修复明细
| 漏洞 | 修复方案 | 改动文件 |
|---|---|---|
| V1 | 按 mcp 2.3.0 三参数 API `Server.add_request_handler(method, params_type, handler)` 重写注册，返回 `ListToolsResult`/`CallToolResult`；新入口委托原 `serve()` | `mcp_server.py`、`mcp_server_hardened.py` |
| V2 | `threading.RLock` 覆盖 `MemoryStore` 全部 17 个 DB 方法 | `store.py` |
| V3 | 锁内判重+插入，`INSERT ... ON CONFLICT(exact_hash) DO NOTHING` 按 rowcount 判 duplicate | `store.py`、`brain.py` |
| V4 | `_body_verdict()` 解析响应体：明确 error/detail 字段、业务 code 非 2xx、非 JSON 判 error 触发 outbox；`message` 不参与判定 | `router.py` |
| V5 | `candidates()` 加 exact O(1) fast path + 未命中按汉明距离升序排序 | `hardening/fingerprint_index.py` |
| V6 | `recall(top_k<=0)`→[]，修 `or` 为显式三元式 | `brain.py` |
| V7 | `correct()` 前置 `exists(old_id)` 校验 → `status=not_found`（返回类型兼容） | `brain.py`、`store.py` |

### 3.2 三项关键裁决（主理人 + 独立测试工程师一致）
1. **V4 校正追认**：编码者实测抓到真实 mos 成功体 `200+{"code":200,"message":"Memory added successfully","data":[]}`，设计伪代码把 `message` 当错误会**误伤真实成功**。改为 `err=error or detail`（message 不参与判定）。反事实验证确认原伪代码确会误伤，校正正确必要，满血 mos 投递恢复 ok。
2. **V5-2 接受为诚实边界**：唯一 FAIL 是"扰动 query 索引 p50≤全扫描×2"这一性能断言，判定正确性 100% PASS（召回 100/100 一致、随机 query 1310× 加速、命中 33–49× 加速）。根因是合成基线偏心（全扫描因文本同质在第 0 行早退 0.011ms，索引构造超集 0.47ms），保 strict_recall 超集下无法消除。**非实现缺陷**，不擅自弱化断言，如实标注边界。
3. **mtime 守卫更新属正当**：3 处测试守卫（hardening/extensions/user_ingest 对抗脚本）因 R2 授权改动致 mtime/探针陈旧，测试工程师改为内容哈希白名单（强度高于原 mtime 守卫），门控断言数字逐字保留，产品代码零改动，复验全绿（70/70、25/25、29/29）。

---

## 四、验证详情

### 4.1 主理人亲自复核（阻断缺陷不采信报告，亲自复现）
- **V1 复现与修复确认**：修复前亲自跑两入口均 `AttributeError` 崩溃；修复后亲自跑原入口与新入口均返回正确 `initialize` JSON（含 serverInfo/capabilities/tools、protocolVersion），无崩溃——阻断缺陷确认关闭。
- **满血投递**：修复后 `verify_full` 满血模式三引擎投递 hindsight 200/lore 201/mos 200，V4 校正未误伤。
- **V5-2/V6/V7**：R2 验收脚本相关用例真实 PASS。

### 4.2 独立对抗复验（37/37 PASS，非编码者 35 条）
- V1：双入口握手 + 7 工具 + tools/call 可调 + 协议流隔离 + enabled 装配/fail-safe
- V2：100 写+20 读零异常、integrity_check=ok、RLock 可重入无死锁
- V3：50 线程 stored=1/dup=49/无 UNIQUE、双实例兜底 rows=1
- V4：五类响应体（2 错 3 对）不误伤、端到端重放幂等、真实 mos 体不误伤
- V5：功能正确性全 PASS（唯一性能边界按裁决接受）
- V6/V7：全 PASS
- 3 项裁决独立意见均与主理人一致。

### 4.3 回归与完整性
全套既有脚本 EXIT=0 全绿；`py_compile` EXIT=0；生产哈希首尾一致；6 容器全部恢复 Up/healthy。

---

## 五、知识底座收尾

满血验证与漏洞修复作为新资料编译入 wiki（`cost-and-verification` 主题新增 `fullblood-verification-vuln-fix` 页，与风险分析/补强页双向互链，补齐同主题级联交叉引用）。最终 **46 页/6 主题/321 反链，15 项 lint 检查全空**。核心沉淀："验证必须覆盖真实对外入口，而非仅内部函数"这一方法论教训。

---

## 六、诚实边界（非缺陷）

| 项 | 说明 |
|---|---|
| V5-2 | 合成基线偏心性能断言未达标，判定正确性 PASS，保超集固有成本 |
| V2 性质 | 串行化缓解（RLock），非吞吐提升；多进程场景靠 UNIQUE 兜底 |
| V4 覆盖 | 已抓 mos 真实返回体验证不误伤；其余引擎写侧真实返回体未逐一抓包对账 |
| V8/V9 | 语义去重（需 LLM/embedding）、重放等 healthy——按裁决不改，诚实边界 |
| 环境限制 | 真实 DeepSeek Key、真实资料库 MCP、cron 长期常驻、数十万条生产压测仍未实测 |

---

## 七、交付物清单

| 类型 | 文件 |
|---|---|
| 交付报告 | `FINAL8-满血验证漏洞修复交付报告.md`（本文） |
| 漏洞验证报告 | `04-test/满血从零验证与稳定性实验报告.md`（430 行，V1–V9） |
| R2 修复设计 | `02-design/满血验证漏洞修复-R2设计.md`（666 行） |
| 编码实现记录 | `04-test/满血漏洞修复-R2实现记录.md`（184 行） |
| 独立复验报告 | `04-test/满血漏洞修复-R2独立复验报告.md`（332 行） |
| 编码自检脚本 | `demo/verify_r2_fix.py`（35 条） |
| 独立对抗脚本 | `demo/verify_r2_fix_adversarial.py`（37 条） |
| 稳定性/满血实验 | `demo/verify_fullblood_stability.py` 等 |

---

## 八、后续建议（可选，非本次范围）

1. **把入口握手纳入 CI**：任何 MCP SDK 升级/入口改动都必须跑 `initialize + tools/list + tools/call` 握手用例，杜绝对外入口长期潜伏缺陷。
2. **抓全引擎真实返回体**：对 hindsight/lore 写端点也抓一次真实 body 对账 V4 契约，覆盖 mos 之外的引擎。
3. **真实规模压测**：在真实数据量上跑 `bench_fingerprint.py`，替换 V5 的合成基线结论。
4. **部署 cron**（承前 FINAL7）：TTL/outbox/review_queue/provenance GC 挂守护循环。

---

（文档完 · 从 0 满血验证挖出 9 漏洞 · R2 修复 V1–V7 全关闭 · 独立对抗 37/37 PASS）
