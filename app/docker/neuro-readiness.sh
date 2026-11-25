#!/usr/bin/env bash
# S4 · 就绪探测（设计 §4）：Python 可导入 + DB 路径可写 + 容器清单健康（Docker 可用时）。
# 纯加法：零 Python 源码触碰；输出结构化 JSON；默认只读，日志路径由环境变量注入，
# 空=仅 stdout，禁止默认写生产目录。
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${PY:-$ROOT/.venv/bin/python}"
# 零污染：就绪日志路径由调用方注入；空则只 stdout
LOG_PATH="${NEURO_READINESS_LOG:-}"
# DB 路径可注入；未注入则用临时探测文件，绝不触碰生产库
PROBE_DB="${NEURO_PROBE_DB:-}"
# Docker 可注入桩（测试用假命令）；空则探测真实 docker
DOCKER_BIN="${DOCKER_BIN:-docker}"

ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }
emit() {  # emit <level> <check> <ok:0/1> <detail>
  local line
  line=$(printf '{"ts":"%s","level":"%s","check":"%s","ok":%s,"detail":"%s"}' \
    "$(ts)" "$1" "$2" "$3" "$4")
  printf '%s\n' "$line"
  if [ -n "$LOG_PATH" ]; then printf '%s\n' "$line" >> "$LOG_PATH" 2>/dev/null || true; fi
}

overall=0

# 1) Python 可导入
if [ -x "$PY" ] && "$PY" -c "import orchestrator.mcp_server" >/dev/null 2>&1; then
  emit info python_import 1 "ok"
else
  emit error python_import 0 "import failed"; overall=1
fi

# 2) DB 路径可写（注入优先，否则临时文件，绝不写生产目录）
if [ -n "$PROBE_DB" ]; then
  probe="$PROBE_DB"
else
  probe="$(mktemp -u /tmp/neuro-ready-XXXXXX.db)"
fi
if "$PY" - "$probe" <<'PY' >/dev/null 2>&1
import sqlite3, sys
c = sqlite3.connect(sys.argv[1])
c.execute("CREATE TABLE IF NOT EXISTS _probe(x INTEGER)")
c.execute("INSERT INTO _probe(x) VALUES(1)")
c.commit(); c.close()
PY
then
  emit info db_writable 1 "ok"
  [ "$probe" != "$PROBE_DB" ] && rm -f "$probe" 2>/dev/null || true
else
  emit error db_writable 0 "db not writable"; overall=1
fi

# 3) 容器清单健康（Docker 可用时；不可用=skipped，不判失败，诚实标注环境边界）
if command -v "$DOCKER_BIN" >/dev/null 2>&1 && "$DOCKER_BIN" info >/dev/null 2>&1; then
  if "$DOCKER_BIN" compose -f "$ROOT/docker/docker-compose.yml" ps --status=running 2>/dev/null | grep -q .; then
    emit info containers 1 "running"
  else
    emit warn containers 0 "no running containers (需人工确认)"; overall=1
  fi
else
  emit info containers 1 "skipped: docker 不可用（环境边界，非失败）"
fi

emit info readiness_overall "$overall" "0=healthy,1=needs_attention"
exit "$overall"
