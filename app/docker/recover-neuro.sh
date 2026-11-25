#!/usr/bin/env bash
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

ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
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
