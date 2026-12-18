"""蚁巢实时可视化监视器的独立窗口启动器。

# 语言与运行环境：Python 3.10+；Windows 优先使用本机 Edge 的 ``--app`` 模式，其他环境回退默认浏览器。
# 命名格式：函数使用 snake_case，常量使用 UPPER_SNAKE_CASE。
# 文件目的：用一条命令启动临时回环服务并打开无地址栏的图形窗口。
# 主要实现逻辑：先绑定随机空闲端口，再寻找 Chromium 内核浏览器，使用隔离临时用户目录以应用模式打开 URL。
# 方案优势：不安装 Electron/Tauri、不写注册表，也不复用用户日常浏览器资料；窗口关闭后服务自动收尾。
"""

# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.10+ 标准库；Windows 10/11 优先调用本机 Edge 的独立应用模式。
# 命名格式：函数使用 snake_case，常量使用 UPPER_SNAKE_CASE，命令行选项使用 lower-kebab-case。
# 文件目的：启动仅绑定回环地址的监视服务，并用隔离浏览器资料目录打开无地址栏监控窗口。
# 主要实现逻辑：解析选项、发现配置、创建 HTTP 服务与回收线程，再寻找 Edge/Chrome 并按窗口生命周期收尾。
# 方案优势：无需 Electron 或额外包管理器，关闭窗口后自动回收后台进程；相比常驻服务，更符合当前按需启停纪律。
# 输入与输出：输入为命令行参数与当前环境；输出为退出码；副作用仅限临时端口、临时浏览器目录和子进程。
# --------------------

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path
from typing import Sequence

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from antnest_live.config import discover_config
from antnest_live.server import MonitorHTTPServer, create_server, start_idle_reaper


def find_app_browser() -> Path | None:
    """寻找可用的 Edge 或 Chromium 浏览器可执行文件。

    输入：无，读取常见安装位置与 PATH。
    输出：首个存在的可执行文件路径；找不到时返回 ``None``。
    副作用：只检查文件是否存在，不启动进程。
    关键实现：优先 Edge，因为 Windows 10/11 默认可用且 ``--app`` 能提供独立窗口；Chrome 作为兼容回退。
    """

    env = os.environ
    candidates = [
        Path(env.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(env.get("ProgramFiles", r"C:\Program Files")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(env.get("LOCALAPPDATA", "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe" if env.get("LOCALAPPDATA") else None,
        Path(env.get("ProgramFiles", r"C:\Program Files")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(env.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        shutil.which("msedge"),
        shutil.which("chrome"),
        shutil.which("chromium"),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    return None


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """解析启动器命令行参数。

    输入：可选参数序列，供测试注入；默认读取 ``sys.argv``。
    输出：包含 ``port``、``refresh``、``no_window``、``keep_alive`` 的命名空间。
    副作用：无。
    关键实现：默认端口 0 交由系统选空闲端口，避免与蚁巢自己的 8765 等端口冲突。
    """

    parser = argparse.ArgumentParser(description="启动蚁巢实时可视化监视器")
    parser.add_argument("--port", type=int, default=0, help="本地回环端口；0 表示自动选择空闲端口")
    parser.add_argument("--refresh", type=float, default=1.5, help="遥测刷新间隔秒数（0.5 到 10）")
    parser.add_argument("--no-window", action="store_true", help="只启动本地服务并打印 URL，不打开窗口")
    parser.add_argument("--keep-alive", action="store_true", help="窗口断开后仍保留后台服务，直到 Ctrl+C")
    return parser.parse_args(argv)


def run(args: argparse.Namespace) -> int:
    """执行服务启动、窗口打开与退出清理。

    输入：:func:`parse_args` 返回的命名空间。
    输出：POSIX/Windows 进程退出码。
    副作用：绑定回环端口、启动浏览器子进程并在退出时清理临时用户目录。
    关键实现：有窗口时启用最后一个 SSE 客户端断开的空闲回收，避免用户关闭窗口后残留 Python；
    ``--no-window`` 或找不到图形浏览器时进入普通前台服务模式。
    """

    config = discover_config(refresh_seconds=args.refresh)
    exit_with_client = not args.no_window and not args.keep_alive
    server: MonitorHTTPServer = create_server(
        config,
        port=args.port,
        exit_with_client=exit_with_client,
        idle_grace_seconds=12.0,
    )
    port = int(server.server_address[1])
    url = f"http://127.0.0.1:{port}/"
    thread = threading.Thread(target=server.serve_forever, name="antnest-live-http", daemon=True)
    thread.start()
    start_idle_reaper(server)
    print(f"蚁巢实时可视化已启动：{url}")
    print(f"源码：{config.repo_root}")
    print(f"运行时：{config.runtime_root}")

    browser = None if args.no_window else find_app_browser()
    profile_dir: Path | None = None
    browser_process = None
    try:
        if browser is not None:
            profile_dir = Path(tempfile.mkdtemp(prefix="antnest-live-browser-"))
            command = [
                str(browser),
                f"--app={url}",
                f"--user-data-dir={profile_dir}",
                "--window-size=1640,1040",
                "--no-first-run",
                "--disable-background-mode",
                "--disable-features=Translate,msEdgeIdentity",
                "--disable-sync",
            ]
            browser_process = subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            print("已打开独立应用窗口；关闭窗口后后台服务会自动退出。")
        elif not args.no_window:
            webbrowser.open(url, new=1)
            print("未找到 Chromium 内核浏览器，已改用系统默认浏览器。")

        while thread.is_alive():
            if browser_process is not None and browser_process.poll() is not None:
                # Edge 主进程可能把窗口交给同 profile 子进程后自身退出；最终由 SSE 空闲回收决定。
                browser_process = None
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\\n正在停止蚁巢实时可视化…")
    finally:
        server.stop_event.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=3.0)
        if profile_dir is not None:
            shutil.rmtree(profile_dir, ignore_errors=True)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """作为控制台脚本入口调用 :func:`run`。

    输入：可选参数序列。
    输出：整数退出码。
    副作用：与 :func:`run` 相同。
    """

    return run(parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
