"""蚁巢实时监视器的本地 HTTP 与 Server-Sent Events 服务。

# 语言与运行环境：Python 3.10+ 标准库 ``http.server``，只绑定 IPv4 回环地址。
# 命名格式：HTTP 内容使用小写 kebab-case；Python 标识符沿用 snake_case。
# 文件目的：提供只读 JSON/SSE API，并安全托管零依赖前端静态文件。
# 主要实现逻辑：快照服务做短时缓存；SSE 每帧推送完整快照；静态路由阻止目录穿越并设置严格 CSP。
# 方案优势：不需要 Node、数据库或公网依赖，浏览器与后端同源通信，隐私数据不会离开本机。
"""

# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.10+ 标准库 ``http.server``，强制绑定 IPv4 回环地址。
# 命名格式：类使用 PascalCase，函数与方法使用 snake_case，静态资源路由使用 lower-kebab-case。
# 文件目的：向本地监控页面提供只读快照、SSE 实时流与零外部依赖的静态资源托管。
# 主要实现逻辑：短时缓存采样、校验 Host 与路径、设置严格 CSP，并用 SSE 客户端计数实现窗口关闭自动回收。
# 方案优势：不依赖 Node 或公网 CDN，所有请求同源；相比通用静态服务器，默认拒绝写入和目录穿越并同时保护隐私与端口边界。
# 输入与输出：输入为回环 HTTP 请求和 MonitorConfig；输出为 JSON、SSE 或静态文件响应；无业务写副作用。
# --------------------

from __future__ import annotations

import json
import mimetypes
import threading
import time
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .collector import TelemetryCollector
from .config import MonitorConfig


STATIC_ROOT = Path(__file__).resolve().parents[1] / "web"
ALLOWED_HOSTS = {"127.0.0.1", "localhost"}
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'; "
        "base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
}


class SnapshotService:
    """为多个页面连接复用短时间内的同一份遥测快照。

    输入：``collector`` 与最小缓存秒数。
    输出：线程安全的 :meth:`get`。
    副作用：首次或缓存过期时调用采集器，可能更新其跨帧状态和事件缓冲。
    关键实现：页面首屏 JSON 请求与 SSE 首帧通常几乎同时发生，250 毫秒内的复用可避免双倍探测，
    同时保留一秒钟级的真实刷新频率。
    """

    def __init__(self, collector: TelemetryCollector, minimum_interval: float = 0.25) -> None:
        """创建快照缓存并设置最短采样间隔。

        输入：``collector`` 为只读采集器，``minimum_interval`` 为缓存复用秒数。
        输出：可线程安全提供快照的 SnapshotService 实例。
        副作用：仅分配锁和空缓存，不立即探测端口或读取文件。
        关键实现：把首屏 JSON 与 SSE 首帧的高频并发请求合并，减少重复系统调用。
        """

        self.collector = collector
        self.minimum_interval = minimum_interval
        self._lock = threading.Lock()
        self._last: dict[str, Any] | None = None
        self._last_monotonic = 0.0

    def get(self) -> dict[str, Any]:
        """返回最新快照或触发一次新采样。

        输入：无。
        输出：完整可序列化快照字典。
        副作用：可能执行一次只读采集。
        关键实现：双检锁确保并发连接只让一个线程采样，其他线程等待后复用结果。
        """

        with self._lock:
            now = time.monotonic()
            if self._last is None or now - self._last_monotonic >= self.minimum_interval:
                self._last = self.collector.collect()
                self._last_monotonic = time.monotonic()
            return self._last


