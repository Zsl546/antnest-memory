"""进程内单实例本地维护线程。

每个 MCP 进程都可尝试启动；Windows 文件锁保证任一时刻只有一个实际 ticker。
线程随 MCP 进程退出，不创建独立常驻服务，也不改计划任务。
"""
# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.11，使用标准库与项目锁定依赖。
# 命名格式：模块、函数和变量使用 snake_case；类使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：进程内单实例本地维护线程。 每个 MCP 进程都可尝试启动；Windows 文件锁保证任一时刻只有一个实际 ticker。 线程随 MCP 进程退出，不创建独立常驻服务，也不改计划任务。
# 主要实现逻辑：先加载依赖与符号，定义 2 个顶层函数，由其他模块导入后调用；每个定义前的注释说明局部职责与副作用。
# 方案优势：使用明确的函数/类边界和小型数据结构组织流程，便于验证、替换和定位失败；
# 相比把所有逻辑写成单个脚本，模块化写法减少隐式共享状态和重复代码。
# 输入与输出：由公开函数参数、返回值和模块入口共同定义；文件级副作用不额外隐藏。
# --------------------
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

_LOCKED = False


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `_try_lock`。
# 目的：封装内部步骤 `_try_lock`，限制实现细节的可见范围
# 输入：`path`（Path）。
# 输出：无显式返回注解；具体结果由 `return` 语句决定。
# 副作用：函数体直接调用 `path.parent.mkdir`、`path.open`、`fh.seek`、`msvcrt.locking`、`fh.fileno`、`fh.close`；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：条件分支，然后调用或断言，然后状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
# 优势：把细节封装为私有步骤，缩小公开接口和可变状态范围；相比把逻辑内联到主流程，更便于复用、替换和针对性测试。
def _try_lock(path: Path):
    global _LOCKED
    if _LOCKED:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = path.open("a+b")
    try:
        import msvcrt
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        _LOCKED = True
        return fh
    except OSError:
        fh.close()
        return None


# 定义说明：
# 注释版本：2026-11-29-v2
# 类型：函数 `start_background`。
# 目的：启动本地 ticker；返回是否由当前进程取得单实例锁。
# 输入：`interval_seconds`（float），默认 `300.0`。
# 输出：返回类型声明为 `bool`。
# 副作用：函数体直接调用 `os.getenv`、`status`、`cfg.get`、`max`、`float`、`Path`、`os.path.expanduser`、`threading.Thread(target=loop, name='neuro-maintenance', daemon=True).start` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
# 实现：调用或断言，然后条件分支，然后状态准备，然后返回结果；关键分支和回退以函数体为准。
# 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
def start_background(interval_seconds: float = 300.0) -> bool:
    """启动本地 ticker；返回是否由当前进程取得单实例锁。"""
    if os.getenv("NEURO_DISABLE_INPROCESS_MAINTENANCE", "0") == "1":
        return False
    from .maintenance import status

    cfg = status()
    if not cfg.get("auto_schedule_enabled"):
        return False
    interval_seconds = max(
        float(interval_seconds),
        float(cfg.get("compress_interval_seconds") or 3600.0),
        float(cfg.get("extension_tick_seconds") or 3600.0),
    )
    lock_path = Path(os.getenv(
        "NEURO_MAINTENANCE_LOCK",
        os.path.expanduser("~/.neuro-brain/maintenance.lock"),
    ))

    # 定义说明：
    # 注释版本：2026-11-29-v2
    # 类型：函数 `loop`。
    # 目的：实现 `loop` 对应的单一职责，供模块内或外部调用
    # 输入：无显式参数。
    # 输出：返回类型声明为 `None`。
    # 副作用：函数体直接调用 `_try_lock`、`time.sleep`、`tick`、`max`、`float`、`handle.seek`、`msvcrt.locking`、`handle.fileno` 等；数据库、文件、网络、进程或共享状态变化取决于这些被调函数，应按调用链核对。
    # 实现：状态准备，然后异常处理或降级；关键分支和回退以函数体为准。
    # 优势：把该步骤封装成具名函数，调用方可复用稳定接口；相比长内联代码，职责更清楚，失败定位和单元测试成本更低。
    def loop() -> None:
        handle = None
        try:
            while handle is None:
                handle = _try_lock(lock_path)
                if handle is None:
                    time.sleep(15.0)
            from .maintenance import tick
            while True:
                try:
                    tick()
                except Exception:
                    pass
                time.sleep(max(30.0, float(interval_seconds)))
        finally:
            if handle is not None:
                try:
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
                handle.close()

    threading.Thread(
        target=loop, name="neuro-maintenance", daemon=True,
    ).start()
    return True
