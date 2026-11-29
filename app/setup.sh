#!/usr/bin/env bash
# 注释版本：2026-11-29-v2
# 语言与运行环境：Bash 4+、Python 3、pip、可选 Docker Compose。
# 命名格式：环境变量使用 UPPER_SNAKE_CASE，路径变量使用大写短名，外部标识符保留原文。
# 文件目的：建立蚁巢本地 Python 环境、安装编辑器、生成 Codex 配置并初始化记忆库。
# 主要实现逻辑：创建 venv → 安装项目 → 生成 `neuro` CLI → 替换路径生成 TOML → 首次状态检查 → 可选启动 Hindsight。
# 方案优势：把安装步骤限制在独立虚拟环境，并让配置由模板生成；相比全局 pip 安装，可避免依赖污染和路径漂移，重复执行也更容易恢复。
# ============================================================
# 蚁巢一键安装脚本
# 在本地搭建 AntNest Memory —— 五工具统一编排
# 用法: bash setup.sh [--with-engines]
#   默认: 安装本地核心（无 Key 也可完整运行降噪闭环）
#   --with-engines: 额外拉取 Hindsight 引擎容器（需 Docker + Key/订阅）
# ============================================================
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$ROOT/.venv"
DATA="$ROOT/data"

echo "🧠 AntNest Memory 安装开始"
echo "   项目目录: $ROOT"

# 1) Python 虚拟环境（隔离，避免与 lore-kb/lore-sdk 污染全局）
echo "① 创建隔离虚拟环境..."
python3 -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -q mcp   # MCP SDK（可选，失败不阻断核心）

# 2) 安装编排器为可编辑包
echo "② 安装 Neuro-Orchestrator..."
"$VENV/bin/pip" install -q -e "$ROOT"

# 3) 生成 CLI 启动器
mkdir -p "$DATA"
cat > "$VENV/bin/neuro" <<EOF
#!/usr/bin/env bash
exec "$VENV/bin/python" -m orchestrator.cli "\$@"
EOF
chmod +x "$VENV/bin/neuro"

# 4) 生成实际 config.toml（替换路径占位符）
echo "③ 生成 Codex MCP 配置..."
CFG="$ROOT/config/codex-config.generated.toml"
sed -e "s|/absolute/path/to/neuro-brain|$ROOT|g" \
    "$ROOT/config/codex-config.toml" > "$CFG"
echo "   已生成: $CFG"
echo "   👉 请把其中 [mcp_servers.neuro-brain] 段落合并进 ~/.codex/config.toml"

# 5) 初始化记忆库 + 首次快照
echo "④ 初始化记忆库..."
"$VENV/bin/neuro" status

# 6) 可选：拉起引擎容器
if [[ "${1:-}" == "--with-engines" ]]; then
  echo "⑤ 拉取 Hindsight 引擎（可能需要几分钟）..."
  cd "$ROOT/docker"
  cp -n .env.example .env || true
  docker compose --profile hindsight up -d hindsight
  echo "   Hindsight API: http://localhost:8888  UI: http://localhost:9999"
  echo "   ⚠️ 记得在 .env 填 LLM_API_KEY 或确认 openai-codex 订阅可用"
fi

echo ""
echo "✅ 安装完成！"
echo "   验证: $VENV/bin/neuro status"
echo "   演示: $VENV/bin/python $ROOT/demo/demo.py"
echo "   MCP : 把生成的配置合并进 ~/.codex/config.toml 后重启 Codex"
