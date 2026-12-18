<p align="center">
  <img src="docs/brand/antnest-mark-1024.png" width="164" alt="蚁巢品牌标识">
</p>

# AntNest Memory

本仓库是 **蚁巢** 的源代码、文档、验证资产和 Windows 一键安装器。版本：`2.2.3`。

它不是个人记忆数据的备份：业务数据库、黑曜石投影、日志、缓存、备份和密钥不进入仓库。

## 从哪里开始

- 首次安装：[安装与升级](docs/operations/INSTALL.md)
- 启停边界：[Codex 会话生命周期](docs/operations/SESSION-LIFECYCLE.md)
- 使用说明：[完整使用文档](docs/getting-started/usage.md)
- 架构说明：[系统架构](docs/architecture/README.md)
- 文档总览：[文档中心](docs/README.md)
- 变更记录：[CHANGELOG.md](CHANGELOG.md)
- 参与开发：[CONTRIBUTING.md](CONTRIBUTING.md)

## 名称与兼容性

- 中文正式名：**蚁巢**
- 英文正式名：`AntNest Memory`
- GitHub 仓库名：`antnest-memory`
- 工程标识：`neuro-brain`、`NeuroBrain`、`NeuroBrainWatchdog` 和 `neuro_*` MCP 工具名继续保持不变

工程标识承载现有数据库路径、服务端口、计划任务和 Codex 配置。此次品牌统一只调整用户可见名称，不迁移数据，也不改变运行协议。

## 当前结构快照

![蚁巢六层结构与真实链路](docs/architecture/diagrams/six-layer-structure-2026-12-18.png)

图片记录时间为 2026-12-18 19:20，展示当前 Codex 按需会话生命周期、MCP 桥接、总大脑双循环、8 个在线环境/功能脑、1 个离线巩固脑、4 个项目脑、五引擎、离线嵌入服务、6 个 Docker 持久卷和只读可视化观测链路。图中运行数据是时间点快照，实时状态应以 `neuro_status` 和 `neuro_guard_status` 为准；可重新生成图片的源文件为 [结构分层图 HTML](docs/architecture/diagrams/six-layer-structure.html)。

## 本地实时可视化窗口

仓库内置一个面向当前部署的只读观察窗口，可实时展示 MCP 接入、生命周期、治理链、五引擎、存储体积变化与新增日志安全分类，并支持历史回放和五段原理导览：

```powershell
python .\visualizer\antnest_live\launcher.py
```

Windows 也可直接双击 `visualizer\start.cmd`。窗口只绑定 `127.0.0.1`，不打开 `memory.db`、不读取记忆正文或 Obsidian 正文，也不提供启动、停止或修改蚁巢的控制接口。详细边界与自检方式见 [实时可视化监视器](visualizer/README.md)。

## 一键安装

Windows 10/11 x64：

1. 从 GitHub Release 下载 `antnest-memory-v2.2.3.zip`，或下载仓库 ZIP。
2. 解压到普通目录，不要直接在 ZIP 内运行。
3. 双击仓库根目录的 `Install-AntNest.cmd`。
4. 同意 UAC；安装器会创建隔离环境、安装锁定依赖、准备 Neo4j/Qdrant、清理旧自动任务并合并 Codex MCP 配置。
5. 重启 Codex，确认可见 11 个 `neuro_*` 工具。

默认安装目录：

`%LOCALAPPDATA%\NeuroBrain`

安装器不会覆盖已经存在的 `data`、`obsidian-vault`、`.venv`、`.venvs` 或运行日志；升级时数据保留。

## 安装器能力

- Python 3.11：优先复用，缺失时尝试通过 `winget` 安装。
- Java 21：优先复用，缺失时尝试通过 `winget` 安装。
- Neo4j 5.26.34：复用已有 `C:\neo4j` 或安装目录内版本；也可通过 `-Neo4jZipPath` 离线提供。
- Qdrant 1.20.2：复用已有 `C:\qdrant` 或下载官方 Windows ZIP，并校验 SHA-256。
- Hindsight、lore、MemoryOS、orchestrator：五个隔离虚拟环境，按当前已验证环境生成锁定依赖。
- MiniLM 量化 ONNX：从 Hugging Face 镜像下载并预置。
- 启动方式：Codex 加载 `neuro-brain` MCP 时登记会话租约，由唯一会话监督器隐藏启动 watchdog、scheduler、容器和 Docker Desktop。
- 关闭方式：最后一个 Codex 会话退出后，监督器先停 scheduler 与 watchdog，再停蚁巢容器；若没有其他容器，继续关闭 Docker Desktop。
- 计划任务：不再自动运行 `Maintenance`、`Outbox` 或 `Scheduler`；`NeuroBrainWatchdog` 仅保留为禁用的人工恢复定义。
- Codex MCP：安全合并 `%USERPROFILE%\.codex\config.toml`，已有配置先备份。
- 网络边界：新安装默认让 Neo4j、Qdrant、Hindsight、lore、MemOS 只监听 `127.0.0.1`。

