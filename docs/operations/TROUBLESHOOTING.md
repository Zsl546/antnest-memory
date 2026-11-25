# 故障排查

## 安装失败

查看：

`%LOCALAPPDATA%\NeuroBrain\logs\install-*.log`

常见原因：

- Python/Java 未进入 PATH；
- PyPI 镜像缺包；
- Neo4j 下载地址被网络策略阻断；
- GitHub Release 下载被阻断；
- 管理员权限未授予；
- Codex 配置已存在未标记的 `[mcp_servers.neuro-brain]`。

## 服务未启动

```powershell
Get-ScheduledTask -TaskName NeuroBrainWatchdog
Get-Content "$env:LOCALAPPDATA\NeuroBrain\service\logs\watchdog.log" -Tail 100
```

检查五个端口：

```powershell
7687,6333,8888,8765,8001 | ForEach-Object {
  Test-NetConnection 127.0.0.1 -Port $_
}
```

## Codex 看不到工具

- 确认 `%USERPROFILE%\.codex\config.toml` 存在受管段；
- 确认路径中的 Python 和 `codex_bridge.py` 存在；
- 重启 Codex；
- 手工运行 `service\verify.py`；
- 查看 `service\logs\codex_bridge.log`。

## 引擎降级

分别检查 Hindsight、lore、MemOS 日志。不要通过直接改数据库、删除事件或关闭完整性检查来“修复”。
