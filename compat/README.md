# 兼容归档

此目录只保存已退出当前入口的旧启动器，用于审计和临时迁移。

- 当前正式安装入口：仓库根目录 `Install-TreeRing.cmd`
- 当前正式卸载入口：仓库根目录 `Uninstall-TreeRing.cmd`
- 旧启动器：[`legacy-launchers/`](legacy-launchers/)

旧启动器仍指向同一安装器和卸载器，但不保证未来版本继续保留。新脚本、文档和自动化不得依赖此目录。
