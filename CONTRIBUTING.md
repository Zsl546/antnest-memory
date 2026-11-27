# 参与开发

## 基本原则

- 当前正式入口只保留 `Install-AntNest.cmd` 和 `Uninstall-AntNest.cmd`；历史品牌入口仅存在于 `compat/legacy-launchers/` 兼容归档。
- `neuro-brain`、`neuro_*`、`NeuroBrainWatchdog`、`NEURO_*`、数据库路径和端口属于兼容契约，不得仅为品牌统一而重命名。
- 第一方源码必须使用中文注释说明文件职责、输入、输出、副作用和关键失败回退。
- 不提交数据库、日志、缓存、密钥、个人路径、虚拟环境或生成产物。

## 目录职责

| 目录 | 职责 |
|---|---|
| `app/` | 编排器、配置、业务逻辑和验证资产 |
| `service/` | 常驻服务、MCP 桥接和运行态验证 |
| `installer/` | Windows 安装、卸载与只读校验 |
| `docs/` | 按读者任务分层的稳定文档 |
| `snapshots/` | 不可变文件清单与状态说明 |
| `compat/` | 已退出主入口的兼容文件 |
| `scripts/` | 构建、发布和质量门禁 |

## 提交前检查

```powershell
pwsh -NoProfile -ExecutionPolicy Bypass -File .\scripts\Test-Branding.ps1
pwsh -NoProfile -ExecutionPolicy Bypass -File .\scripts\Test-Package.ps1
pwsh -NoProfile -ExecutionPolicy Bypass -File .\scripts\Build-Release.ps1
```

涉及运行态或服务逻辑时，再执行：

```powershell
$python = '.\app\.venv\Scripts\python.exe'
& $python C:\neuro-brain-service\verify.py
& $python C:\neuro-brain-service\run_all_verify.py
```

如果目标机器没有生产服务，至少完成 `scripts/Build-Release.ps1` 的隔离验证。

## 发布

版本发布使用标签触发，不使用普通 `main` 推送自动发版。标签必须与 `VERSION` 完全一致。

## Pull Request

PR 应说明：

1. 变更目的与影响面；
2. 是否涉及兼容契约、数据库或计划任务；
3. 验证命令与实际结果；
4. 回滚方法；
5. 新增文档在 `docs/README.md` 中的分类位置。

## 文档命名

- 当前稳定文档使用小写英文文件名和连字符。
- 历史报告保留编号，放在 `docs/history/`。
- 不新增 `docs/root/`、`release-notes/` 或根目录散落报告。
