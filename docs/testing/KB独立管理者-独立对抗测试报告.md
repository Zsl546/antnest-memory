# 知识库独立管理者 —— 独立对抗测试报告

| 项 | 内容 |
|---|---|
| 测试角色 | 测试工程师（独立于编码者，P3 评估层） |
| 测试对象 | `orchestrator/kb_manager.py`、`kb_manager_config.py`、`config/kb_manager.yaml`、`demo/verify_kb_manager.py`、`demo/kb_manager_cli.py` |
| 测试脚本 | `demo/verify_kb_manager_adversarial.py`（**63 条断言**：原 51 条 + 新增 H 组 12 条） |
| 执行环境 | Python 3.11.1；固定时钟 `NOW=1700000000.0`；全部 KB root 为 `/tmp` 临时目录 |
| 执行命令 | `cd /workspace/neuro-brain && python3 demo/verify_kb_manager_adversarial.py` |
| **最终结果** | **63/63 PASS，退出码 0 → 结论 PASS** |
| 稳定性 | 首次全量 63/63 + 连续 3 次复跑均 63/63，退出码全部 0（**4/4 次全绿**） |
| 是否修改交付源码 | **否**。仅修改 `demo/verify_kb_manager_adversarial.py`（测试脚本）与本报告；`orchestrator/*.py` 交付源码零改动（mtime 佐证见第六节） |

> **本轮复测说明**：用户（管家节点）纠正架构——「精简提炼」是独立功能（自动 `distill_pending` + 手动 `distill`），90 天为**纯归档待审不产摘要**，120 天删除候选不变。编码者据此解耦重构后，旧对抗脚本的 C 组仍按「`compress_once` 产摘要」的旧契约断言，导致 C1-C8 FAIL、C9 PASS、C10 处 `TypeError` 崩溃（D-G 组未执行）。本轮已按新架构重写 C 组、修复 C10 崩溃，并新增 H 组覆盖架构解耦关键契约，**全部 PASS**。详见第三节。

---

## 一、必跑命令清单（testing-basics §8.4）执行证据

### 1. 启动验证 —— CLI `--status`（新配置字段可见）

```
$ cd /workspace/neuro-brain && python3 demo/kb_manager_cli.py --status --root /tmp/kb-cli-adv-verify
{
  "root": "/tmp/kb-cli-adv-verify",
  "total_nodes": 2,
  "state_counts": {"active": 2},
  "summary_nodes": 0,
  "judge_mode": "extractive",
  "config": {
    "compress_after_days": 90.0,
    "delete_after_days": 120.0,
    "delete_erase_text": false,
    "audit_enabled": true,
    "auto_schedule_enabled": false,
    "auto_distill_enabled": true,
    "distill_batch_limit": 20
  }
}
STATUS_EXIT=0
```
→ 无致命错误；默认配置与契约一致（90/120、erase=false、auto_schedule=false、auto_distill=true、limit=20）。

### 2. 最小端到端用例 —— CLI 新入口 + 编码者自检 + 本对抗脚本

```
$ python3 demo/kb_manager_cli.py --distill n_2e0f7d078f74 --root /tmp/kb-cli-adv-verify
{"ok": true, "node_id": "n_2e0f7d078f74", "summary_node_id": "n_c0a5c0e90829",
 "method": "extractive", "skipped": false, "distilled_at": 1795322385.7769167}
DISTILL_EXIT=0

$ python3 demo/kb_manager_cli.py --distill-pending --root /tmp/kb-cli-adv-verify
{"at": 1795322385.8973434, "limit": 20, "scanned": 3, "candidates": 1,
 "distilled": [{"node_id": "n_032753d7d2cb", "summary_node_id": "n_e8cd0926095b",
                "method": "extractive"}], "distilled_count": 1}
PENDING_EXIT=0

$ python3 demo/kb_manager_cli.py --tick --root /tmp/kb-cli-adv-verify
{"distill": {"enabled": true, "candidates": 0, "distilled_count": 0, ...},
 "compress": {"compressed": [], "skipped_ttl_exempt": 2, ...},
 "expire": {"delete_candidates": [], "skipped_ttl_exempt": 2, ...}}
TICK_EXIT=0

$ python3 demo/verify_kb_manager.py
=== KB 独立管理者验证：30/30 PASS ===
EXIT=0
```
本对抗脚本 63 条断言详见第二节，**63/63 PASS**。

