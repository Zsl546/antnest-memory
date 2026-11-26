# 获取支持

## 使用问题

先按以下顺序排查：

1. [安装与升级](docs/operations/INSTALL.md)
2. [故障排查](docs/operations/TROUBLESHOOTING.md)
3. 运行 `pwsh -File .\scripts\Test-Package.ps1`
4. 运行生产自检 `python C:\neuro-brain-service\verify.py`

提交 Issue 时请提供版本、Windows 版本、复现步骤、预期结果、实际结果和脱敏后的日志片段。

## 安全问题

不要公开提交密钥、数据库、个人路径或可利用细节。处理边界见 [SECURITY.md](SECURITY.md)。

## 不在支持范围

- 与本地记忆系统无关的通用编码任务；
- 绕过 `neuro-brain` 直接操作五个底层引擎；
- 手工修改记忆数据库或 Obsidian 投影；
- 未经授权的数据删除、迁移或计划任务重建。
