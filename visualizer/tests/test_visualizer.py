"""实时可视化监视器的标准库回归测试。

# 语言与运行环境：Python 3.10+ ``unittest``，不访问真实业务数据库。
# 命名格式：测试类使用 PascalCase，方法使用 ``test_`` 前缀。
# 文件目的：验证路径发现、拓扑引用完整性、日志脱敏、体积差值、HTTP 只读边界与静态托管。
# 方案优势：所有业务路径放在临时目录，测试既不触碰蚁巢数据，也不依赖外网和第三方测试框架。
"""

# --- 蚁巢源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Python 3.10+ 标准库 ``unittest``，不访问真实记忆数据库或外网。
# 命名格式：测试类使用 PascalCase，测试方法使用 ``test_`` 前缀，辅助函数使用 snake_case。
# 文件目的：验证拓扑引用、配置发现、日志脱敏、WAL 差值、回环 HTTP 安全头与只读方法限制。
# 主要实现逻辑：用临时目录构造隔离夹具，注入离线服务探测替身，并在必要时短暂绑定回环端口发请求。
# 方案优势：测试既覆盖隐私红线，也不依赖真实运行实例；相比直接访问生产目录，可在 CI 和日常修改中安全重复执行。
# 输入与输出：输入为临时夹具和模块接口；输出为 unittest 断言结果；副作用仅限临时目录和回环套接字。
# --------------------

from __future__ import annotations

import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

VISUALIZER_ROOT = Path(__file__).resolve().parents[1]
if str(VISUALIZER_ROOT) not in sys.path:
    sys.path.insert(0, str(VISUALIZER_ROOT))

from antnest_live.collector import TelemetryCollector
from antnest_live.config import MonitorConfig, SERVICES, discover_config
from antnest_live.server import create_server
from antnest_live.topology import topology_snapshot


def offline_probe() -> dict[str, dict[str, object]]:
    """生成五行离线服务探测结果，隔离单元测试与宿主端口。

    输入：无。
    输出：与真实采集器同形状的 service_id 字典。
    副作用：无。
    """

    return {
        spec.service_id: {
            "id": spec.service_id,
            "label": spec.label,
            "role": spec.role,
            "port": spec.port,
            "tcp_open": False,
            "http_status": None,
            "state": "offline",
            "latency_ms": None,
            "message": "test-offline",
        }
        for spec in SERVICES
    }


class TopologyTests(unittest.TestCase):
    """验证静态架构图文字与引用始终一致。

    输入：无；由 unittest 自动实例化。
    输出：拓扑引用完整性断言结果。
    副作用：只读取模块内静态常量，不访问真实服务。
    关键实现：遍历边与导览场景，确保所有节点和边标识都存在于同一快照。
    """

    def test_edges_and_guides_only_reference_existing_objects(self) -> None:
        """所有边和导览引用的节点、边都必须存在，避免画面出现悬空对象。

        输入：无。
        输出：断言结果。
        副作用：无。
        关键实现：检查标识唯一性和集合包含关系，发现缺失引用即让测试失败。
        """

        topology = topology_snapshot()
        node_ids = {node["id"] for node in topology["nodes"]}
        edge_ids = {edge["id"] for edge in topology["edges"]}
        self.assertEqual(len(node_ids), len(topology["nodes"]))
        self.assertEqual(len(edge_ids), len(topology["edges"]))
        for edge in topology["edges"]:
            self.assertIn(edge["source"], node_ids)
            self.assertIn(edge["target"], node_ids)
        for scene in topology["guide_scenes"]:
            self.assertTrue(set(scene["nodes"]).issubset(node_ids))
            self.assertTrue(set(scene["edges"]).issubset(edge_ids))


class ConfigTests(unittest.TestCase):
    """验证默认发现结果指向源码仓库与可用服务目录，而非启动工作目录。

    输入：无；由 unittest 自动实例化。
    输出：路径与版本发现断言结果。
    副作用：只读 VERSION 与本机服务配置。
    关键实现：从任意当前目录运行测试时，仍以本包所属仓库作为源码根，并确认服务目录中
    存在真实监督器文件；不写死本机目录名，以兼容 GitHub Runner 的仓库内 ``service/``。
    """

    def test_default_repo_is_package_repository(self) -> None:
        """从任意当前目录导入时应识别本仓库、版本与可用服务目录。

        输入：无。
        输出：断言结果。
        副作用：只读 VERSION 与可能的服务配置。
        关键实现：验证仓库根和版本一致，并用监督器文件存在性检查服务根，避免不同机器、
        安装目录或 CI 工作区因目录名不同而假失败。
        """

        config = discover_config()
        expected_version = (VISUALIZER_ROOT.parent / "VERSION").read_text(encoding="utf-8-sig").strip()
        self.assertEqual(config.repo_root, VISUALIZER_ROOT.parent.resolve())
        self.assertEqual(config.version, expected_version)
        self.assertTrue(
            (config.service_root / "session_supervisor.py").is_file(),
            f"服务目录缺少 session_supervisor.py：{config.service_root}",
        )