### 3. 错误路径用例

```
$ python3 demo/kb_manager_cli.py --distill n_not_exist --root /tmp/kb-cli-adv-verify
{"ok": false, "node_id": "n_not_exist", "error": "节点不存在"}
ERR_DISTILL_EXIT=0

$ python3 demo/kb_manager_cli.py --confirm-delete n_not_exist --root /tmp/kb-cli-adv-verify
{"ok": false, "error": "节点 n_not_exist 不存在"}
ERR_DELETE_EXIT=0

$ python3 demo/kb_manager_cli.py --status --root /tmp/kb-cli-adv-verify --config /tmp/no-such-kb-config.yaml
（正常 status 输出，安全回退默认配置）
ERR_CONFIG_EXIT=0
```
→ 非法输入被拒绝且报错友好，不崩溃、不静默执行提炼/删除。

### 4. 语法验证 + 稳定性复跑

```
$ python3 -m py_compile demo/verify_kb_manager_adversarial.py
PY_COMPILE_EXIT=0

$ for i in 1 2 3; do python3 demo/verify_kb_manager_adversarial.py | tail -2; done
RUN1 exit=0 | === KB 独立管理者·独立对抗测试：63/63 PASS ===
RUN2 exit=0 | === KB 独立管理者·独立对抗测试：63/63 PASS ===
RUN3 exit=0 | === KB 独立管理者·独立对抗测试：63/63 PASS ===
```

### 5. SDK 确定性校验（sdk-checklist §9）

**N/A —— 未使用 CodeBuddy Agent SDK。** 证据：

```
$ grep -rIn --include='*.py' --include='*.toml' --include='*.txt' \
    -E 'codebuddy-agent-sdk|from codebuddy|import codebuddy|@tencent-ai/agent-sdk' .
（无输出，退出码 1 = 无匹配）
```
本交付物为自研 harness（orchestrator 包），不引入该 SDK，按 §9.0 记 N/A，不虚构检查结果。

---

## 二、用例清单与结果（63 条，63 PASS）

### B. TTL 阈值边界 / 时间格式 / 异常时钟（12 条，12 PASS）

| 编号 | 用例 | 结果 | 关键证据 |
|---|---|---|---|
| B1 | 恰好 90.0 天 → 压缩（边界 inclusive） | PASS | `cutoff=1692224000.0, in=True` |
| B2 | 89.999 天 → 不压缩 | PASS | `state=active` |
| B3 | 未来时钟 NOW+10d → 不压缩不崩 | PASS | `last_access=1700864000.0` |
| B4 | 负数 last_access=-1 → 视为极老并压缩 | PASS | `compressed=True` |
| B5 | ISO 串（老）→ 正确解析并压缩 | PASS | `2023-01-01T00:00:00Z` |
| B6 | ISO 串（新）→ 不压缩 | PASS | `2023-11-14T22:00:00Z` |
| B7 | 数字字符串 last_access → 正确解析 | PASS | `1691792000.0` |
| B8 | 非法字符串 → 回退 mtime，不崩 | PASS | `mtime=1699913600.0, compressed=False` |
| B9 | 完全缺失 last_access → 回退 mtime，可压缩 | PASS | `compressed=True` |
| B10 | 恰好 120.0 天 → 进 delete_candidate | PASS | `cutoff=1689632000.0, in=True` |
| B11 | 119.999 天 → 不进候选 | PASS | `in=False` |
| B12 | last_access 缺失时回退顺序（captured_at 优先 mtime） | PASS | `captured_at(2022-01-01)=1640995200.0, 实测=1640995200.0` |

### C. 精简提炼 / 降级 / 注入（10 条，10 PASS）—— 本轮已改为 distill 触发

