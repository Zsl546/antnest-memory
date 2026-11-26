# 神经元大脑 · 无人值守三步升级交付报告

> **版本**：升级交付报告 v1.0 ｜ **日期**：2026-11-22 ｜ **性质**：真实执行 + mock 验证，非模拟真连
> **执行主体**：编码工程师（coder）+ 主理人（编排、接口核实与修正、汇编）
> **阅读约定**：每个英文单词 / 缩写首次出现即在其后标注中文，如 `cron（定时任务）`、`MCP（Model Context Protocol，模型上下文协议）`。

---

## 第 0 部分：结论先行

把上一阶段"已跑通但需手动触发"的扩展，推进到**可无人值守**的三步升级已全部落地：

| 升级项 | 状态 | 验证 |
|---|---|---|
| ① 自动调度接线 | ✅ 真实落地 | 单步 `--tick` / 常驻 `--forever` + cron 模板 |
| ② 真实判定器适配器 | ✅ 框架真实 + mock 验证 | 官方接口核实并修正，填 Key 即用 |
| ③ 真实资料库适配器 | ✅ 框架真实 + mock 验证 | 注入客户端即用 |

**验证总账**：升级脚本 **36/36 PASS**；旧三套脚本 **25 + 46 + 14 全绿不退化**；回归基线零差异；现有 16+8 模块一行未改。

**最重要的诚实结论（先看这里）**：
> 系统默认**全关**（`enable_extension=false`），不打开时行为与未安装完全一致。
> 真正"无人值守"还需要你做 3 件事：① 打开开关；② 提供 DeepSeek API Key；③ 注入真实资料库客户端。
> **本次没有真实 API Key、没有真实资料库账号**——② ③ 只做了适配器框架 + mock（模拟）验证，**没有假装连真实服务**。详见第七部分激活清单。

---

## 第一部分：新增文件清单（11 个）

| 类别 | 文件 | 职责 |
|---|---|---|
| A 调度 | `orchestrator/extension_config.py` | 读取 `extensions.yaml`，8 个开关 + backend/judge 选择 |
| A 调度 | `orchestrator/extension_runner.py` | `tick_extensions()`：串起采集→清洗→门控去重→暂存→TTL→精选→评估 |
| A 调度 | `config/extensions.yaml` | 新增第 4 个配置，所有开关默认 false |
| A 调度 | `demo/extension_cli.py` | 独立 CLI（命令行）：`--tick` 单步 / `--forever` 常驻 |
| A 调度 | `demo/EXTENSION-CRON-TEMPLATE.txt` | cron 行示例（独立新文件，不改原模板） |
| B 判定 | `orchestrator/judge_llm.py` | `LlmJudge`（真实 LLM 调用）/ `HumanJudge`（安全默认）/ `make_judge` |
| B 判定 | `demo/verify_judge_llm_mock.py` | 本地 http.server 模拟 DeepSeek 端点验证调用链 |
| C 资料库 | `orchestrator/library_mcp_client.py` | `from_callables` 把宿主三函数包装成 MCP 客户端 |
| C 资料库 | `orchestrator/library_factory.py` | 按配置选 LocalFS / MCP backend，无 client 降级 + warning |
| C 资料库 | `demo/verify_library_mcp_mock.py` | mock callables 验证转发与隔离 |
| 总验证 | `demo/verify_upgrades.py` | 一条命令跑 A+B+C 全部断言 |

**零改动实证**：现有 16 个内核模块 + 上一阶段 8 个扩展模块 mtime 全部未变；未改 `scheduler.py` / `cli.py`。

---

## 第二部分：升级 A —— 自动调度接线

### 2.1 工作原理

`tick_extensions(config_path, conn=None)` 是一个独立的"扩展维护单步"入口，按序执行七步流水线：

```
采集 collector.run_once
  → 清洗 cleaner.extract_main（"待分析数据"消毒）
  → 门控/去重（现有 gate/dedup，确定性，0 token）
  → 暂存 store_kb.stage_item（无来源不入库）
  → TTL lifecycle.review_once（90天压缩 / 120天删候选）
  → 精选 curation.promote_once（PROMOTE 仍须人终审）
  → 独立评估 verify_extensions.verify_all（只读）
```

