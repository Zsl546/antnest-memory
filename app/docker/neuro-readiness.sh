#!/usr/bin/env bash
# 注释版本：2026-11-29-v2
# 语言与运行环境：Bash 4+、Python 3、SQLite 与可选 Docker CLI。
# 命名格式：环境变量与脚本变量使用 UPPER_SNAKE_CASE，函数使用 lower_snake_case。
# 文件目的：以结构化 JSONL 检查 Python 导入、数据库可写和容器运行状态。
# 主要实现逻辑：读取可注入路径 → 逐项探测 → 输出 JSON → 汇总 overall → 用退出码表达健康状态。
# 方案优势：所有外部路径和 Docker 命令均可注入，便于对抗测试；临时数据库探测避免改写生产库。
# S4 · 就绪探测（设计 §4）：Python 可导入 + DB 路径可写 + 容器清单健康（Docker 可用时）。
# 纯加法：零 Python 源码触碰；输出结构化 JSON；默认只读，日志路径由环境变量注入，
# 空=仅 stdout，禁止默认写生产目录。
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# 函数说明：解析 Python 可执行文件。
# 目的：同时兼容 Linux/macOS 虚拟环境、Windows 虚拟环境和 PATH 中的系统 Python。
# 输入：可选环境变量 PY。
# 输出：写入 PY 变量。
# 副作用：只读取文件系统。
# 优势：避免脚本在 Windows 因固定使用 .venv/bin/python 而产生假阴性。
if [ -z "${PY:-}" ]; then
  for candidate in "$ROOT/.venv/bin/python" "$ROOT/.venv/Scripts/python.exe"; do
    if [ -x "$candidate" ]; then
      PY="$candidate"
      break
    fi
  done
  PY="${PY:-python}"
fi
# 零污染：就绪日志路径由调用方注入；空则只 stdout
LOG_PATH="${NEURO_READINESS_LOG:-}"
# DB 路径可注入；未注入则用临时探测文件，绝不触碰生产库
PROBE_DB="${NEURO_PROBE_DB:-}"
# Docker 可注入桩（测试用假命令）；空则探测真实 docker
DOCKER_BIN="${DOCKER_BIN:-docker}"

# 函数说明：ts
# 目的：生成 UTC ISO-8601 时间戳。
# 输入：无参数。
# 输出：stdout 输出 UTC 时间文本。
# 副作用：读取系统时钟。
# 优势：统一时间格式，便于日志跨机器排序。
ts() { date -u +%Y-%m-%dT%H:%M:%SZ; }

# 函数说明：emit
# 目的：输出一条 JSON 就绪事件，并按配置追加日志。
# 输入：`$1` level、`$2` check、`$3` ok(0/1)、`$4` detail。
# 输出：stdout JSON 行。
# 副作用：`LOG_PATH` 非空时追加日志；写日志失败不会中断探测。
# 优势：结构化输出比纯文本更易被监控程序解析，同时保留人工可读性。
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