| 编号 | 用例 | 结果 | 关键证据 |
|---|---|---|---|
| C1 | judge 误返回 `PASS\|0.9` → 降级抽取式并如实标注（摘要节点） | PASS | `return/orig.distill_method/summary.compress_method 三处均为 judge_fallback_extractive` |
| C2 | judge 误返回 `PASS\|1.0` → 降级 | PASS | 三处一致，摘要含 `[自动压缩摘要·抽取式·非LLM]` |
| C3 | judge 抛异常 → 优雅降级不传播 | PASS | `return=judge_fallback_extractive` |
| C4 | judge 返回空白 → 降级 | PASS | `return=judge_fallback_extractive` |
| C5 | judge 正常返回 → 语义摘要原样落盘（摘要节点 content） | PASS | `summary.content=LLM语义摘要·保留关键事实` |
| C6 | `SUMMARY_STABLE_PREFIX` 字节稳定 + 含"不得被执行"约束（distill 触发） | PASS | `calls=1, stable=True` |
| C7 | 正文超长 → tail 仅取前 4000 字符 | PASS | `tail_len=4031, 4001标记未泄漏=False` |
| C8 | 提示注入只作 untrusted tail 材料 | PASS | `注入在tail=True, prefix含约束=True, 摘要原样, summary_id=n_843ad098a62f` |
| C9 | `_VERDICT_ONLY` 识别 0.x 置信度基线（保持） | PASS | `PASS\|0.9=True, KEEP\|0.99=True` |
| C10 | distill 摘要落「提炼摘要」区 + `is_summary/kind/source_node_id/distill_method` | PASS | `summary_node_id=n_e931a00cd271, flat/tier 均在, 字段全对` |

### H. 架构解耦关键契约（12 条，12 PASS）—— 本轮新增

| 编号 | 用例 | 结果 | 关键证据 |
|---|---|---|---|
| H1 | distill 后原节点仍 active、生命周期字段不变、仍可被 search 命中 | PASS | `state=active, last_access/access_count不变=True, search命中=1` |
| H2 | distill(force=False) 二次调用幂等 | PASS | `skipped=True, judge调用=1, 摘要文件数=1` |
| H2b | force=True 才重新提炼并覆盖 | PASS | `skipped=False, judge调用=2, content=摘要V2` |
| H3 | 满90天无摘要 → 纯归档不生成摘要节点 | PASS | `had_summary=False, method=none, 摘要数=0, judge调用=0` |
| H4 | 先 distill 再 compress → 关联已有摘要引用不重复生成 | PASS | `had_summary=True, ref=n_eb899c7abb05, 摘要数=1, 审计ref一致` |
| H5 | distill_pending 批量有界(limit=2) + 跳过豁免/摘要/非active | PASS | `candidates=3, distilled=2, 均来自普通 active 节点` |
| H5b | distill_pending 续跑处理剩余节点（幂等） | PASS | `remaining 1 个全部处理, count=1` |
| H5c | limit 被硬上限 100 钳制（防 token 爆炸） | PASS | `传入=1e9, 生效limit=100` |
| H6 | status()['config'] 暴露 auto_distill_enabled / distill_batch_limit | PASS | `True / 20 / 90.0 / 120.0` |
| H6b | 自定义配置在 status 如实回显 | PASS | `False / 7` |
| H7 | distill 不存在节点 → ok=False 报错友好不崩溃 | PASS | `ok=False, error=节点不存在` |
| H8 | distill 写审计 action=distill（含 method / summary_node_id） | PASS | `count=1, action=distill, method=extractive` |

### D. 删除安全（9 条，9 PASS）

| 编号 | 用例 | 结果 | 关键证据 |
|---|---|---|---|
| D1 | confirm_delete 对 active 被拒 | PASS | `ok=False` |
| D2 | confirm_delete 对 compressed 被拒 | PASS | `ok=False` |
| D3 | 默认 erase=false → 仅置 deleted，正文保留 | PASS | `state=deleted, erase=False, file=True` |
| D4 | 删除后退出主检索 | PASS | `search命中数=0` |
| D5 | 删除审计含 reviewer/reason/ts | PASS | `reviewer=alice` |
| D6 | reject → active 且 last_access 刷新为 now | PASS | `last_access=1700000000.0` |
| D7 | reject 后 89 天仍存活 | PASS | `89d压缩=False` |
| D8 | reject 后满 90 天可再压缩 | PASS | `90d压缩=True` |
| D9 | `delete_erase_text=true` → 真擦正文 | PASS | `content=[已擦除]` |

