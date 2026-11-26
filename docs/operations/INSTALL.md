# 年轮：安装与升级

## 前置条件

- Windows 10/11 x64；
- 至少 6 GB 可用磁盘空间；
- 首次安装需联网获取 Python 包、模型、Neo4j/Qdrant（若本机未安装）。

## 安装

双击仓库根目录的 `Install-TreeRing.cmd`。安装器会显示“年轮（TreeRing Memory）”品牌，并请求管理员权限以注册计划任务。旧启动器已移入 `compat/legacy-launchers/`，仅用于兼容，不是正式入口。

安装步骤：

1. 检查发布包是否被改坏或混入运行时数据；
2. 解析 Python 3.11 和 Java 21；
3. 复用或准备 Neo4j/Qdrant；
4. 复制源码和文档；
5. 创建五个隔离 venv 并安装锁定依赖；
6. 下载 MiniLM ONNX；
7. 生成随机本地密码与 API Key；
8. 合并 Codex MCP 配置；
9. 注册 `NeuroBrainWatchdog`；
10. 等待五个端口就绪并初始化主库/环境脑；
11. 执行基础验证。

## 只读校验

```powershell
pwsh -File .\installer\scripts\Install-NeuroBrain.ps1 -ValidateOnly
```

## 离线工具包

如果网络无法访问 Neo4j 或 GitHub：

- Neo4j：从官方 Deployment Center 下载 `neo4j-community-5.26.34-windows.zip`，传 `-Neo4jZipPath`。
- Qdrant：下载 v1.20.2 Windows ZIP，传 `-QdrantZipPath`。安装器仍会校验已知 SHA-256。

## 升级

重新运行新版本安装器即可。默认保留：

- `app/data`；
- `app/obsidian-vault`；
- `app/models`；
- `.venv/.venvs`；
- `service/config.ps1`、日志、PID 和备份。

升级前建议备份数据。
