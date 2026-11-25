#!/usr/bin/env bash
# ============================================================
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

log()  { printf '[mount] %s\n' "$*"; }
warn() { printf '[mount] 注意：%s\n' "$*" >&2; }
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