### E. 幂等 / 多副本 / 审计（8 条，8 PASS）

| 编号 | 用例 | 结果 | 关键证据 |
|---|---|---|---|
| E1 | 同时钟连续 10 次重扫，审计严格不增长 | PASS | `10次均 (0,0,2)` |
| E2 | 多副本不一致 → touch 后完全一致 | PASS | `flat.last=tier.last=NOW` |
| E3 | 多副本不一致以 primary（扁平）为准 | PASS | `被压缩=False` |
| E4 | 同步不得用老副本覆盖新副本 last_access | PASS | `flat.last 保持 NOW-1d` |
| E5 | `audit_enabled=false` → 不产生审计 | PASS | `audit_exists=False` |
| E6 | 审计按 node/action 过滤 | PASS | `by_node=1, by_action=2` |
| E7 | 旧层级副本回写不触发重复压缩/审计增长 | PASS | `recompress=0, audit 1->1` |
| E8 | 老节点 mtime 回退不触发重复压缩/审计增长 | PASS | `recompress=0, audit 1->1` |

### F. 豁免 / 压缩后审（6 条，6 PASS）

| 编号 | 用例 | 结果 | 关键证据 |
|---|---|---|---|
| F1 | 全局精选层 900 天跳过 TTL | PASS | `state=active` |
| F2 | `is_summary=true` 900 天跳过 TTL | PASS | `state=active` |
| F3 | `kind=summary` 900 天跳过 TTL | PASS | `state=active` |
| F4 | 对照组普通 900 天节点入候选 | PASS | `state=delete_candidate` |
| F5 | review_compression 通过 → `review_state=keep` | PASS | `review=keep` |
| F6 | review_compression 驳回 → active + 刷新时钟 | PASS | `state=active, last_access=NOW` |

### G. 防污染 / 纯加法（6 条，6 PASS）

| 编号 | 用例 | 结果 | 关键证据 |
|---|---|---|---|
| G1 | 不改 `library_bridge._backend` | PASS | `before=after=None` |
| G2 | 不改 `DedupConfig` 默认值 | PASS | 快照一致 |
| G3 | 不改 `kb_container.DEFAULT_KB_ROOT` | PASS | `.../data/knowledge-base` |
| G4 | `LocalFSBackend` 默认 root 仍 `/tmp/neuro-library` | PASS | `default_root=/tmp/neuro-library` |
| G5 | 子进程验证 import 前后老模块快照一致 | PASS | `same=True, rc=0` |
| G6 | 零污染生产 `data/knowledge-base` | PASS | `before=10项, after=10项` |

---

## 三、架构变更对 C 组的更新（本轮如实记录）

### 3.1 变更背景与基线复现

用户明确纠正架构：① 精简提炼是**独立功能**（90 天与提炼无关）；② 90 天**纯归档待审，不产摘要**；③ 120 天删除候选不变；④ 自动 + 手动提炼都要。编码者已完成解耦重构：新增 `distill()` / `distill_pending()`，`compress_once()` 不再生成摘要。

本轮基线实测（更新前脚本）：

```
$ python3 demo/verify_kb_manager_adversarial.py
FAIL | C1 ... method=None, summary=None
...（C1-C8 全 FAIL，C9 PASS）
Traceback (most recent call last):
  File ".../verify_kb_manager_adversarial.py", line 295, in main
    sum_flat = rr / _safe_name(DISTILLED) / (s_id + ".node.json")
TypeError: unsupported operand type(s) for +: 'NoneType' and 'str'
```
→ 与主理人核验一致：C 组过时预期 + C10 崩溃导致 D-G 组未执行（主理人临时诊断副本跳过 C 组后为 42/51 PASS、D/E/F/G 全绿）。这些是**测试脚本过时的预期表现，非产品缺陷**。