每一步用 try/except（异常捕获）隔离，任一步失败不影响其它步；由 `extensions.yaml` 的 8 个 `enable_*` 开关独立控制。

### 2.2 两种运行方式

```bash
# 单步（适合 cron 每分钟/每天触发）
.venv/bin/python demo/extension_cli.py --tick

# 常驻（进程内循环）
.venv/bin/python demo/extension_cli.py --forever
```

cron 配置示例见 `demo/EXTENSION-CRON-TEMPLATE.txt`（需先打开对应开关才生效）。

### 2.3 默认全关（零影响）

总开关 `enable_extension=false` 时，`tick()` 立即返回 `skipped=True`，**不连库、不采集**——实测返回：
```
{'enabled': False, 'steps': {}, 'skipped': True,
 'note': 'enable_extension=false：未执行任何扩展步骤，系统行为与未安装一致'}
```

---

## 第三部分：升级 B —— 真实判定器适配器

### 3.1 工作原理

`judge.py` 定义了 `JudgeFn` 契约：`(stable_prefix, variable_tail) → 裁决串（如 "PASS|0.9"）`。本次新增：

- **`LlmJudge`**：实现该契约，用标准库 urllib 调真实 LLM（大语言模型）的 chat completions（对话补全）接口。`stable_prefix`（稳定前缀，判定标准/角色/格式）原样放入 system（系统）消息且字节级不变——**保住前缀缓存命中、省钱**；`variable_tail`（可变尾部，待分析正文）放 user（用户）消息。凭证只从环境变量 `DEEPSEEK_API_KEY` 读取，不落代码/配置。
- **`HumanJudge`**：始终返回 `NEED_HUMAN|0.0`，无 Key 时的安全默认。
- **`make_judge(config)`**：按 `extensions.yaml` 的 `judge` 选择（none / llm）返回对应实现。

### 3.2 主理人接口的权威核实与修正（重要）

编码者初版使用旧接口，主理人**联网核实 DeepSeek 官方文档**（`api-docs.deepseek.com/zh-cn/quick_start/`，2026-11-22 实时抓取）后，做了三处精确修正：

| 项 | 编码者初版 | 官方权威（已修正为） |
|---|---|---|
| 端点 | `https://api.deepseek.com/v1/chat/completions` | `https://api.deepseek.com/chat/completions`（官方 curl 示例无 /v1） |
| 默认 model | `deepseek-chat`（遗留旧名） | `deepseek-flash`（官方当前主推，即用户所用模型，由 DeepSeek-V4.1-Flash-1017 服务） |
| 配置/测试默认值 | `deepseek-chat` | 同步改为 `deepseek-flash` |

修正后端点实测：默认 base → `https://api.deepseek.com/chat/completions`；带 `/v1` 与完整端点均正确兼容；无 Key 构造 `LlmJudge` 抛明确 `ValueError`。

### 3.3 mock 验证（真实执行，非真连）

用本地 `http.server` 模拟 DeepSeek 端点，验证：① 请求体 system 消息字节级等于 `stable_prefix`、user 等于 `variable_tail`；② 两次调用前缀逐字节相同、仅尾部变化（缓存友好）；③ 正确解析 `REJECT|0.8`；④ 低置信度/超时/异常降级 `NEED_HUMAN` 不崩溃；⑤ 无 Key 明确报错。

> **真实 DeepSeek 未测**——本环境无 `DEEPSEEK_API_KEY`。填 Key 后需真网复测（见激活清单）。

---

## 第四部分：升级 C —— 真实资料库适配器

### 4.1 工作原理

- **`LibraryMcpClient.from_callables(search, clip, upload)`**：把宿主注入的三个函数包装成 `McpLibraryBackend` 需要的客户端对象；`targets`（目标范围，项目隔离参数）原样透传。
- **`make_library_backend(config)`**：按 `extensions.yaml` 的 `backend` 选择（local / mcp）——local 返回 `LocalFSBackend`（本地降级）；mcp 需宿主注入客户端，无客户端则打 warning 并降级 local（明确、不静默占位）。凭证由宿主注入，不进代码。

