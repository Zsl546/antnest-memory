"""【从0全局完整回归】批量执行全部验证脚本，只读汇总，不修改任何被测文件。

用法： python C:/neuro-brain-service/run_all_verify.py
输出：每个脚本 [OK/FAIL] + 关键行 + 总计；退出码 0=全绿。

设计对齐（「从0」语义，全部复用系统既有能力，零被测源码改动）：
  解释器  ：统一用项目 .venv/Scripts/python.exe（各脚本头部注释即指定 .venv/bin/python，
            且 mcp/yaml/anyio 只装在该 venv；用宿主 3.13 会 ModuleNotFoundError: mcp）。
  预置    ：runner 开头跑一次 verify_landing.py --rollback，精确清掉上一轮 LANDING_PROBE
            探针（含老化 pending outbox）。否则 guardian 采样会把残留 pending 判为
            outbox 积压而开 incident。
  末置    ：正常结束前再跑一次官方 --rollback，并注册 atexit 兜底；即使测试进程异常
            中断，也不允许把测试探针留在生产 outbox。
  主脚本组：不注入 NEURO_DB_PATH / NEURO_LIBRARY_ROOT，各自按设计连生产库；
            但 Obsidian 投影始终重定向到本次回归临时目录，避免测试覆盖用户 vault。
  demo 组 ：每个脚本分配独立临时目录，NEURO_DB_PATH / NEURO_LIBRARY_ROOT /
            NEURO_VAULT_PATH 都指向该目录
            —— 有些脚本读 setdefault 后 os.remove() 重建，若指向生产库会直接删掉主库。
  三段守卫：开头 / 主脚本组后 / demo 组后各查一次生产主库结构指纹，任一异常即判 FAIL。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：【从0全局完整回归】批量执行全部验证脚本，只读汇总，不修改任何被测文件。 用法： python C:/neuro-brain-service/run_all_verify.py 输出：每个脚本 [OK/FAIL] + 关键行 + 总计；退出码 0=全绿。 设计对齐（「从0」语义，全部复用系统既有能力，零被测源码改动）： 解释器 ：统一用项目 .venv/Scripts/python.exe（各脚本头部注释即指定 .venv/bin/python， 且 mcp/yaml/any
# 主要实现逻辑：先加载依赖与符号，定义 7 个顶层函数，在脚本直接执行时进入主入口；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

SERVICE = Path(__file__).resolve().parent
sys.path.insert(0, str(SERVICE))
from session_supervisor import PROJECT_ROOT  # noqa: E402

ROOT = PROJECT_ROOT
DEMO = ROOT / "demo"
MAIN_DB = ROOT / "data" / "memory.db"
PY = ROOT / ".venv" / "Scripts" / "python.exe"      # 项目设计指定的解释器
VERIFY_DIR: str | None = None
BASE_MEM_SHA: str | None = None

MAIN = [
    ("verify_session_lifecycle.py", SERVICE / "verify_session_lifecycle.py", None),
    ("verify_poweron.py", SERVICE / "verify_poweron.py", None),
    ("bootstrap_poweron --only verify", SERVICE / "bootstrap_poweron.py", ["--only", "verify"]),
    ("verify.py", SERVICE / "verify.py", None),
    ("verify_landing.py", SERVICE / "verify_landing.py", None),
]


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `db_guard`。
# 目的：生产主库结构指纹：防 verify_full.py 之类的脚本误删/重建主库。
# 输入：无显式参数。
# 输出：返回类型声明为 `tuple[bool, str]`。
# 副作用：函数体直接调用 `MAIN_DB.exists`、`sqlite3.connect`、`str`、`c.execute`、`c.execute('PRAGMA integrity_check').fetchone`、`c.execute("SELECT COUNT(*) FROM memories WHERE content NOT LIKE '[LANDING_PROBE:%'").fetchone`、`c.execute('SELECT * FROM memories ORDER BY id').fetchall`、`hashlib.sha256` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后异常处理或降级，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def db_guard() -> tuple[bool, str]:
    """生产主库结构指纹：防 verify_full.py 之类的脚本误删/重建主库。"""
    if not MAIN_DB.exists():
        return False, "主库文件消失"
    try:
        c = sqlite3.connect(str(MAIN_DB))
        tabs = [r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")]
        integ = c.execute("PRAGMA integrity_check").fetchone()[0]
        biz = c.execute(
            "SELECT COUNT(*) FROM memories WHERE content NOT LIKE '[LANDING_PROBE:%'"
        ).fetchone()[0]
        rows = c.execute("SELECT * FROM memories ORDER BY id").fetchall()
        import hashlib
        import json
        h = hashlib.sha256()
        for row in rows:
            h.update(json.dumps(row, ensure_ascii=False, default=str,
                                separators=(",", ":")).encode())
        mem_sha = h.hexdigest()
        c.close()
    except Exception as e:                     # noqa: BLE001
        return False, f"读取失败 {e}"
    # 以“关键表不能消失”替代写死总表数。FTS5 会生成若干内部影子表，
    # 合法增量迁移（如 type_reclass_log）也不应让回归误报；缺失任一关键表
    # 或完整性失败仍然阻断。
    required_tables = {
        "memories", "access_log", "supersede_log", "outbox", "op_state",
        "memories_fts", "memories_fts_trigram", "ingest_provenance",
        "kb_provenance", "kb_staging", "cortex_event_log", "judge_audit_log",
        "mem_feedback", "review_queue_archive", "provenance_gc_log",
        "stale_candidate", "lifecycle_review", "tombstone", "type_reclass_log",
        "guard_call_log", "guard_incident", "guard_action_log",
    }
    missing = sorted(required_tables.difference(tabs))
    has_prov = "ingest_provenance" in tabs
    sha_ok = BASE_MEM_SHA is None or mem_sha == BASE_MEM_SHA
    ok = (not missing and integ == "ok" and has_prov and biz >= 182 and sha_ok)
    return ok, (f"tables={len(tabs)} missing={','.join(missing) or '-'} integrity={integ} "
                f"biz_mem={biz} mem_sha_same={sha_ok} "
                f"prov={'yes' if has_prov else 'NO'}")


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_base_env`。
# 目的：封装内部步骤 `_base_env`，限制实现细节的可见范围
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `dict`、`e.update`、`str`、`e.pop`、`os.path.join`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _base_env() -> dict:
    e = dict(os.environ)
    e.update({
        "PYTHONPATH": str(ROOT),
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "NO_PROXY": "*",
    })
    # 主脚本组绝不能被外部残留的注入挟持到别处
    e.pop("NEURO_DB_PATH", None)
    e.pop("NEURO_LIBRARY_ROOT", None)
    e.pop("NEURO_VAULT_PATH", None)
    if VERIFY_DIR is not None:
        e["NEURO_DB_PATH"] = os.path.join(VERIFY_DIR, "memory.db")
        e["NEURO_LIBRARY_ROOT"] = os.path.join(VERIFY_DIR, "library_root")
        e["NEURO_VAULT_PATH"] = os.path.join(VERIFY_DIR, "obsidian-vault")
    return e


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_env`。
# 目的：封装内部步骤 `_env`，限制实现细节的可见范围
# 输入：`isolated_dir`（str | None）、`extra_pypath`（str | None），默认 `None`、`extra_path`（str | None），默认 `None`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `_base_env`、`e.get`、`os.path.join`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后返回结果；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _env(isolated_dir: str | None, extra_pypath: str | None = None,
         extra_path: str | None = None) -> dict:
    e = _base_env()
    if extra_pypath:
        e["PYTHONPATH"] = extra_pypath + os.pathsep + e["PYTHONPATH"]
    if extra_path:
        e["PATH"] = extra_path + os.pathsep + e.get("PATH", "")
    if isolated_dir is not None:
        e["NEURO_DB_PATH"] = os.path.join(isolated_dir, "memory.db")
        e["NEURO_LIBRARY_ROOT"] = os.path.join(isolated_dir, "library_root")
        e["NEURO_VAULT_PATH"] = os.path.join(isolated_dir, "obsidian-vault")
    return e


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `run`。
# 目的：执行一段可复用的主流程并返回处理结果
# 输入：`label`（str）、`path`（Path）、`extra_args`（list[str] | None），默认 `None`、`isolated_dir`（str | None），默认 `None`、`extra_pypath`（str | None），默认 `None`、`extra_path`（str | None），默认 `None`、`timeout`（int），默认 `600`、`keep_library_root`（bool），默认 `False`。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `_env`、`env.pop`、`str`、`subprocess.run`、`out.splitlines`、`l.strip`、`any`、`' | '.join`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后条件分支，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def run(label: str, path: Path, extra_args: list[str] | None = None,
        isolated_dir: str | None = None, extra_pypath: str | None = None,
        extra_path: str | None = None, timeout: int = 600,
        keep_library_root: bool = False) -> dict:
    # keep_library_root=True：不注入 NEURO_LIBRARY_ROOT，用设计默认的「项目内常驻容器」。
    # verify_kb_container.py 的判据①要求根目录在项目内，注入临时目录会假失败。
    env = _env(isolated_dir, extra_pypath, extra_path)
    if keep_library_root:
        env.pop("NEURO_LIBRARY_ROOT", None)
    args = [str(PY), str(path)] + (extra_args or [])
    try:
        cp = subprocess.run(args, capture_output=True, text=True,
                            env=env, encoding="utf-8", errors="replace",
                            timeout=timeout, cwd=str(ROOT))
    except subprocess.TimeoutExpired:
        return {"label": label, "ok": False, "why": f"TIMEOUT>{timeout}s", "tail": ""}
    out = (cp.stdout or "") + ("\n" + cp.stderr if cp.stderr else "")
    lines = [l for l in out.splitlines() if l.strip()]
    key = [l for l in lines if any(k in l for k in
           ("RESULT", "PASS", "FAIL", "failed", "汇总", "总计", "FATAL",
            "Error", "Traceback", "ModuleNotFoundError", "ImportError"))]
    explicit_fail = ("RESULT FAIL" in out or "[FAIL] FATAL" in out
                     or "| FAIL |" in out)
    ok = (cp.returncode == 0) and not explicit_fail
    summary = [l for l in lines if "RESULT" in l or "汇总" in l or "总计" in l]
    return {"label": label, "ok": ok, "rc": cp.returncode,
            "why": "" if ok else (summary[-1] if summary else f"rc={cp.returncode}"),
            "tail": " | ".join(key[-5:])[:340]}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `preflight`。
# 目的：从0：用系统既有 --rollback 精确清掉上一轮 LANDING_PROBE 探针（含老化 pending）。
# 输入：无显式参数。
# 输出：返回类型声明为 `dict`。
# 副作用：函数体直接调用 `subprocess.run`、`str`、`_base_env`、`((cp.stdout or '') + (cp.stderr or '')).strip`、`out.splitlines`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def preflight() -> dict:
    """调用官方 --rollback 精确清理 LANDING_PROBE 探针。

    输入：无；固定使用项目虚拟环境与生产主库。
    输出：``{"ok": bool, "line": str}``，供预置和末置阶段统一判定。
    副作用：仅通过 verify_landing.py 的官方清理路径删除可识别探针及其上传产物。
    关键实现：预置、末置和 atexit 兜底复用同一函数，避免维护两套清理逻辑。
    """
    cp = subprocess.run([str(PY), str(SERVICE / "verify_landing.py"), "--rollback"],
                        env=_base_env(), capture_output=True, text=True,
                        encoding="utf-8", errors="replace", timeout=120,
                        cwd=str(ROOT))
    out = ((cp.stdout or "") + (cp.stderr or "")).strip()
    ok = cp.returncode == 0 and "ROLLBACK OK" in out
    return {"ok": ok, "line": out.splitlines()[-1] if out else f"rc={cp.returncode}"}


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `windows_shims`。
# 目的：补齐 Windows 运行环境（不改任何被测脚本源码）： 1) resource.py shim：Unix 专属模块，verify_fullblood_stability.py 顶层 import； 2) sitecustomize.py：把裸 "bash" 解析到真 POSIX bash 绝对路径。Windows 的 CreateProcess 搜索顺序中
# 输入：无显式参数。
# 输出：返回类型声明为 `tuple[str, str]`。
# 副作用：函数体直接调用 `tempfile.mkdtemp`、`str`、`(Path(d) / 'resource.py').write_text`、`Path`、`(Path(d) / 'sitecustomize.py').write_text`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def windows_shims() -> tuple[str, str]:
    """补齐 Windows 运行环境（不改任何被测脚本源码）：
      1) resource.py shim：Unix 专属模块，verify_fullblood_stability.py 顶层 import；
      2) sitecustomize.py：把裸 "bash" 解析到真 POSIX bash 绝对路径。Windows 的
         CreateProcess 搜索顺序中 System32 优先于 PATH，裸 bash 会命中 WSL 启动器
         并输出 UTF-16LE，导致 text=True 解码崩溃。等价于 verify_hardening.py 当初
         改源码用的 shutil.which("bash")，但这里放在环境层，零源码改动。
    返回 (临时目录, pypath)，由调用方在结束后清理。
    """
    d = tempfile.mkdtemp(prefix="vfy-shim-", dir=str(SERVICE))
    (Path(d) / "resource.py").write_text(
        "RUSAGE_SELF = 0\n"
        "RUSAGE_CHILDREN = -1\n"
        "class _R:\n"
        "    ru_maxrss = 0\n"
        "    ru_utime = 0.0\n"
        "    ru_stime = 0.0\n"
        "def getrusage(who=0):\n"
        "    r = _R()\n"
        "    try:\n"
        "        import ctypes\n"
        "        from ctypes import wintypes\n"
        "        class PMC(ctypes.Structure):\n"
        "            _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD),\n"
        "                        ('PeakWorkingSetSize', ctypes.c_size_t),\n"
        "                        ('WorkingSetSize', ctypes.c_size_t),\n"
        "                        ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),\n"
        "                        ('QuotaPagedPoolUsage', ctypes.c_size_t),\n"
        "                        ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),\n"
        "                        ('QuotaNonPagedPoolUsage', ctypes.c_size_t),\n"
        "                        ('PagefileUsage', ctypes.c_size_t),\n"
        "                        ('PeakPagefileUsage', ctypes.c_size_t)]\n"
        "        p = PMC(); p.cb = ctypes.sizeof(PMC)\n"
        "        ctypes.windll.psapi.GetProcessMemoryInfo(\n"
        "            ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(p), p.cb)\n"
        "        r.ru_maxrss = int(p.PeakWorkingSetSize / 1024)\n"
        "    except Exception:\n"
        "        pass\n"
        "    return r\n",
        encoding="utf-8")
    (Path(d) / "sitecustomize.py").write_text(
        "import os, subprocess\n"
        "_POSIX_BASH = r'C:\\Program Files\\Git\\bin\\bash.exe'\n"
        "if not os.path.isfile(_POSIX_BASH):\n"
        "    import shutil\n"
        "    _POSIX_BASH = shutil.which('bash') or 'bash'\n"
        "_orig_init = subprocess.Popen.__init__\n"
        "def _patched_init(self, args, *a, **kw):\n"
        "    if isinstance(args, (list, tuple)) and args and \\\n"
        "            str(args[0]).lower() in ('bash', 'bash.exe'):\n"
        "        args = [_POSIX_BASH] + list(args[1:])\n"
        "    return _orig_init(self, args, *a, **kw)\n"
        "subprocess.Popen.__init__ = _patched_init\n",
        encoding="utf-8")
    return d, d


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `main`。
# 目的：作为可执行入口，组织参数、主流程、退出状态和错误边界
# 输入：无显式参数。
# 输出：返回类型声明为 `int`。
# 副作用：函数体直接调用 `print`、`sqlite3.connect`、`str`、`src.execute('SELECT * FROM memories ORDER BY id').fetchall`、`src.execute`、`hashlib.sha256`、`h.update`、`json.dumps(row, ensure_ascii=False, default=str, separators=(',', ':')).encode` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：状态准备，然后调用或断言，然后循环处理，然后条件分支，然后异常处理或降级，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def main() -> int:
    global VERIFY_DIR, BASE_MEM_SHA
    results = []
    guards = []
    print("=" * 78, flush=True)
    print("从0全局完整回归：预置 + 5 主脚本 + 27 demo + 主库守卫", flush=True)
    print(f"解释器：{PY}", flush=True)
    print("=" * 78, flush=True)

    # 生产主库只作为复制源与哈希守卫；所有写入型回归都在临时副本执行。
    src = sqlite3.connect(str(MAIN_DB))
    rows = src.execute("SELECT * FROM memories ORDER BY id").fetchall()
    import hashlib
    import json
    h = hashlib.sha256()
    for row in rows:
        h.update(json.dumps(row, ensure_ascii=False, default=str,
                            separators=(",", ":")).encode())
    BASE_MEM_SHA = h.hexdigest()
    VERIFY_DIR = tempfile.mkdtemp(prefix="vfy-main-")
    verify_db = os.path.join(VERIFY_DIR, "memory.db")
    dst = sqlite3.connect(verify_db)
    src.backup(dst)
    dst.close()
    src.close()
    os.makedirs(os.path.join(VERIFY_DIR, "library_root"), exist_ok=True)
    import atexit
    atexit.register(shutil.rmtree, VERIFY_DIR, ignore_errors=True)
    print(f"回归副本：{verify_db}", flush=True)

    pf = preflight()
    print(f"\n[预置 --rollback] {'OK' if pf['ok'] else 'FAIL'}  {pf['line']}", flush=True)
    if not pf["ok"]:
        print("RESULT FAIL（预置失败，终止以保护生产库）", flush=True)
        return 1
    # 正常路径下面会显式执行末置回滚；此处的 atexit 仅覆盖未捕获异常或提前退出。
    # 不在回调中打印或再抛异常，避免清理动作干扰原始 traceback。
    import atexit
    atexit.register(preflight)

    g0 = db_guard()
    guards.append(("BASE", g0))
    print(f"[守卫 BASE] {'OK' if g0[0] else 'FAIL'}  {g0[1]}", flush=True)

    print("\n--- 主脚本（5，含会话生命周期；其余按设计连生产库）---", flush=True)
    for label, path, args in MAIN:
        r = run(label, path, args)
        results.append(r)
        print(f"  [{'OK  ' if r['ok'] else 'FAIL'}] {label:<40} {r['why'][:50]}", flush=True)

    g1 = db_guard()
    guards.append(("AFTER_MAIN", g1))
    print(f"\n[守卫 AFTER_MAIN] {'OK' if g1[0] else 'FAIL'}  {g1[1]}", flush=True)

    shim_dir, pypath = windows_shims()
    print("\n--- demo 验证套件（27，独立临时库 + Windows 环境补齐）---", flush=True)
    scripts = sorted(DEMO.glob("verify_*.py"))
    try:
        for p in scripts:
            tmp = tempfile.mkdtemp(prefix="vfy-")
            os.makedirs(os.path.join(tmp, "library_root"), exist_ok=True)
            # kb_container 验证「常驻容器」，须用项目内默认根，不能注入临时 LIBRARY_ROOT
            keep = (p.name == "verify_kb_container.py")
            try:
                r = run(p.name, p, isolated_dir=tmp,
                        extra_pypath=pypath, keep_library_root=keep)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            results.append(r)
            print(f"  [{'OK  ' if r['ok'] else 'FAIL'}] {p.name:<46} {r['why'][:44]}", flush=True)
    finally:
        shutil.rmtree(shim_dir, ignore_errors=True)

    g2 = db_guard()
    guards.append(("AFTER_DEMO", g2))
    print(f"\n[守卫 AFTER_DEMO] {'OK' if g2[0] else 'FAIL'}  {g2[1]}", flush=True)

    # 末置回滚必须在最终判定前完成：测试退出码为 0 不能证明生产队列已经干净，
    # 只有官方清理动作成功且主库守卫仍通过，整批回归才允许打印 PASS。
    post = preflight()
    guards.append(("POSTFLIGHT", (post["ok"], post["line"])))
    print(f"\n[末置 --rollback] {'OK' if post['ok'] else 'FAIL'}  {post['line']}", flush=True)

    print("\n" + "=" * 78, flush=True)
    for r in results:
        flag = "OK  " if r["ok"] else "FAIL"
        print(f"[{flag}] {r['label']:<46} {r['why'][:60]}", flush=True)
        if not r["ok"] and r["tail"]:
            print(f"        {r['tail'][:300]}", flush=True)
    ok_n = sum(1 for r in results if r["ok"])
    guard_ok = all(g[0] for _, g in guards)
    print("=" * 78, flush=True)
    print(f"TOTAL {ok_n}/{len(results)} GREEN | 主库守卫 "
          f"{'PASS' if guard_ok else 'FAIL（主库被污染，立即回滚）'}", flush=True)
    all_ok = (ok_n == len(results)) and guard_ok
    print("RESULT", "PASS" if all_ok else "FAIL", flush=True)
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