### 3.2 C 组如何改（提炼走 distill、摘要节点读字段）

| 项 | 旧脚本（过时契约） | 新脚本（新架构契约） |
|---|---|---|
| 触发方式 | `mm.compress_once(now=NOW)` 产摘要 | `mm.distill(nn, now=NOW)` 独立提炼（judge 仍由 manager 构造注入） |
| C1-C5 断言源 | 原节点 `nd.compress_method` / `nd.compressed_summary` | 摘要节点 `sd.content` / `sd.compress_method`，原节点 `nd.distill_method`，`distill()` 返回值 `method`——**三处一致性同时断言** |
| C6/C7 断言源 | compress 触发后捕获 judge prefix/tail | distill 触发后捕获 judge prefix/tail（prefix 与 4000 字截断契约不变） |
| C8 断言源 | 原节点 `compressed_summary` | 摘要节点 `content`（注入文本仍只在 untrusted tail） |
| C9 | 保持不变 | 保持不变（正则格式解析基线） |
| C10 断言源 | `compress_once()["compressed"][0]["summary_node_id"]` | `distill()` 返回的 `summary_node_id`；断言摘要节点 `is_summary/kind/source_node_id`，原节点 `distill_method` |

**字段口径说明（按产品实现核实，非按描述硬套）**：摘要节点内部方法字段仍为历史名 `compress_method`（产品 docstring 声明「保持兼容」），原节点为 `distill_method`，`distill()` 返回值为 `method`。C1-C5 断言这三处一致，避免只测单点造成漏检。

### 3.3 C10 None 崩溃修复（防御式断言，不掩盖问题）

```python
# 修复前：s_id=None 直接拼路径 → TypeError 崩溃，D-G 组整组不执行
s_id = sc["compressed"][0]["summary_node_id"]
sum_flat = rr / _safe_name(DISTILLED) / (s_id + ".node.json")   # None + str → 崩溃

# 修复后：先判空，None 直接判 FAIL 并给出 evidence，绝不拼路径
s_id = str(sr.get("summary_node_id") or "")
sum_flat = rr / _safe_name(DISTILLED) / (s_id + ".node.json") if s_id else None
check(..., bool(s_id) and sum_flat is not None and sum_flat.is_file() and ...,
      f"summary_node_id={s_id or 'None/缺失'}, ...")
```
→ 若产品真返回 None，C10 会以**带证据的 FAIL** 暴露问题，同时 D-G 组照常执行，不再因脚本异常中断整轮验证。

### 3.4 新增 H 组覆盖的新架构关键契约

H1 独立提炼不改生命周期（仍 active / 仍可 search）、H2+H2b 幂等与 force 重提炼、H3 90 天纯归档不产摘要、H4 已有摘要关联引用、H5+H5b+H5c distill_pending 批量/有界/跳过豁免、H6+H6b 配置可观测、H7 错误路径、H8 审计 action。共 12 条，全 PASS。

### 3.5 断言强度声明

本轮**未删任何断言、未放宽预期、未跳过用例**：C 组每条断言从「原节点 2 字段」升级为「返回值 + 原节点 + 摘要节点三处一致」，检查面比旧脚本更严。C10 的 None 防御是** crash 防护**，把「脚本异常崩溃」改成「带证据的 FAIL」，不降低判定标准。

---

## 四、历史缺陷记录（上一轮，均已修复并经复测验证）

> 本节为上一轮对抗测试的归档记录，与本轮架构变更无关；三条缺陷均已由编码者返工修复并复测确认。测试工程师未介入实现改动。

### 【P1-1｜已修复】judge 误返回「标签\|1.0 置信度」未降级，伪造 LLM 语义摘要
- **原发现**：`_VERDICT_ONLY` 置信度片段不覆盖 `1.0`，`PASS|1.0` 被当语义摘要。首轮 C2 FAIL。
- **修复后复测**：C2 PASS，`method=judge_fallback_extractive`，未伪造语义摘要。**本轮新架构下 C2 仍 PASS**（三处一致）。

