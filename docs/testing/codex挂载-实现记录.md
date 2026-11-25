# Codex CLI 挂载 · 实现记录（编码工程师 P2）

> 任务：让记忆系统真正、可靠地挂载到 codex CLI，本地联通运行。
> 日期：2026-11-23 · 环境：codex-cli 0.171.0 / Python 3.11 / `.venv/bin/python`
> 边界：未修改 `orchestrator/` 下任何 `.py`，未触碰 `data/` 与 `obsidian-vault/`。

---

## 1. 修复了什么缺陷

原配置片段（两份 toml 均如此）：

```toml
[mcp_servers.neuro-brain]
command = "python3"
args = ["/workspace/neuro-brain/orchestrator/mcp_server.py"]
```

直接以脚本方式执行 `.py` 会失败：

```
ImportError: attempted relative import with no known parent package
```

根因：`orchestrator/mcp_server.py` 第 23 行使用相对导入 `from .brain import NeuroBrain`；守护入口
`orchestrator/mcp_server_guardian.py` 第 16-17 行同样使用 `from . import mcp_server` /
`from .guardian import guardian_runtime`。以文件路径直接启动时 `__package__` 为空，相对导入无父包可依。

修复：**模块方式启动 + 注入 PYTHONPATH**，并把 command 指向 venv 内 python（保证 MCP SDK 依赖可见）。

## 2. 正确启动方式

```bash
cd /workspace/neuro-brain
PYTHONPATH=/workspace/neuro-brain .venv/bin/python -m orchestrator.mcp_server_guardian
```

配置等价写法：

```toml
[mcp_servers.neuro-brain]
command = "/workspace/neuro-brain/.venv/bin/python"
args = ["-m", "orchestrator.mcp_server_guardian"]

[mcp_servers.neuro-brain.env]
PYTHONPATH = "/workspace/neuro-brain"
```

不依赖 `cwd` 字段：codex 启动子进程时工作目录不可控，PYTHONPATH 是已实测可行的方案（`codex mcp list` 中 Cwd 显示为 `-` 仍可解析）。

## 3. 交付物清单

| # | 路径 | 说明 |
|---|---|---|
| 1 | `config/codex-config.toml` | 源模板：占位符版，模块启动 + PYTHONPATH，默认守护入口，基础入口（7 工具）作注释备选，三个引擎开关默认 `"0"` 并保留启用说明 |
| 2 | `config/codex-config.generated.toml` | 生成版：本机真实路径 `/workspace/neuro-brain`，与源模板同结构，是挂载脚本的唯一配置真源 |
| 3 | `demo/mount_to_codex.sh` | 一键挂载脚本：`set -euo pipefail`、中文输出、探测 codex/venv/配置源、Python 行级合并（同名段替换、不破坏其它 mcp_servers）、自动备份、AGENTS.md 安全处理、可执行位 |
| 4 | `04-test/codex挂载-实现记录.md` | 本文档 |

脚本设计要点：
- 配置合并用 `tomllib` 读 generated.toml → 生成规范 TOML 段 → 行级定位并替换 `[mcp_servers.neuro-brain]` 及其所有子段；无同名段则插入；内容无变化则跳过写入（幂等）。
- `~/.codex/config.toml` 变更前后备份为 `.bak.<时间戳>`；支持 `CODEX_HOME` 覆盖，便于隔离测试。
- `~/.codex/AGENTS.md`：不存在则复制；已存在且相同则跳过；**已存在且不同则备份并提示手动合并，不自动覆盖**（保护用户自定义全局指令）。

## 4. 实测证据（可复现）

1. **守护入口握手**（隔离 DB 路径，未碰生产数据）：
   - stdout：`{"jsonrpc":"2.0","id":1,"result":{"capabilities":{"tools":{"listChanged":false}},"protocolVersion":"2024-11-05","serverInfo":{"name":"neuro-brain","version":""}}}`
   - stderr：`[guardian] {"installed": true, ..., "tools_added": ["neuro_guard_action","neuro_guard_config","neuro_guard_incidents","neuro_guard_status"], "threads": {...}, "persistence": "sqlite"}`
2. **codex 原生解析**（隔离 `CODEX_HOME=/tmp/nb-codex-home`）：
   `codex mcp list` 输出 `neuro-brain` 行：`enabled`，Command=`/workspace/neuro-brain/.venv/bin/python`，Args=`-m orchestrator.mcp_server_guardian`，6 个 env 变量全部识别。
3. **合并/幂等**：预置 `filesystem` + 旧 `neuro-brain` + `other` 三段，首跑后 `servers=['filesystem','neuro-brain','other']`、neuro 段计数=1；二次运行输出「配置已是最新，无需写入」，无重复备份。

## 5. 挂载后如何验证

```bash
# 一键挂载（本机）
bash /workspace/neuro-brain/demo/mount_to_codex.sh

# A. codex 原生确认（不进交互）
CODEX_HOME=${CODEX_HOME:-$HOME/.codex} codex mcp list   # neuro-brain 状态应为 enabled

# B. 交互确认
codex            # 启动后输入 /mcp，查看 neuro-brain 的 11 个工具
                 # 7 基础：neuro_remember/recall/correct/status/submit_output/get_guidance/ingest
                 # 4 守护：neuro_guard_status/incidents/action/config

# C. 端到端调用
codex exec "先用 neuro_recall 查最近的决策，再回答：我们当时为什么这么选？"

# D. 直接握手烟测（脱离 codex 也能验证入口）
cd /workspace/neuro-brain && PYTHONPATH=/workspace/neuro-brain .venv/bin/python -m orchestrator.mcp_server_guardian
```

## 6. 默认假设与可推翻点

- **默认假设**：依据历史裁决「激进全开、守护系统挂载」，默认挂载守护入口
  `orchestrator.mcp_server_guardian`（7 基础 + 4 守护 = 11 工具）。
- **可推翻点 1（入口）**：若只要 7 个基础工具，把 `args` 改为 `["-m", "orchestrator.mcp_server"]` 即可；
  两个入口二选一，不可同名并存。两份 toml 均已写清切换方法。
- **可推翻点 2（引擎开关）**：`NEURO_ENABLE_HINDSIGHT/LORE/MOS` 默认 `"0"`（本地降级正常）。有 Key 后改 `"1"` 并补 URL。
- **可推翻点 3（AGENTS.md）**：脚本不覆盖已有全局指令，需人工合并后 `~/.codex/AGENTS.md` 才包含本项目纪律；若用户已有自己的全局指令，应主动合并差异而非直接 cp。
- **可推翻点 4（路径）**：generated 版硬编码 `/workspace/neuro-brain`；换机时用源模板替换占位符后重新生成，或手工同步路径。

## 7. 未做 / 注意

- 未执行对真实 `~/.codex/` 的挂载（改用隔离 `CODEX_HOME` 验证），避免改动用户既有环境；本机实际挂载由使用者/主理人执行脚本完成。
- 本次未改任何业务 `.py`，故后台全量验证的哈希基线不受影响。