## 先验证，后安装

```powershell
pwsh -File .\installer\scripts\Install-AntNest.ps1 -ValidateOnly
```

只读校验不会安装软件、下载依赖、写 Codex 配置或修改计划任务。

## 自定义安装

```powershell
pwsh -File .\installer\scripts\Install-AntNest.ps1 `
  -InstallRoot 'D:\NeuroBrain' `
  -Neo4jHome 'C:\neo4j' `
  -QdrantExe 'C:\qdrant\qdrant.exe'
```

常用参数：

| 参数 | 作用 |
|---|---|
| `-InstallRoot` | 安装目录 |
| `-Neo4jHome` | 复用已有 Neo4j |
| `-QdrantExe` | 复用已有 Qdrant |
| `-Neo4jZipPath` | 使用离线 Neo4j ZIP |
| `-QdrantZipPath` | 使用离线 Qdrant ZIP |
| `-PipIndexUrl` | PyPI 或镜像地址 |
| `-SkipServiceRegistration` | 不注册计划任务 |
| `-SkipCodexConfig` | 不修改 Codex 配置 |
| `-ValidateOnly` | 只读验证安装包 |

## 目录

```text
.
├─ app/                记忆编排器、配置、演示与验证资产
├─ service/            Codex 按需服务、MCP 桥接、验证与恢复
├─ installer/          Windows 安装与卸载逻辑
├─ locks/              已验证环境的依赖锁
├─ scripts/            构建、发布、快照与质量检查
├─ docs/
│  ├─ getting-started/ 安装后的使用与 Windows 快速开始
│  ├─ architecture/    架构、实现原理与结构图
│  ├─ operations/      安装、备份、网络边界与故障排查
│  ├─ reference/       Agent 规则、存储与知识库参考
│  ├─ design/          原始设计文档
│  ├─ testing/         测试报告与实现记录
│  ├─ releases/        发布说明与打包流程
│  ├─ history/         历史交付报告与旧品牌资料
│  ├─ brand/           品牌规范与视觉资产
│  └─ wiki/            按主题组织的知识 Wiki
├─ snapshots/          不可变快照清单与说明
├─ compat/             旧入口兼容归档
├─ .github/            CI、Release、Issue 与 PR 模板
├─ Install-AntNest.cmd
└─ Uninstall-AntNest.cmd
```

品牌命名与兼容边界见 [品牌规范](docs/brand/GUIDELINES.md)。旧启动器已移入 [兼容归档](compat/README.md)，根目录只保留当前正式入口。

## 安全与隐私

- 不提交真实记忆数据库或黑曜石投影。
- 不提交 `.venv/.venvs`、模型二进制、日志、PID、备份和临时验证输出。
- 不提交真实 API Key、Neo4j 密码或 OAuth 凭证。
- 安装时生成随机本地密钥。
- 新安装默认仅允许本机回环访问内部服务。
- 当前 Codex 模型推理仍是外部模型调用；本地存储不等于端到端离线。

详见 `SECURITY.md` 与 `docs/operations/`。

## 许可边界

本仓库是 **source-available**，不是开源许可项目。第一方代码、文档、品牌
资产和发布包的全部权利由版权持有人保留；GitHub 服务条款明确允许的查看与
Fork 行为除外，其他复制、修改、再分发或商业使用需另行书面授权。第三方
依赖继续适用其各自许可证，详见 `LICENSE` 与 `NOTICE.md`。

## 更新与卸载

更新时重新下载新版本并运行安装器；已有业务数据会保留。安装前建议按 `docs/operations/BACKUP_RESTORE.md` 备份。

卸载：

```powershell
.\Uninstall-AntNest.cmd
```

默认只移除计划任务并停止服务，保留数据。彻底删除需要显式使用 `-PurgeInstallRoot`。

## 上游依赖

系统依赖 Hindsight、lore、MemoryOS、Neo4j、Qdrant、MCP、Hugging Face 模型及其他 Python 包。各依赖适用其自身许可证；本仓库不重新授权第三方代码或二进制。