### 4.2 mock 验证（真实执行，非真连）

用 mock callables 验证：① `search(query, targets)` / `clip` / `upload` 参数正确转发；② `targets` 项目隔离参数真实传递；③ clip/upload 异常时返回 `ClipResult(ok=False)` 不崩溃；④ 无 client 时降级 LocalFS 且有 warning。

> **真实资料库账号未测**——本环境无资料库凭证。注入真实客户端后需复测（见激活清单）。

---

## 第五部分：验证总账（真实数据）

| 验证 | 结果 | 性质 |
|---|---|---|
| 升级总验证 `verify_upgrades.py` | **36 PASS / 0 FAIL** | mock + 内存库，真实执行 |
| 独立对抗测试 | 25 PASS / 0 FAIL | 不退化 |
| 编码自检 | 46 PASS / 0 FAIL | 不退化 |
| 融合冒烟 | 14 PASS / 0 FAIL | 不退化 |
| 回归基线 | 零差异 | 现有行为守护 |
| 现有模块改动 | 0（16+8 模块 mtime 未变） | 零改动实证 |

---

## 第六部分：诚实边界

1. **默认全关**：不打开开关时，系统行为与升级前完全一致——这是"零影响"铁律的必然结果，也意味着"无人值守"需你主动激活。
2. **② ③ 是 mock 验证，非真连**：无 API Key、无资料库账号，适配器框架和调用链已真实验证，但真实网络链路未测。
3. **cron 未写入系统 crontab**：只提供了模板文件；是否启用、多久跑一次由你决定（避免擅自改系统调度）。
4. **判定器质量仍未知**：无人工标注真值时准确率为"未知区"，系统如实标注、禁止模型自评。
5. **接口可能变动**：DeepSeek 定价与模型名以官方文档为准，可能变动，定期复核；本次已按 2026-11-22 官方事实修正。

---

## 第七部分：激活清单（从"能跑"到"无人值守"）

> 按顺序做，每步可选、互不强制：

**第 1 步：打开开关**（`config/extensions.yaml`）
```yaml
enable_extension: true      # 总开关，必须先开
enable_collect: true        # 需要采集网页时开
enable_lifecycle: true      # 需要 TTL 自动压缩/删候选时开
enable_curation: true       # 需要精选提炼时开（人终审仍保留）
# enable_* 按需打开，不用的保持 false
```

**第 2 步：接真实判定器（可选，需 Key）**
```bash
export DEEPSEEK_API_KEY="sk-你的密钥"   # 用你正在用的 deepseek-flash
# 把 config/extensions.yaml 里 judge: none 改为 judge: llm
```
填 Key 后真网复测：`python demo/verify_judge_llm_mock.py` 之外，另需一次真实 API 冒烟（本次未做）。

**第 3 步：接真实资料库（可选，需凭证）**
在你的宿主（Codex / WorkBuddy）里拿到 `library_search / clip_page / library_upload` 三个工具函数，注入：
```python
from orchestrator.library_mcp_client import LibraryMcpClient
from orchestrator import library_bridge
library_bridge.set_backend(LibraryMcpClient.from_callables(
    search=your_library_search, clip=your_clip_page, upload=your_library_upload))
# 并把 config/extensions.yaml 里 backend: local 改为 backend: mcp
```

**第 4 步：接 cron（可选）**
按 `demo/EXTENSION-CRON-TEMPLATE.txt` 把命令行加入系统 crontab（如每天维护一次）。

---

## 第八部分：可复现命令

```bash
cd /workspace/neuro-brain
.venv/bin/python demo/verify_upgrades.py              # 36 PASS
.venv/bin/python demo/verify_judge_llm_mock.py        # B mock
.venv/bin/python demo/verify_library_mcp_mock.py      # C mock
.venv/bin/python demo/extension_cli.py --tick          # 单步（默认全关=no-op）
.venv/bin/python demo/regression_baseline.py --check  # 零差异
```

---

> 本报告为"无人值守三步升级"的真实交付记录。适配器框架与调用链已 mock 真实验证；真实 DeepSeek / 资料库未测，需凭证后激活。技术细节以源码为准。
