"""【从0全局完整回归】批量执行全部验证脚本，只读汇总，不修改任何被测文件。

用法： python <NEURO_SERVICE_ROOT>/run_all_verify.py
输出：每个脚本 [OK/FAIL] + 关键行 + 总计；退出码 0=全绿。

设计对齐（「从0」语义，全部复用系统既有能力，零被测源码改动）：
  解释器  ：统一用项目 .venv/Scripts/python.exe（各脚本头部注释即指定 .venv/bin/python，
            且 mcp/yaml/anyio 只装在该 venv；用宿主 3.13 会 ModuleNotFoundError: mcp）。
  预置    ：runner 开头跑一次 verify_landing.py --rollback，精确清掉上一轮 LANDING_PROBE
            探针（含老化 pending outbox）。否则 guardian 采样会把残留 pending 判为
            outbox 积压而开 incident，导致 verify_landing 的 open=0 断言跨脚本假失败。
  主脚本组：不注入 NEURO_DB_PATH / NEURO_LIBRARY_ROOT，各自按设计连生产库。
  demo 组 ：每个脚本分配独立临时目录，NEURO_DB_PATH / NEURO_LIBRARY_ROOT 都指向该目录
            —— 有些脚本读 setdefault 后 os.remove() 重建，若指向生产库会直接删掉主库。
  三段守卫：开头 / 主脚本组后 / demo 组后各查一次生产主库结构指纹，任一异常即判 FAIL。
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

from paths import MAIN_DB, PROJECT_ROOT as ROOT, PYTHON_EXE as PY, SERVICE_ROOT as SERVICE

DEMO = ROOT / "demo"

MAIN = [
    ("verify_poweron.py", SERVICE / "verify_poweron.py", None),
    ("bootstrap_poweron --only verify", SERVICE / "bootstrap_poweron.py", ["--only", "verify"]),
    ("verify.py", SERVICE / "verify.py", None),
    ("verify_landing.py", SERVICE / "verify_landing.py", None),
]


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
        c.close()
    except Exception as e:                     # noqa: BLE001
        return False, f"读取失败 {e}"
    has_prov = "ingest_provenance" in tabs
    ok = (len(tabs) == 25 and integ == "ok" and has_prov and biz == 182)
    return ok, (f"tables={len(tabs)} integrity={integ} "
                f"biz_mem={biz} prov={'yes' if has_prov else 'NO'}")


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
    return e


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
    return e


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


def preflight() -> dict:
    """从0：用系统既有 --rollback 精确清掉上一轮 LANDING_PROBE 探针（含老化 pending）。"""
    cp = subprocess.run([str(PY), str(SERVICE / "verify_landing.py"), "--rollback"],
                        env=_base_env(), capture_output=True, text=True,
                        encoding="utf-8", errors="replace", timeout=120,
                        cwd=str(ROOT))
    out = ((cp.stdout or "") + (cp.stderr or "")).strip()
    ok = cp.returncode == 0 and "ROLLBACK OK" in out
    return {"ok": ok, "line": out.splitlines()[-1] if out else f"rc={cp.returncode}"}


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


def main() -> int:
    results = []
    guards = []
    print("=" * 78, flush=True)
    print("从0全局完整回归：预置 + 4 主脚本 + 26 demo + 三段主库守卫", flush=True)
    print(f"解释器：{PY}", flush=True)
    print("=" * 78, flush=True)

    pf = preflight()
    print(f"\n[预置 --rollback] {'OK' if pf['ok'] else 'FAIL'}  {pf['line']}", flush=True)
    if not pf["ok"]:
        print("RESULT FAIL（预置失败，终止以保护生产库）", flush=True)
        return 1

    g0 = db_guard()
    guards.append(("BASE", g0))
    print(f"[守卫 BASE] {'OK' if g0[0] else 'FAIL'}  {g0[1]}", flush=True)

    print("\n--- 主脚本（4，按设计连生产库）---", flush=True)
    for label, path, args in MAIN:
        r = run(label, path, args)
        results.append(r)
        print(f"  [{'OK  ' if r['ok'] else 'FAIL'}] {label:<40} {r['why'][:50]}", flush=True)

    g1 = db_guard()
    guards.append(("AFTER_MAIN", g1))
    print(f"\n[守卫 AFTER_MAIN] {'OK' if g1[0] else 'FAIL'}  {g1[1]}", flush=True)

    shim_dir, pypath = windows_shims()
    print("\n--- demo 验证套件（26，独立临时库 + Windows 环境补齐）---", flush=True)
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
