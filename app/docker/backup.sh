#!/usr/bin/env bash
# 注释版本：2026-11-29-v2
# 语言与运行环境：Bash 4+、Python 3、Docker CLI、SQLite 3。
# 命名格式：环境变量使用 UPPER_SNAKE_CASE，局部变量使用 UPPER_SNAKE_CASE 或 lower_snake_case。
# 文件目的：备份本地 SQLite 主库、环境脑数据库和关键 Docker 数据卷。
# 主要实现逻辑：建立时间戳目录 → 用 VACUUM INTO 热备 SQLite → 遍历环境库 → 通过临时 Alpine 容器打包卷。
# 方案优势：VACUUM INTO 在不长时间锁库的情况下生成一致副本；容器卷只读挂载后打包，避免直接复制活跃数据库文件。
# 数据备份（批次7）：SQLite VACUUM INTO 在线热备 + docker 卷备份
# 用法：bash docker/backup.sh [备份输出目录]
set -euo pipefail

OUT="${1:-/workspace/neuro-brain/backups}"
TS="$(date +%Y%m%d-%H%M%S)"
DEST="$OUT/$TS"
mkdir -p "$DEST"

echo "[1/3] 备份本地记忆库（SQLite 在线热备，VACUUM INTO 不锁库）..."
DB="${NEURO_DB_PATH:-$HOME/.neuro-brain/memory.db}"
if [ -f "$DB" ]; then
  python3 - "$DB" "$DEST/memory.db" <<'PY'
import sqlite3, sys
src, dst = sys.argv[1], sys.argv[2]
c = sqlite3.connect(src)
c.execute("VACUUM INTO ?", (dst,))
c.close()
print("  ->", dst)
PY
else
  echo "  (本地库不存在，跳过: $DB)"
fi

echo "[2/3] 备份环境大脑 DB..."
for f in "${HOME}/.neuro-brain/envs/"*.db; do
  [ -f "$f" ] || continue
  python3 - "$f" "$DEST/$(basename "$f")" <<'PY'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1]); c.execute("VACUUM INTO ?", (sys.argv[2],)); c.close()
PY
done

echo "[3/3] 备份容器卷（lore-pgvector / neo4j / qdrant / hindsight）..."
for VOL in docker_lore-db-data docker_mos-neo4j-data docker_mos-qdrant-data docker_hindsight-data; do
  docker run --rm -v "$VOL":/data -v "$DEST":/backup alpine \
    sh -c "tar czf /backup/${VOL}.tar.gz -C /data ." 2>/dev/null && echo "  -> ${VOL}.tar.gz" || echo "  (跳过 $VOL)"
done

echo "✅ 备份完成: $DEST"