class MonitorHTTPServer(ThreadingHTTPServer):
    """承载监视 API 的多线程回环服务器。

    输入：绑定地址、端口、快照服务、刷新秒数和自动退出参数。
    输出：可供 ``serve_forever`` 运行并带连接计数的服务器实例。
    副作用：占用一个 127.0.0.1 端口并创建按请求分离的守护线程。
    关键实现：``daemon_threads=True`` 防止 SSE 长连接阻塞退出；活跃客户端计数由处理器原子锁保护，
    独立 Edge 窗口关闭后可自动回收后台 Python 进程。
    """

    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        address: tuple[str, int],
        *,
        snapshot_service: SnapshotService,
        refresh_seconds: float,
        exit_with_client: bool,
        idle_grace_seconds: float,
    ) -> None:
        """初始化回环 HTTP 服务器与客户端生命周期状态。

        输入：绑定地址、快照服务、刷新秒数、自动退出开关和空闲宽限秒数。
        输出：尚未开始监听循环的服务器实例。
        副作用：``ThreadingHTTPServer`` 构造阶段会绑定套接字；不读取业务数据库。
        关键实现：用锁保护 SSE 客户端数量，并设置守护请求线程以便窗口断开后能迅速收尾。
        """

        super().__init__(address, MonitorRequestHandler)
        self.snapshot_service = snapshot_service
        self.refresh_seconds = max(0.4, float(refresh_seconds))
        self.exit_with_client = bool(exit_with_client)
        self.idle_grace_seconds = max(3.0, float(idle_grace_seconds))
        self.stop_event = threading.Event()
        self.client_seen = threading.Event()
        self.client_lock = threading.Lock()
        self.active_clients = 0

    def client_connected(self) -> None:
        """登记一个 SSE 订阅者并唤醒空闲回收线程。

        输入：无。
        输出：无。
        副作用：活跃计数加一并设置 ``client_seen``。
        """

        with self.client_lock:
            self.active_clients += 1
        self.client_seen.set()

    def client_disconnected(self) -> None:
        """登记一个 SSE 订阅者断开。

        输入：无。
        输出：无。
        副作用：活跃计数减一，绝不小于零。
        关键实现：在前端重连或连接异常中断时保持计数下界，避免空闲回收永久失效。
        """

        with self.client_lock:
            self.active_clients = max(0, self.active_clients - 1)

    def client_count(self) -> int:
        """读取当前 SSE 订阅者数量。

        输入：无。
        输出：非负整数。
        副作用：无。
        关键实现：在锁内读取计数，给空闲回收线程提供一致快照。
        """

        with self.client_lock:
            return self.active_clients


