# Windows Docker 端口自愈

## 适用症状

- Docker 容器显示 `healthy`，但 Codex 访问 `127.0.0.1:8888` 或 `127.0.0.1:8765` 失败。
- `docker compose up -d` 报告端口被禁止绑定。
- `watchdog.log` 持续出现 `not ready`，但容器本身没有崩溃。

## 根因

Windows 动态端口保留区间可能覆盖固定服务端口。当前故障中 `8765` 位于保留区间 `8690–8789`，Docker 无法在宿主机发布该端口。

## 自动恢复

`service\watchdog.ps1` 在 Docker 模式下会：

1. 检查五个固定端口；
2. 读取 `netsh interface ipv4 show excludedportrange protocol=tcp`；
3. 若缺失端口被 Windows 保留，短暂停止 `winnat`；
4. 仅对缺失端口的服务执行 `docker compose up -d --force-recreate --no-deps`；
5. 立即恢复 `winnat`；
6. 再次验证全部端口。

数据卷不会重建。其他健康服务不会被重启。

## 手工诊断

```powershell
netsh interface ipv4 show excludedportrange protocol=tcp
docker compose -p docker -f <COMPOSE_FILE> ps
Get-Content <SERVICE_ROOT>\logs\watchdog.log -Tail 100
```

## 安全边界

- 不删除 Docker 数据卷；
- 不清空记忆数据库；
- 不修改端口号或兼容契约；
- 不绕过 MCP、门控、去重或人审。
