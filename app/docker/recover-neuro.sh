#!/usr/bin/env bash
# 注释版本：2026-11-29-v2
# 语言与运行环境：Bash 4+ 与 Docker Compose。
# 命名格式：环境变量使用 UPPER_SNAKE_CASE，函数使用 lower_snake_case，容器名保留原标识。
# 文件目的：在显式白名单和 `--apply` 双重约束下恢复指定容器，并记录 JSONL 审计事件。
# 主要实现逻辑：解析参数 → 校验白名单和确认开关 → dry-run 或逐容器 stop/start → 汇总退出码。
# 方案优势：默认 dry-run 和空白名单拒绝操作能防止误重启；相比无条件 compose restart，影响面可控且可审计。
# S4 · 自动恢复（设计 §4）：对白名单容器 down→up，默认 dry-run，须 --apply 显式确认。
# 安全阀：白名单为空 → 即便 --apply 也拒绝操作任何容器；幂等；逐行 JSONL 记动作与退出码。
# 诚实边界：脚本不能让 Docker daemon 自身自愈；daemon 未运行时本脚本亦无法工作。
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DOCKER_BIN="${DOCKER_BIN:-docker}"
COMPOSE_FILE="${COMPOSE_FILE:-$ROOT/docker/docker-compose.yml}"
# 白名单由环境变量注入（逗号分隔），默认空 → 拒绝一切操作
ALLOWLIST="${NEURO_CONTAINER_ALLOWLIST:-}"
REQUIRE_APPLY="${NEURO_REQUIRE_APPLY:-1}"   # 1=必须 --apply
LOG_PATH="${NEURO_RECOVER_LOG:-}"            # 空=仅 stdout
APPLY=0
for arg in "$@"; do
  case "$arg" in
    --apply) APPLY=1 ;;
    *) echo "未知参数: $arg" >&2; exit 2 ;;
  esac
done

# 函数说明：ts
# 目的：生成 UTC ISO-8601 时间戳。
# 输入：无参数。
# 输出：stdout 时间文本。
# 副作用：读取系统时钟。
# 优势：为每一条恢复审计记录提供统一时间口径。
ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# 函数说明：emit
# 目的：输出并可选追加一条恢复审计 JSON。
# 输入：`$1` action、`$2` target、`$3` mode、`$4` exit、`$5` detail。
# 输出：stdout JSON 行。
# 副作用：`LOG_PATH` 非空时追加日志；写日志失败不改变容器操作结果。
# 优势：把计划、成功、拒绝和汇总统一成可机读事件。
emit() {  # emit <action> <target> <mode> <exitcode> <detail>
  local line
  line=$(printf '{"ts":"%s","action":"%s","target":"%s","mode":"%s","exit":%s,"detail":"%s"}' \
    "$(ts)" "$1" "$2" "$3" "$4" "$5")
  printf '%s\n' "$line"
  if [ -n "$LOG_PATH" ]; then printf '%s\n' "$line" >> "$LOG_PATH" 2>/dev/null || true; fi
}

# 解析白名单
IFS=',' read -r -a ALLOW <<< "$ALLOWLIST"
ALLOW=("${ALLOW[@]// /}")
valid=()
for c in "${ALLOW[@]}"; do [ -n "$c" ] && valid+=("$c"); done

# 安全阀 1：白名单为空 → 拒绝操作（即便 --apply）
if [ ${#valid[@]} -eq 0 ]; then
  emit reject none dry_run 0 "白名单为空，拒绝操作任何容器（安全阀）"
  exit 0
fi

# 安全阀 2：require_apply=true 且未带 --apply → 仅打印计划
if [ "$REQUIRE_APPLY" = "1" ] && [ "$APPLY" -ne 1 ]; then
  for c in "${valid[@]}"; do emit plan "$c" dry_run 0 "将执行 down→up（未 --apply，零操作）"; done
  emit summary none dry_run 0 "dry-run：容器零操作"
  exit 0
fi

# --apply 真正执行（逐容器 down→up，记录退出码，幂等：仅对白名单）
overall=0
for c in "${valid[@]}"; do
  if [ "$APPLY" -eq 1 ]; then
    "$DOCKER_BIN" compose -f "$COMPOSE_FILE" stop "$c" >/dev/null 2>&1
    "$DOCKER_BIN" compose -f "$COMPOSE_FILE" start "$c" >/dev/null 2>&1
    rc=$?
    emit recover "$c" apply "$rc" "down→up"
    [ "$rc" -ne 0 ] && overall=1
  fi
done
emit summary none apply "$overall" "0=成功,非0=需人工"
exit "$overall"
