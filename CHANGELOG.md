# 变更记录

## 1.2.1 · 2026-11-27 · 维护补充

- CI 与 Release 工作流升级到 `actions/checkout@v7`、`actions/setup-python@v7` 和 `softprops/action-gh-release@v3`。
- 启用 Dependabot 每周检查 GitHub Actions 依赖。

## 1.2.0 · 2026-11-27

- 根目录只保留当前正式安装与卸载入口，旧启动器归档到 `compat/legacy-launchers/`。
- 将 `docs/root/` 拆分为 `getting-started`、`architecture`、`operations`、`reference` 和 `history`。
- 将历史交付报告、旧品牌全文、发布说明和快照说明分别归入稳定目录。
- 删除与正式结构图哈希完全相同的重复图片。
- 新增贡献指南、支持说明、行为规范、Issue 模板、PR 模板和 CODEOWNERS。
- `neuro-brain`、`neuro_*`、`NeuroBrainWatchdog`、`NEURO_*`、数据库、端口和运行数据路径保持不变。

## 1.1.3 · 2026-11-27

- 中文正式名改为“年轮”，不再附加“记忆”“系统”等后缀。
- 英文正式名改为 `TreeRing Memory`，GitHub 仓库迁移到 `treering-memory`。
- 新增 `Install-TreeRing.cmd` 与 `Uninstall-TreeRing.cmd`，旧入口保留为兼容别名。
- 品牌资产、安装器显示名、文档入口和发布包名称统一改用新品牌。
- 保留 `neuro-brain`、`neuro_*`、`NeuroBrainWatchdog`、`NEURO_*` 和现有数据路径，避免破坏运行环境。
- 新增 `2026-11-27-r1` 快照。

## 1.1.2 · 2026-11-26

- 新增“黑白脑枢”品牌标识，以连续单线构成左右大脑半球，中央圆点表示总脑与裁决枢轴。
- 提供主标 SVG、1024×1024 PNG、深色与浅色单色版本。
- 新增 1280×640 GitHub 社交预览图。
- 在根 README、文档首页和品牌规范中加入标识入口。
- 新增 `2026-11-26-r3` 快照。

## 1.1.1 · 2026-11-26

- 新增知枢记忆全量落地结构分层图快照，文件为 `docs/root/知枢记忆-全量落地结构分层图-2026-11-26-2253.png`。
- 在仓库首页和文档首页增加结构图入口，便于直接查看六层系统全貌。
- 原图按 SHA-256 固定归档，不修改、不覆盖既有结构图资产。
- 新增 `2026-11-26-r2` 快照。

## 1.1.0 · 2026-11-26

- 正式启用中文品牌名“知枢记忆（ZhiShu Memory）”。
- 统一 README、架构总览、使用说明、服务文档、安装器和发布说明中的用户可见名称。
- 新增 `BRANDING.md`，明确产品品牌与工程标识的兼容边界。
- 发布包名称调整为 `zhishu-memory-v<版本>.zip`。
- 保留 `neuro-brain`、`NeuroBrainWatchdog`、`neuro_*` MCP 工具名、端口、数据库路径和既有安装目录，确保升级不破坏现有运行环境。
- 新增 `2026-11-26-r1` 快照。

## 1.0.1 · 2026-11-25

- 修复 Windows CI 因 `core.autocrlf` 导致 31 个文本文件快照哈希不一致。
- 将所有受控文本文件统一为 LF，保持跨平台快照稳定。
- 恢复被 `.gitignore` 误排除的 `app/docker/.env.full.example`。
- 新增 `SNAPSHOT_ID` 当前快照指针，避免测试固定读取旧版本快照。
- 新增 `2026-11-25-r2` 快照。
- 保留 `v1.0.0` 作为历史版本，不覆盖已发布标签。

## 1.0.0 · 2026-11-25

- 建立完整源码仓库结构。
- 收录编排器、服务、配置、设计、测试、Wiki 文档和验证资产。
- 新增 Windows 一键安装与卸载器。
- 新增依赖锁、可复现安装、随机本地密钥和本机回环默认值。
- 新增快照清单、SHA-256 校验、CI 与自动 Release 工作流。
- 排除业务数据、笔记投影、虚拟环境、模型二进制、日志、备份和真实凭证。
