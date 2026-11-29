"""降噪闭环演示：证明门控/去重/分层/衰减/融合在无 Key 下真实工作。"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：降噪闭环演示：证明门控/去重/分层/衰减/融合在无 Key 下真实工作。
# 主要实现逻辑：先加载依赖与符号，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
import os
import sys

# 用隔离的演示目录，避免污染真实记忆库
DEMO_HOME = os.path.join(os.path.dirname(__file__), ".demo_home")
os.environ["NEURO_DB_PATH"] = os.path.join(DEMO_HOME, "memory.db")
os.environ["NEURO_VAULT_PATH"] = os.path.join(DEMO_HOME, "vault")
os.makedirs(DEMO_HOME, exist_ok=True)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from orchestrator import NeuroBrain

# 清理历史演示库
dbp = os.environ["NEURO_DB_PATH"]
if os.path.exists(dbp):
    os.remove(dbp)

brain = NeuroBrain()

print("=" * 60)
print("① 写入门控：噪音内容应被拒绝")
print("=" * 60)
for noise in ["好的", "https://example.com", "###"]:
    r = brain.remember(noise)
    print(f"  [{r.status}] {noise!r:25} -> {r.reason}")

print("\n" + "=" * 60)
print("② 语义去重：近似重复只保留一条")
print("=" * 60)
items = [
    "用户偏好使用函数式编程风格编写代码",
    "用户偏好使用函数式编程的风格来写代码",   # 近似重复
    "用户决定采用 Redis 作为会话存储",
    "API 限流策略是每个 key 每分钟 100 次请求",
]
for it in items:
    r = brain.remember(it)
    print(f"  [{r.status:9}] id={r.mem_id} type={r.mem_type:10} layers={r.layers} :: {it[:24]}")

print("\n" + "=" * 60)
print("③ 冲突消解：新事实 supersede 旧事实")
print("=" * 60)
r = brain.correct(3, "用户决定改用 Memcached 作为会话存储（替代 Redis）", "性能基准更新")
print(f"  {r.__dict__}")
print("  -> 旧记忆 id=3 状态:", brain.status()["by_status"])

print("\n" + "=" * 60)
print("④ 分层路由：不同记忆类型投向不同层（不广播）")
print("=" * 60)
for it in ["学会了一个 docker 排障的方法：先看 logs 再 exec",
           "上周完成了黄山徒步",
           "别再在提交前跳过测试"]:
    r = brain.remember(it)
    print(f"  type={r.mem_type:10} layers={r.layers} :: {it[:22]}")

print("\n" + "=" * 60)
print("⑤ 多源检索融合 + 时间衰减")
print("=" * 60)
res = brain.recall("用户用什么做会话存储", top_k=6)
for x in res:
    print(f"  score={x['score']:.3f} [{x['type']}] {x['content'][:40]}")

print("\n" + "=" * 60)
print("⑥ Obsidian 单向投影 + 系统状态")
print("=" * 60)
n = brain.snapshot_to_vault()
print("  投影到 vault 的记忆条数:", n)
import json
print(json.dumps(brain.status(), ensure_ascii=False, indent=2))
print("\n✅ 降噪闭环演示完成（全程无 LLM Key）")