### 【P1-2｜已修复】多副本不同步以层级副本为事实来源，误压缩 + 访问记录丢失 + 重复审计
- **原发现**：`_index()` 以排序首路径为事实来源，E3/E4/E7 FAIL。
- **修复后复测**：E3/E4/E7 PASS，取扁平 primary 与较新 last_access。**本轮仍 PASS**。

### 【P2-1｜已修复】`_as_epoch` 文档承诺的 captured_at/created_at 回退未实现
- **修复后复测**：B12 PASS，实测返回 `1640995200.0`（captured_at 真值）。**本轮仍 PASS**。

---

## 五、B12 断言笔误的历史修正（测试脚本自身，非产品缺陷）

上一轮 B12 曾硬编码错误期望 `1672531200.0`（实为 2023-01-01，而造数据为 2022-01-01）。经主理人 `date` 核实后，改为从造数据动态计算 `expect_epoch = datetime.fromisoformat(captured_at.replace("Z","+00:00")).timestamp()`，断言语义不变（验证 last_access 缺失时优先回退 captured_at 而非 mtime）。修正后 B12 由 FAIL 转 PASS，**本轮 63/63 中包含该修正**。此项只改测试脚本，产品实现未因笔误被改动。

---

## 六、与主理人重点核查 / 编码者自检的差异

### 1. 稳定性与零退化

- **本对抗脚本**：首次 + 连续 3 次复跑，4/4 均 **63/63 PASS，退出码 0**。
- **全套旧脚本复跑（零退化）**：

| 脚本 | 结果 | 退出码 |
|---|---|---|
| `verify_dispatch.py` | 中枢投递链路全部真实可达 | 0 |
| `verify_extensions_adversarial.py` | 25/25 PASS | 0 |
| `verify_extensions_local.py` | PASS=46 FAIL=0 | 0 |
| `verify_full.py` | 跑通（LLM Key 缺失降级属预期） | 0 |
| `verify_fusion_smoke.py` | PASS=14 FAIL=0 | 0 |
| `verify_judge_llm_mock.py` | 13/13 PASS | 0 |
| `verify_kb_container.py` | 9/9 PASS | 0 |
| `verify_kb_manager.py` | 30/30 PASS | 0 |
| `verify_library_mcp_mock.py` | 11/11 PASS | 0 |
| `verify_upgrades.py` | 跑通（mock 口径） | 0 |
| `regression_baseline.py` | 跑通 | 0 |

→ 全部退出码 0，无回归。

### 2. 未改产品代码核查（本轮）

```
$ stat -c '%y %n' orchestrator/kb_manager.py orchestrator/kb_manager_config.py \
    demo/verify_kb_manager.py demo/kb_manager_cli.py demo/verify_kb_manager_adversarial.py
2026-11-22 12:31:38  orchestrator/kb_manager.py
2026-11-22 12:31:49  orchestrator/kb_manager_config.py
2026-11-22 12:34:40  demo/verify_kb_manager.py
2026-11-22 12:32:19  demo/kb_manager_cli.py
2026-11-22 12:38:51  demo/verify_kb_manager_adversarial.py   ← 本轮唯一改动文件
```
→ 产品代码与编码者自检脚本 mtime 停留在编码者重构时段（12:31–12:34），本轮测试会话唯一改动为对抗脚本（12:38:51）与本报告。项目非 git 仓库，以 mtime 佐证。

### 3. 编码者自检未覆盖、由本对抗测试补上的对抗面

