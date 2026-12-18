"""修正 lore-sdk 1.4.2 的 SQLite→PostgreSQL 迁移兼容问题。

上游迁移器存在两处与 1.4.2 自身 schema 不一致的行为：
1. PostgreSQL 的 schema_migrations 使用 filename 列，却被按 version 列读取；
2. SQLite 的 ISO 时间字符串被直接传给 asyncpg 的 timestamptz 参数。

本脚本仅在镜像构建时修改已安装的第三方迁移命令，不改变 Lore 的运行时或业务逻辑。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：修正 lore-sdk 1.4.2 的 SQLite→PostgreSQL 迁移兼容问题。 上游迁移器存在两处与 1.4.2 自身 schema 不一致的行为： 1. PostgreSQL 的 schema_migrations 使用 filename 列，却被按 version 列读取； 2. SQLite 的 ISO 时间字符串被直接传给 asyncpg 的 timestamptz 参数。 本脚本仅在镜像构建时修改已安装的第三方迁移命令，不改变 Lore 的运行时或业务逻
# 主要实现逻辑：先加载依赖与符号，定义 1 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------

from pathlib import Path


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `replace_once`。
# 目的：实现 `replace_once` 对应的单一职责，供模块内或外部调用
# 输入：`source`（str）、`old`（str）、`new`（str）、`label`（str）。
# 输出：返回类型声明为 `str`。
# 副作用：函数体直接调用 `RuntimeError`、`source.replace`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def replace_once(source: str, old: str, new: str, label: str) -> str:
    if new in source:
        return source
    if old not in source:
        raise RuntimeError(f"未找到需要修正的上游代码：{label}")
    return source.replace(old, new, 1)


path = Path("/usr/local/lib/python3.11/site-packages/lore/cli/commands/migrate.py")
text = path.read_text(encoding="utf-8")

text = replace_once(
    text,
    'rows = await conn.fetch("SELECT version FROM schema_migrations")\n'
    '    return {r["version"] for r in rows}',
    'rows = await conn.fetch("SELECT filename AS version FROM schema_migrations")\n'
    '    return {str(r["version"]).split("_", 1)[0] for r in rows}',
    "PostgreSQL schema_migrations 列名",
)

text = replace_once(
    text,
    '''    if col == "tier_filters" and table == "retrieval_profiles":
        # SQLite stores JSON; PG expects TEXT[].
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                return None
        return value
    return value''',
    '''    if col == "tier_filters" and table == "retrieval_profiles":
        # SQLite stores JSON; PG expects TEXT[].
        if isinstance(value, str):
            try:
                return json.loads(value)
            except json.JSONDecodeError:
                return None
        return value
    if isinstance(value, str) and (
        col.endswith("_at") or col in {"created_at", "updated_at"}
    ):
        from datetime import datetime
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
    return value''',
    "SQLite 时间字符串转 PostgreSQL timestamptz",
)

path.write_text(text, encoding="utf-8")
