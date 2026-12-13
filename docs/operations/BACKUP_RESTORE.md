# 备份与恢复

## 不在 Git 中保存的内容

记忆数据库、环境脑数据库、项目节点、Obsidian 投影、日志和运行状态必须单独备份，不进入 GitHub。

## 备份范围

至少包括：

- `app/data/`；
- `app/obsidian-vault/`；
- `service/config.ps1`；
- `%USERPROFILE%\.codex\config.toml` 中与 `neuro-brain` 相关的配置；
- 安装状态 `install-state.json`；
- 环境库默认目录 `%USERPROFILE%\.neuro-brain\envs`；
- lore 本地数据 `%USERPROFILE%\.lore`；
- 必要时备份 Neo4j 和 Qdrant 数据目录。

## 安全备份

1. 停止 `NeuroBrainWatchdog` 及子服务。
2. 确认没有进程占用数据库。
3. 复制到独立磁盘或加密存储。
4. 对备份生成 SHA-256。
5. 在隔离目录做恢复演练。

## 恢复

1. 安装同版本或兼容版本到全新目录。
2. 关闭 Codex，等待会话监督器停止 scheduler、watchdog 与蚁巢容器。
3. 恢复数据库、配置、环境库和笔记投影。
4. 运行 `bootstrap_landing.py --only envs,lorekey,loremodel,outbox,verify`。
5. 运行 `service/verify.py`。
6. 验证召回、写入、纠错、回写和守护。

## 注意

- 不要直接用 Git 恢复业务数据。
- 不要把旧版本数据库强行套用到结构性不兼容的新代码。
- 恢复前必须保留失败现场。
