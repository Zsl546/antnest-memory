#!/usr/bin/env bash
# ============================================================
# 注释版本：2026-11-29-v2
# 语言与运行环境：Bash 4+；依赖 codex CLI、项目 Python 3.11 与 TOML 解析。
# 命名格式：变量使用大写下划线，函数使用 lower_snake_case，外部命令保留原标识符。
# 文件目的：把生成配置中的 neuro-brain MCP 段幂等合并到 Codex 配置，并安全安装全局指令。
# 主要实现逻辑：检测路径与工具 → 用 Python 按节替换 MCP 配置 → 备份后写入 → 分别处理 AGENTS.md → 输出验证命令。
# 方案优势：按 TOML 语义只替换目标节，而不是覆盖整份配置；先写临时文件并比较内容，减少误伤用户配置并保证重复执行无副作用。
# neuro-brain → codex CLI 一键挂载（幂等，可重复执行）
# 用法：bash demo/mount_to_codex.sh
# 可选：CODEX_HOME=/path/to/custom/codex bash demo/mount_to_codex.sh
# 配置唯一真源：config/codex-config.generated.toml
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
GEN_TOML="$PROJECT_ROOT/config/codex-config.generated.toml"
VENV_PY="$PROJECT_ROOT/.venv/bin/python"
AGENTS_SRC="$PROJECT_ROOT/AGENTS.md"
GUARDIAN_ENTRY="$PROJECT_ROOT/orchestrator/mcp_server_guardian.py"
CODEX_HOME_DIR="${CODEX_HOME:-$HOME/.codex}"
CODEX_CFG="$CODEX_HOME_DIR/config.toml"
CODEX_AGENTS="$CODEX_HOME_DIR/AGENTS.md"
TS="$(date +%Y%m%d-%H%M%S)"

# 函数说明：log
# 目的：把普通进度写入标准输出。
# 输入：位置参数 `$*`，由调用方拼接为一行文本。
# 输出：以 `[mount]` 前缀输出到 stdout。
# 副作用：仅写标准输出，不修改文件。
# 优势：统一日志格式，相比散落 echo 更容易检索和重定向。
log()  { printf '[mount] %s\n' "$*"; }

# 函数说明：warn
# 目的：输出不会立即中止流程的警告。
# 输入：位置参数 `$*`。
# 输出：以 `[mount] 注意：` 前缀写入 stderr。
# 副作用：仅写标准错误流。
# 优势：把告警与正常结果分流，便于调用方分别采集。
warn() { printf '[mount] 注意：%s\n' "$*" >&2; }

# 函数说明：die
# 目的：输出致命错误并以非零状态终止脚本。
# 输入：位置参数 `$*`。
# 输出：stderr 文本；进程退出码 1。
# 副作用：立即结束当前 shell 脚本，并触发 EXIT trap 清理临时文件。
# 优势：集中定义失败语义，避免不同错误路径返回不一致退出码。
die()  { printf '[mount] 错误：%s\n' "$*" >&2; exit 1; }

# --- 1. codex CLI 探测 ---
if ! command -v codex >/dev/null 2>&1; then
  die "未检测到 codex CLI。请先安装：npm install -g @openai/codex@0.171.0"
fi
log "codex CLI：$(command -v codex)"

# --- 2. 项目根 / venv / 配置源探测 ---
[ -f "$GUARDIAN_ENTRY" ] || die "守护入口不存在：$GUARDIAN_ENTRY（脚本应放在项目 demo/ 下）"
[ -x "$VENV_PY" ] || die "venv python 不存在或不可执行：$VENV_PY"
[ -f "$GEN_TOML" ] || die "配置生成版不存在：$GEN_TOML"
[ -f "$AGENTS_SRC" ] || die "项目 AGENTS.md 不存在：$AGENTS_SRC"
log "项目根：$PROJECT_ROOT"
log "配置源：$GEN_TOML"

mkdir -p "$CODEX_HOME_DIR"

# --- 3. Python 行级合并：替换/注入同名段，保留用户其它 mcp_servers ---
TMP_CFG="$CODEX_CFG.mount.$$.tmp"
# 函数说明：cleanup
# 目的：脚本退出时删除本次运行的临时配置。
# 输入：无位置参数；读取脚本级变量 `$TMP_CFG`。
# 输出：无正常输出。
# 副作用：删除精确拼接出的临时文件，不触碰正式配置。
# 优势：用 trap 保证成功和失败路径都会清理；相比在每个分支手写删除更不容易遗漏。
cleanup() { rm -f "$TMP_CFG"; }
trap cleanup EXIT

