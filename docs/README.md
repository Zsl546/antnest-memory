# 蚁巢文档中心

本目录按“读者任务”而不是文件来源分类。当前事实以源码、实时状态和最新发布说明为准；历史目录只用于审计，不应作为当前操作依据。

## 一、首次使用

1. [安装与升级](operations/INSTALL.md)
2. [Windows 快速开始](getting-started/windows.md)
3. [完整系统使用说明](getting-started/usage.md)
4. [网络边界](operations/NETWORK_BOUNDARY.md)

## 二、理解系统

- [架构入口](architecture/README.md)
- [架构设计](architecture/design.md)
- [实现原理](architecture/implementation-principles.md)
- [完整落地说明](architecture/full-implementation.md)
- [系统 Wiki](wiki/index.md)

## 三、日常运维

- [备份与恢复](operations/BACKUP_RESTORE.md)
- [备份清单](operations/backup-manifest.md)
- [故障排查](operations/TROUBLESHOOTING.md)
- [发布与打包](releases/PACKAGING.md)

## 四、开发与验证

- [设计文档](design/)
- [测试与验证记录](testing/)
- [Agent 规则](reference/agent-policy.md)
- [存储容器参考](reference/storage-containers.md)
- [知识库构建报告](reference/knowledge-base-build.md)

## 五、发布与历史

- [发布说明](releases/README.md)
- [不可变快照](../snapshots/)
- [历史交付报告](history/implementation-reports/)
- [旧品牌资料](history/legacy-brand/)

## 目录约定

| 目录 | 用途 |
|---|---|
| `getting-started/` | 面向使用者的安装后操作 |
| `architecture/` | 稳定架构、原理和结构图 |
| `operations/` | 安装、备份、网络与故障处置 |
| `reference/` | 可查阅的规则、存储和构建参考 |
| `design/` | 设计与方案原文 |
| `testing/` | 测试、实现、审查和复验记录 |
| `releases/` | 发布说明与打包规范 |
| `history/` | 旧品牌、历史交付和已归档材料 |
| `brand/` | 品牌规范与视觉资产 |
| `wiki/` | 按主题交叉链接的知识条目 |

## 维护规则

- 当前操作文档不得引用已删除的根目录或 `docs/root/` 路径。
- 新增文档先判断属于“入门、架构、运维、参考、设计、测试、发布、历史”中的哪一类。
- 历史文档保留原意；若与当前代码冲突，以当前代码和实时验证结果为准。
- 发布包中不得包含数据库、日志、缓存、密钥、虚拟环境和个人路径。
