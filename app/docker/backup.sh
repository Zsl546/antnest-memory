#!/usr/bin/env bash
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