if ! "$VENV_PY" - "$GEN_TOML" "$CODEX_CFG" >"$TMP_CFG" <<'PY'
import json
import sys
import tomllib

gen_path, cfg_path = sys.argv[1], sys.argv[2]

def q(value):
    return json.dumps(value, ensure_ascii=False)

with open(gen_path, "rb") as fh:
    data = tomllib.load(fh)
try:
    server = data["mcp_servers"]["neuro-brain"]
    command, args, env = server["command"], server["args"], server["env"]
except (KeyError, TypeError) as exc:
    sys.exit(f"生成配置缺少 [mcp_servers.neuro-brain] 必要字段：{exc}")

block = [
    "[mcp_servers.neuro-brain]",
    f"command = {q(command)}",
    "args = [" + ", ".join(q(a) for a in args) + "]",
    "",
    "[mcp_servers.neuro-brain.env]",
]
block += [f"{k} = {q(v)}" for k, v in env.items()]
block.append("")

try:
    with open(cfg_path, "r", encoding="utf-8") as fh:
        lines = fh.read().splitlines()
except FileNotFoundError:
    lines = []

def is_neuro_header(line):
    s = line.strip()
    return s == "[mcp_servers.neuro-brain]" or s.startswith("[mcp_servers.neuro-brain.")

out = []
insert_at = None
i = 0
while i < len(lines):
    line = lines[i]
    if is_neuro_header(line):
        if insert_at is None:
            insert_at = len(out)
        i += 1
        # 跳到下一个不属于 neuro-brain 的节标题（含其 env 子段与段内注释）
        while i < len(lines):
            s = lines[i].strip()
            if s.startswith("[") and not is_neuro_header(lines[i]):
                break
            i += 1
        continue
    out.append(line)
    i += 1

if insert_at is None:
    insert_at = len(out)
out[insert_at:insert_at] = block
sys.stdout.write("\n".join(out).rstrip() + "\n")
PY
then
  die "合并配置失败（见上方错误）"
fi

# --- 4. 备份 + 写入（内容无变化则跳过，保证幂等） ---
if [ -f "$CODEX_CFG" ] && cmp -s "$TMP_CFG" "$CODEX_CFG"; then
  log "配置已是最新，无需写入（幂等跳过）：$CODEX_CFG"
else
  if [ -f "$CODEX_CFG" ]; then
    cp -p "$CODEX_CFG" "$CODEX_CFG.bak.$TS"
    log "已备份原配置：$CODEX_CFG.bak.$TS"
  fi
  mv "$TMP_CFG" "$CODEX_CFG"
  log "已写入 MCP 配置：$CODEX_CFG"
fi

# --- 5. AGENTS.md：不存在则写入；已存在且不同则备份并提示手动合并 ---
if [ ! -e "$CODEX_AGENTS" ]; then
  cp "$AGENTS_SRC" "$CODEX_AGENTS"
  log "已写入全局指令：$CODEX_AGENTS"
elif cmp -s "$AGENTS_SRC" "$CODEX_AGENTS"; then
  log "全局指令已是最新，跳过：$CODEX_AGENTS"
else
  cp -p "$CODEX_AGENTS" "$CODEX_AGENTS.bak.$TS"
  warn "$CODEX_AGENTS 已存在且内容不同，已备份到 $CODEX_AGENTS.bak.$TS"
  warn "为避免覆盖你的自定义内容，未自动替换。请手动合并："
  warn "  diff -u '$CODEX_AGENTS.bak.$TS' '$AGENTS_SRC'"
  warn "确认无需保留旧内容后可执行：cp '$AGENTS_SRC' '$CODEX_AGENTS'"
fi

# --- 6. 验证指引 ---
log "挂载完成。验证："
log "  1) 运行 codex，输入 /mcp，确认 neuro-brain 已连接（11 工具：7 基础 + 4 个 neuro_guard_*）"
log "  2) codex exec \"先用 neuro_recall 查最近的决策，再回答：我们当时为什么这么选？\""
log "  3) 握手烟测：cd '$PROJECT_ROOT' && PYTHONPATH='$PROJECT_ROOT' .venv/bin/python -m orchestrator.mcp_server_guardian"
log "  4) 配置文件：$CODEX_CFG"