class CollectorTests(unittest.TestCase):
    """使用临时目录验证采集器的隐私与差值逻辑。

    输入：每个用例独占的临时仓库、运行时与服务目录。
    输出：脱敏、体积差值、节点状态等断言结果。
    副作用：只修改 TemporaryDirectory 夹具，不触碰生产数据。
    关键实现：注入离线探针并写入模拟日志和 WAL，精确重现新增事件与字节增量。
    """

    def setUp(self) -> None:
        """创建隔离的仓库、运行时与服务目录。

        输入：无。
        输出：无。
        副作用：在系统临时目录创建测试夹具，测试结束后由 ``TemporaryDirectory`` 清理。
        """

        self.temp = tempfile.TemporaryDirectory(prefix="antnest-live-test-")
        root = Path(self.temp.name)
        self.repo = root / "repo"
        self.runtime = root / "runtime"
        self.service = root / "service"
        (self.repo).mkdir(parents=True)
        (self.repo / "VERSION").write_text("2.2.2\n", encoding="utf-8")
        (self.runtime / "data" / "knowledge-base").mkdir(parents=True)
        (self.runtime / "obsidian-vault").mkdir(parents=True)
        (self.runtime / "backups").mkdir(parents=True)
        (self.runtime / "logs").mkdir(parents=True)
        (self.service / "logs").mkdir(parents=True)
        (self.service / "leases").mkdir(parents=True)
        (self.service / "pids").mkdir(parents=True)
        (self.runtime / "data" / "memory.db").write_bytes(b"D" * 1024)
        (self.runtime / "data" / "memory.db-wal").write_bytes(b"W" * 512)
        (self.runtime / "data" / "knowledge-base" / "node.json").write_text("{}", encoding="utf-8")
        (self.runtime / "obsidian-vault" / "note.md").write_text("# secret body", encoding="utf-8")
        (self.runtime / "backups" / "backup.bin").write_bytes(b"B" * 32)
        self.bridge_log = self.service / "logs" / "codex_bridge.log"
        self.bridge_log.write_text("2026-12-16 12:00:00 baseline ready\n", encoding="utf-8")
        self.config = MonitorConfig(
            repo_root=self.repo,
            runtime_root=self.runtime,
            service_root=self.service,
            refresh_seconds=1.0,
            version="2.2.2",
        )

    def tearDown(self) -> None:
        """清理临时测试夹具。

        输入：无，使用 ``setUp`` 创建的 TemporaryDirectory。
        输出：无。
        副作用：递归删除系统临时目录中的隔离夹具。
        关键实现：依赖 TemporaryDirectory 的可靠收尾，避免测试残留模拟数据。
        """

        self.temp.cleanup()

    def test_snapshot_redacts_new_log_and_tracks_metadata_delta(self) -> None:
        """新增日志里的秘密不能进入快照，WAL 增长应形成精确字节差值。

        输入：无。
        输出：断言结果。
        副作用：只修改临时夹具。
        """

        collector = TelemetryCollector(self.config, service_probe=offline_probe)
        first = collector.collect()
        self.assertEqual(first["schema"], 1)
        self.assertEqual(first["monitor"]["version"], "2.2.2")
        self.assertTrue(first["monitor"]["read_only"])
        with self.bridge_log.open("a", encoding="utf-8") as handle:
            handle.write("2026-12-16 12:00:01 ERROR password=TOPSECRET_VALUE neuro_status failed\n")
        with (self.runtime / "data" / "memory.db-wal").open("ab") as handle:
            handle.write(b"X" * 256)
        second = collector.collect()
        serialized = json.dumps(second, ensure_ascii=False)
        self.assertNotIn("TOPSECRET_VALUE", serialized)
        self.assertNotIn("secret body", serialized)
        self.assertTrue(any(event["kind"] in {"error", "warning"} for event in second["recent_events"]))
        sqlite = next(item for item in second["storage"]["items"] if item["id"] == "sqlite")
        self.assertEqual(sqlite["delta_bytes"], 256)
        self.assertEqual(sqlite["wal_bytes"], 768)
        self.assertTrue(all(node.get("live", {}).get("state") for node in second["nodes"]))


class ServerTests(unittest.TestCase):
    """验证本地 HTTP 服务的静态文件、快照与严格只读方法。

    输入：由用例创建的临时配置与随机回环端口。
    输出：HTTP 状态码、安全头和只读行为断言结果。
    副作用：短暂监听回环套接字并在 finally 中关闭。
    关键实现：同时验证 GET 正常响应、POST 被拒绝和 CSP 安全头存在。
    """

    def test_loopback_server_is_read_only_and_sets_security_headers(self) -> None:
        """GET 健康与页面成功，POST 必须返回 405，响应必须携带 CSP。

        输入：无。
        输出：断言结果。
        副作用：在临时目录创建配置并短暂绑定回环端口。
        """

        with tempfile.TemporaryDirectory(prefix="antnest-live-server-") as temp:
            root = Path(temp)
            for name in ("repo", "runtime/data/knowledge-base", "runtime/obsidian-vault", "runtime/backups", "runtime/logs", "service/logs", "service/leases", "service/pids"):
                (root / name).mkdir(parents=True, exist_ok=True)
            config = MonitorConfig(root / "repo", root / "runtime", root / "service", 1.0, "2.2.2")
            server = create_server(config, port=0)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                port = int(server.server_address[1])
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
                connection.request("GET", "/api/health")
                health = connection.getresponse()
                payload = json.loads(health.read().decode("utf-8"))
                self.assertEqual(health.status, 200)
                self.assertTrue(payload["read_only"])
                self.assertIn("Content-Security-Policy", dict(health.getheaders()))

                connection.request("POST", "/api/snapshot", body="{}")
                reject = connection.getresponse()
                reject.read()
                self.assertEqual(reject.status, 405)

                connection.request("GET", "/")
                page = connection.getresponse()
                body = page.read().decode("utf-8")
                self.assertEqual(page.status, 200)
                self.assertIn("蚁巢", body)
                self.assertIn("topologyCanvas", body)
                connection.close()
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