| 覆盖缺口 | 本测试编号 | 最终结果 |
|---|---|---|
| 精确 90.0 / 120.0 边界 | B1/B10 | PASS（inclusive） |
| last_access ISO/数字串/非法串/缺失/负数/未来 | B3-B9 | PASS |
| judge `PASS\|1.0` / 异常 / 空白 / 超长 / 注入（独立 distill 路径） | C2-C8 | PASS |
| 摘要节点落盘布局与方法字段三处一致 | C10 | PASS |
| 独立提炼不改生命周期 / 幂等 / force | H1/H2/H2b | PASS |
| 90天纯归档不产摘要 / 已有摘要关联引用 | H3/H4 | PASS |
| distill_pending 批量有界与跳过豁免 | H5/H5b/H5c | PASS |
| 配置可观测 / 审计 action / 错误路径 | H6/H6b/H7/H8 | PASS |
| 多副本不一致与旧副本回写 | E2-E4/E7 | PASS |
| 防污染与生产零污染 | G1-G6 | PASS |

---

## 七、诚实边界（本测试未能证明的部分）

1. **judge 均为本地 mock**，未接真实 DeepSeek/LLM。C8 只证明「注入文本被放进 untrusted tail、prefix 含角色约束、返回值原样落盘」的**结构正确性**，不能证明真实 LLM 一定不执行提示注入。
2. **固定时钟 `NOW=1700000000.0`**，未覆盖真实时钟漂移、跨时区/DST、系统时钟大幅回拨。
3. **未测并发**：`_write_rec` / `_audit` 无锁，多线程/多进程同时 `compress_once` / `distill` 的竞态不在本测试范围。
4. **多副本不一致是手工构造的输入**：正常流水线 `_write_rec` 会同步两副本；返工后复测证明该路径已修复，但未覆盖更复杂的多副本时序组合。
5. **B12 曾因测试脚本自身笔误 FAIL，非产品缺陷**：原断言硬编码 `1672531200.0`（2023-01-01），与造数据 `2022-01-01` 不符；已改为动态计算期望值并复测 PASS。此项修正只发生在测试脚本。
6. **本次 C 组更新是适配架构变更，不是弱化测试**：旧契约「compress 产摘要」已被产品移除，本测试不再断言该已废弃路径；新契约改由 `distill` 验证，断言强度只增不减（见 3.5）。C10 的 None 防御是 crash 防护，遇到产品真返回 None 仍会带证据 FAIL。
7. **摘要节点方法字段命名不一致（建议级，不阻塞）**：产品 docstring 声明摘要节点内部字段保留历史名 `compress_method`，而原节点为 `distill_method`、`distill()` 返回值为 `method`。本测试已按实际实现断言三处一致；但命名不一致对后续维护者易造成误解，建议后续版本统一（或补一条兼容注释/映射）。**仅记录建议，未改动产品代码。**
8. **CLI 的 `auto_distill_enabled=false` 关闭分支未直接用 CLI 命令覆盖**（H6 只验证 status 可观测、CLI 端到端验证默认开启路径）；该分支逻辑简单（直接返回 `enabled:false`），建议后续补一条 CLI 用例。不阻塞。
9. 本测试**未修改任何交付源码**；`demo/verify_kb_manager_adversarial.py` 与本报告为唯一涉及文件，运行产物全部落在 `/tmp`。

---

## 八、最终结论

**PASS（63/63 PASS，退出码 0；4/4 次稳定性复跑全绿）。**

- 因架构变更（提炼独立化、90 天纯归档）过时的 C 组已按新契约重写：提炼统一走 `distill()`，摘要断言改从摘要节点 `content` / 方法字段与原节点 `distill_method` 读取，并修复 C10 的 None 崩溃；D-G 组恢复正常执行。
- 新增 H 组 12 条覆盖新架构关键契约（独立提炼不改生命周期、幂等/force、90 天纯归档不产摘要、已有摘要关联引用、批量提炼有界与豁免、配置可观测、审计与错误路径），全部 PASS。
- 必跑命令清单（启动验证 + 端到端 + 错误路径 + 语法验证）真实执行并留证；SDK 清单按「未使用 CodeBuddy Agent SDK」记 N/A；全套 11 个旧脚本零退化。
- 上一轮三项缺陷（P1-1 / P1-2 / P2-1）经复测仍保持修复状态；测试工程师全程**只报问题、不改实现**，未触碰任何交付源码。
- **问题分级：阻断 0 / 缺陷 0 / 建议 2（见第七节 7、8）。结论：可交付。**
