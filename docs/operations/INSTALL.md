# 蚁巢：安装与升级

## 前置条件

- Windows 10/11 x64；
- 至少 6 GB 可用磁盘空间；
- 首次安装需联网获取 Python 包、模型、Neo4j/Qdrant（若本机未安装）。

## 安装

双击仓库根目录的 `Install-AntNest.cmd`。安装器会显示“蚁巢（AntNest Memory）”品牌；Codex 使用蚁巢时按需隐藏启动，日常不需要常驻后台。历史品牌旧启动器已移入 `compat/legacy-launchers/`，仅用于兼容，不是正式入口。

安装步骤：

1. 检查发布包是否被改坏或混入运行时数据；
2. 解析 Python 3.11 和 Java 21；
3. 复用或准备 Neo4j/Qdrant；
4. 复制源码和文档；
5. 创建五个隔离 venv 并安装锁定依赖；
6. 下载 MiniLM ONNX；
7. 生成随机本地密码与 API Key；
8. 合并 Codex MCP 配置；
9. 删除旧 `Maintenance`、`Outbox`、`Scheduler` 自动任务，仅保留禁用的
   `NeuroBrainWatchdog` 人工恢复定义；
10. 为安装进程登记临时租约，由会话监督器拉起本次安装所需的 Docker 与五个本地服务；
11. 等待五个端口就绪并初始化主库/环境脑；
12. 执行基础验证。

安装器退出后临时租约失效，监督器会关闭本次安装拉起的依赖。Docker Desktop 和看门狗
不会随 Windows 登录自动启动。重启 Codex 并加载 `neuro-brain` MCP 时，桥接器会登记
正式会话租约，由唯一监督器再次按需、隐藏地拉起所需服务。最后一个 Codex 会话关闭后，
监督器按 `scheduler → watchdog → 蚁巢容器 → Docker Desktop` 顺序收口。

## 只读校验

```powershell
pwsh -File .\installer\scripts\Install-AntNest.ps1 -ValidateOnly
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