class MonitorRequestHandler(BaseHTTPRequestHandler):
    """处理只读 GET/HEAD 请求的 HTTP 处理器。

    输入：标准 ``BaseHTTPRequestHandler`` 请求流。
    输出：静态文件、JSON 快照、SSE 流或结构化错误。
    副作用：只写回当前连接；从不解析请求体，也没有任何写业务状态的 POST 路由。
    关键实现：只接受回环 Host，拒绝路径穿越；SSE 用持久响应推送完整快照，前端据事件 ID 去重。
    """

    server: MonitorHTTPServer
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        """抑制默认访问日志。

        输入：默认日志格式和参数。
        输出：无。
        副作用：不写控制台或文件。
        关键实现：前端关闭时会产生预期 BrokenPipe 和重连，逐请求日志只会制造噪声。
        """

        return

    def _host_allowed(self) -> bool:
        """检查 Host 是否为本机回环名称。

        输入：无，读取请求头。
        输出：允许返回 ``True``，否则返回 ``False``。
        副作用：无。
        关键实现：阻止 DNS rebinding 页面借助用户浏览器访问本机遥测端点。
        """

        host = str(self.headers.get("Host") or "").strip().lower()
        if not host:
            return False
        hostname = host.rsplit(":", 1)[0].strip("[]")
        return hostname in ALLOWED_HOSTS

    def _send_bytes(
        self,
        body: bytes,
        *,
        status: int = HTTPStatus.OK,
        content_type: str,
        cache_control: str = "no-store",
        head_only: bool = False,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        """发送带安全头的固定长度响应。

        输入：响应字节、状态、类型、缓存策略、是否只发 HEAD 以及额外头。
        输出：无。
        副作用：写网络套接字；会在客户端已断开时由调用方捕获异常。
        关键实现：统一写入 ``Content-Length``，保持 HTTP/1.1 长连接语义清晰。
        """

        self.send_response(int(status))
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control)
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def _send_json(
        self,
        value: object,
        *,
        status: int = HTTPStatus.OK,
        head_only: bool = False,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        """序列化并发送 JSON 响应。

        输入：任意 JSON 可序列化对象、状态码与 HEAD 标志。
        输出：无。
        副作用：写当前连接。
        关键实现：使用紧凑 UTF-8 JSON，避免中文转义造成体积膨胀，并明确禁止浏览器缓存。
        """

        body = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._send_bytes(
            body,
            status=status,
            content_type="application/json; charset=utf-8",
            cache_control="no-store",
            head_only=head_only,
            extra_headers=extra_headers,
        )

    def _serve_snapshot(self, *, head_only: bool) -> None:
        """构建并返回一次完整快照。

        输入：是否为 HEAD。
        输出：无。
        副作用：可能触发只读采集。
        关键实现：复用 SnapshotService 的短时缓存，并把 HEAD 与 GET 的正文差异交给发送层处理。
        """

        self._send_json(self.server.snapshot_service.get(), head_only=head_only)

    def _serve_sse(self) -> None:
        """持续推送遥测快照直到客户端断开或服务器停止。

        输入：无。
        输出：``text/event-stream`` 响应。
        副作用：占用一个请求线程并按刷新间隔进行只读采集。
        关键实现：每个事件同时携带 ``id`` 与 ``event: snapshot``；写入失败立即退出并减少客户端计数，
        ``X-Accel-Buffering: no`` 等头避免未来本机代理缓存长连接。
        """

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        for key, value in SECURITY_HEADERS.items():
            self.send_header(key, value)
        self.end_headers()
        self.close_connection = True
        self.server.client_connected()
        try:
            self.wfile.write(b"retry: 1500\n\n")
            self.wfile.flush()
            while not self.server.stop_event.is_set():
                snapshot = self.server.snapshot_service.get()
                payload = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
                frame = f"id: {snapshot.get('sample', 0)}\nevent: snapshot\ndata: {payload}\n\n".encode("utf-8")
                self.wfile.write(frame)
                self.wfile.flush()
                if self.server.stop_event.wait(self.server.refresh_seconds):
                    break
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError, OSError):
            pass
        finally:
            self.server.client_disconnected()

    def _serve_static(self, raw_path: str, *, head_only: bool) -> None:
        """安全解析并发送前端静态资源。

        输入：未解码 URL 路径与 HEAD 标志。
        输出：无。
        副作用：读取 ``visualizer/web`` 下的普通文件并写连接。
        关键实现：拒绝反斜线、NUL 与目录穿越，再验证最终 ``resolve`` 路径仍位于静态根内。
        """

        decoded = urllib.parse.unquote(raw_path)
        if "\x00" in decoded or "\\" in decoded or ".." in Path(decoded).parts:
            self._send_json({"error": "invalid_path"}, status=HTTPStatus.BAD_REQUEST)
            return
        relative = "index.html" if decoded in ("", "/") else decoded.lstrip("/")
        web_root = STATIC_ROOT.resolve()
        candidate = (web_root / relative).resolve()
        try:
            candidate.relative_to(web_root)
        except ValueError:
            self._send_json({"error": "invalid_path"}, status=HTTPStatus.BAD_REQUEST)
            return
        if not candidate.is_file():
            self._send_json({"error": "not_found"}, status=HTTPStatus.NOT_FOUND)
            return
        content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in {"application/javascript", "application/json", "image/svg+xml"}:
            content_type += "; charset=utf-8"
        try:
            body = candidate.read_bytes()
        except OSError:
            self._send_json({"error": "read_failed"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
            return
        cache_control = "no-cache" if candidate.suffix in {".html", ".css", ".js"} else "public, max-age=300"
        self._send_bytes(
            body,
            content_type=content_type,
            cache_control=cache_control,
            head_only=head_only,
        )

    def do_GET(self) -> None:
        """处理只读 GET 路由。

        输入：请求行中的 URL。
        输出：静态文件、健康 JSON、样例快照或 SSE 流。
        副作用：仅写响应与采集只读指标；无业务写入。
        """

        if not self._host_allowed():
            self._send_json({"error": "host_not_allowed"}, status=HTTPStatus.FORBIDDEN)
            return
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path == "/api/health":
            self._send_json(
                {
                    "ok": True,
                    "service": "antnest-live-monitor",
                    "read_only": True,
                    "active_clients": self.server.client_count(),
                }
            )
            return
        if parsed.path == "/api/snapshot":
            self._serve_snapshot(head_only=False)
            return
        if parsed.path == "/api/stream":
            self._serve_sse()
            return
        self._serve_static(parsed.path, head_only=False)

    def do_HEAD(self) -> None:
        """处理 HEAD，与 GET 使用同一安全边界但不发送正文。

        输入：请求行中的 URL。
        输出：仅响应头。
        副作用：快照 HEAD 可能触发只读采集；不写业务状态。
        """

        if not self._host_allowed():
            self.send_error(HTTPStatus.FORBIDDEN)
            return
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path == "/api/health":
            self._send_json({"ok": True, "service": "antnest-live-monitor", "read_only": True}, head_only=True)
        elif parsed.path == "/api/snapshot":
            self._serve_snapshot(head_only=True)
        else:
            self._serve_static(parsed.path, head_only=True)

    def do_POST(self) -> None:
        """明确拒绝任何写入类请求。

        输入：任意 POST。
        输出：405 JSON 错误。
        副作用：无。
        关键实现：监控器刻意不提供控制、启停、配置或记忆写入能力，方法白名单本身就是安全边界。
        """

        # 即使拒绝请求，也要有界消费已声明的小请求体并关闭连接；否则 HTTP/1.1
        # 长连接上的剩余字节会被当成下一条请求，导致后续静态请求出现伪 400/501。
        try:
            content_length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            content_length = 0
        if 0 < content_length <= 1024 * 1024:
            self.rfile.read(content_length)
        self.close_connection = True
        self._send_json(
            {"error": "read_only_monitor"},
            status=HTTPStatus.METHOD_NOT_ALLOWED,
            extra_headers={"Connection": "close"},
        )

    do_PUT = do_POST
    do_PATCH = do_POST
    do_DELETE = do_POST


def create_server(
    config: MonitorConfig,
    *,
    host: str = "127.0.0.1",
    port: int = 0,
    exit_with_client: bool = False,
    idle_grace_seconds: float = 12.0,
) -> MonitorHTTPServer:
    """组装采集器、快照服务和 HTTP 服务器。

    输入：监测配置、回环主机、端口（0 表示系统分配）、自动退出开关与宽限秒数。
    输出：尚未开始接受连接的 :class:`MonitorHTTPServer`。
    副作用：创建采集状态和绑定套接字；不启动后台线程。
    关键实现：强制只允许 ``127.0.0.1``，调用方不能意外把隐私遥测暴露到局域网。
    """

    if host not in {"127.0.0.1", "localhost"}:
        raise ValueError("AntNest Live 只允许绑定 127.0.0.1")
    collector = TelemetryCollector(config)
    snapshot_service = SnapshotService(collector)
    return MonitorHTTPServer(
        ("127.0.0.1", int(port)),
        snapshot_service=snapshot_service,
        refresh_seconds=config.refresh_seconds,
        exit_with_client=exit_with_client,
        idle_grace_seconds=idle_grace_seconds,
    )


def start_idle_reaper(server: MonitorHTTPServer) -> threading.Thread | None:
    """启动“最后一个窗口关闭后回收后台进程”的看守线程。

    输入：允许自动退出的服务器。
    输出：已启动的守护线程；未启用时返回 ``None``。
    副作用：线程等待首个 SSE 客户端，之后在持续空闲达到宽限期时调用 ``server.shutdown``。
    关键实现：先等待 ``client_seen`` 最多 90 秒，避免慢启动浏览器被误关；若浏览器根本没有连上，
    超时后同样回收后台服务，避免遗留常驻 Python。随后每半秒检查连接数，期间 EventSource 自动重连
    会重置空闲计时。
    """

    if not server.exit_with_client:
        return None

    def reap() -> None:
        """执行空闲回收循环。

        输入：无，只读取所属服务器的连接计数。
        输出：无。
        副作用：满足条件时终止服务器主循环。
        关键实现：进入首次连接前不退出；断线宽限避免页面刷新产生竞态。
        """

        if not server.client_seen.wait(90.0):
            server.shutdown()
            return
        idle_since: float | None = None
        while not server.stop_event.wait(0.5):
            if server.client_count() == 0:
                idle_since = idle_since or time.monotonic()
                if time.monotonic() - idle_since >= server.idle_grace_seconds:
                    server.shutdown()
                    return
            else:
                idle_since = None

    thread = threading.Thread(target=reap, name="antnest-live-reaper", daemon=True)
    thread.start()
    return thread
