# 变更记录

## 2.2.4 · 2026-12-18

- 修复只读可视化监视器在 GitHub Windows Runner 上的跨机器测试假设：不再要求服务目录必须名为 `neuro-brain-service`，改为验证发现到的服务目录包含真实 `session_supervisor.py`；兼容本机安装层与仓库内 `service/`。
- 保持 v2.2.3 已发布标签和 Release 资产不变；新增 `2026-12-18-r2` 快照与 `antnest-memory-v2.2.4.zip`。
- 其余功能、数据格式、MCP 协议与 v2.2.3 相同。

## 2.2.3 · 2026-12-18

- 新增本地只读实时可视化监视器 `visualizer/`：纯标准库采集、127.0.0.1 HTTP/SSE、Canvas 拓扑、事件流、存储元数据、历史回放与五段原理导览；不打开 `memory.db`，不读取记忆或 Obsidian 正文。
- 修复会话监督器被 Codex 桥接进程 Windows 作业对象连带回收的问题：改用 `Win32_Process.Create` 与隐藏窗口启动，并以 `OpenProcess + GetExitCodeProcess` 判断 PID 存活；最后一个会话退出后按序收口所有依赖。
- 将运行目录的 `Dockerfile.lore`、`Dockerfile.mos` 生产构建步骤回灌仓库：lore 迁移兼容补丁与量化 ONNX 就绪文件、MemOS 离线嵌入依赖与 `mos-embed/server.py` 均纳入构建。
- 将当前运行行为补齐到默认配置：工作/情绪/元认知/离线巩固功能脑开关、扩展调度本地旁路、项目脑本地词法相关性复核；不写入个人空间 ID、来源 URL 或密钥。
- 重绘 `docs/architecture/diagrams/six-layer-structure-2026-12-18.png` 并更新 HTML 源图，记录 v2.2.3 的会话生命周期、Cortex 双循环、8+1 环境/功能脑、4 项目脑、五引擎、离线嵌入、6 个 Docker 卷与存储快照。
- 发布与快照构建排除 `visualizer/.runtime` 浏览器缓存；发布门增加 Dockerfile 生产标记、监控器文件与架构图完整性检查。
- 将当前运行部署的 Docker 生产增强完整回灌仓库：离线 MemOS 嵌入服务、Lore 迁移兼容补丁、持久卷、外部卷声明、Hindsight 健康检查、Lore 数据库连接与健康检查、端口映射和本地嵌入参数。
- GitHub 仓库、Release 安装包、本机 `orchestrator`、`service`、`docker` 生产文件正式统一为逐字节一致；数据库、密钥、日志、用户配置和备份继续只保留在本机。
- 修复 v2.2.2 安装包的 Dockerfile 已引用 `mos-embed/server.py` 与 `lore_migrate_compat.py`、但 ZIP 未包含这些文件的发布缺口。
- Compose 的 Neo4j/Lore 凭据从写死默认值改为必填环境变量；watchdog 优先读取安装器配置，旧部署可从现有容器安全继承，不把真实密钥写入仓库。
- 新增发布门检查 Docker 生产编排标记、离线嵌入文件、迁移补丁和 watchdog 凭据继承逻辑。
- 新增 `2026-12-18-r1` 快照。

## 2.2.2 · 2026-12-13

- 修复发布 ZIP 与快照清单依赖 PowerShell 文化排序的问题；文件顺序统一改为 .NET `StringComparer.Ordinal`。
- 文件集合、大小和 SHA-256 实际一致时，中文 Windows 与英文 GitHub Runner 不再因排序规则不同生成不同清单字节。
- `BUILD-METADATA.json` 的文件顺序标识更新为 `relative-path-ordinal-utf8`。
- 新增 `2026-12-13-r4` 快照；其余运行能力、数据格式和 MCP 协议与 2.2.1 相同。

## 2.2.1 · 2026-12-13

- 召回改为词项相关性优先：中文 bigram、英文标识符和 IDF 覆盖率先过滤噪音，FTS、SimHash、外部引擎与 RRF 只做辅助融合。
- 旧 FTS 在启动时自动重建，新增中文 trigram 派生索引；完全无关查询返回空结果，不再返回 Amazon、API 或定价等高分噪音。
- 守护事件新增数据库级活动 fingerprint 唯一约束；32 路并发同指纹写入只保留一条活动事件且计数完整。
- 多 Codex 会话通过 SQLite 租约只运行一个后台守护主实例；其他会话保留 MCP 与同步观测，不再重复 heartbeat、探活、锁探测和采样。
- 守护审计覆盖区分“历史无数据”和“最近无异常”，状态响应增加审计源统计与 diagnosis reason。
- 记忆分类器改为加权、带置信度规则，补齐 entity、summary、feedback、skill 和 temporal，降低 fact 兜底偏斜。
- 新增默认 dry-run、apply 前自动备份、独立审计表的历史类型迁移工具。
- 将生产环境中的循环 B、判定器工厂、本地旁路、功能脑状态和离线巩固维护线程完整回灌仓库，修复“运行版比 GitHub 版本多能力”的发布偏差。
- 项目向量检索增加确定性本地相关性复核，避免弱命中被当作项目知识；输出回写审核通过后可观测记录循环 B 结果。
- 资料库 CLI 改为环境变量优先、`%LOCALAPPDATA%` 自动探测，不再把某一台电脑的用户绝对路径写入发行版。
- `neuro-readiness.sh` 同时识别 POSIX、Windows 虚拟环境和 PATH 中的 Python，健康与异常退出码真实可区分。
- Python 包版本同步为 `2.2.1`，补齐运行依赖和 `guardian`/`hardening` 子包发现配置。
- 发布 ZIP 固定文件排序、时间戳和压缩级别；连续两次构建 SHA-256 一致。
- 发布包与快照排除 `*.egg-info`、测试运行结果、缓存和临时构建目录；干净包 E2E 增加混入产物拦截。
- CI 增加核心离线回归、干净解压包 E2E、`pip check`、全 lock 依赖审计；Dependabot 覆盖 `app` 与 `locks`。
- 依赖豁免从“包版本整体放行”收紧为 PYSEC/GHSA 公告级白名单，同一锁定版本新增漏洞仍会阻断 CI。
- `pip 24.0` 与 `setuptools 65.5.0` 的已知漏洞通过锁定版本升级修复。
- 新增 `2026-12-13-r3` 快照。

## 2.2.0 · 2026-12-13

- 启动策略改为 Codex 按需加载：Windows 登录、后台空闲和未使用记忆 MCP 时不再启动 Docker 或看门狗。
- 新增机器级唯一 `session_supervisor.py`：多个 Codex 会话共享一个 watchdog、一个 scheduler 和一套依赖。
- 每个 `codex_bridge.py` 创建独立会话租约并每 10 秒续约；最后一个租约失效后按
  `scheduler → watchdog → Compose → Docker Desktop` 顺序关闭。
- 删除 `NeuroBrainMaintenance`、`NeuroBrainOutbox`、`NeuroBrainScheduler` 自动计划任务；
  `NeuroBrainWatchdog` 仅保留为禁用的人工恢复定义。
- watchdog 与 scheduler 增加租约兜底检查，避免会话监督器异常时永久常驻。
- 修复测试探针污染生产 outbox：`verify_landing.py` 无论 PASS/FAIL/异常均在 finally 中回滚，
  `run_all_verify.py` 增加末置回滚和 atexit 兜底。
- 修复守护事件无限重复：同一 fingerprint 的 open/ack 事件始终复用；outbox、心跳、待审和
  loop 条件恢复后自动 resolved；历史重复事件已收口。
- 新增 `service/start_watchdog_hidden.ps1`，由会话监督器以无窗口方式拉起守护进程。
- `NeuroBrainWatchdog` 保留为人工排障任务，但默认禁用；Docker Desktop `AutoStart` 关闭，`OpenUIOnStartupDisabled` 开启。
- 修复 Python 直接分离启动 PowerShell 时守护进程未进入主循环的问题，并消除启动器管道句柄导致桥接等待的问题。
- Neo4j 冷启动健康检查超时由 5 秒调整为 15 秒并增加 30 秒启动宽限，避免 `cypher-shell` 实测约 7 秒时被误判为 unhealthy。
- 修复 Windows 中文环境下对抗验证子进程按 GBK 解码 UTF-8 输出造成的假失败；基线回归改为校验运行前后数据零改写，不再写死历史记忆数量。
- 不修改数据库结构、MCP 工具协议、记忆语义或业务数据。
- 新增 `2026-12-13-r1` 快照。

## 2.1.0 · 2026-11-29

- 建立“源码注释六要素”标准：语言与运行环境、命名格式、文件目的、主要实现逻辑、方案优势、输入输出与副作用。
- 为全部第一方 Python 文件和定义补齐文件头及类/函数/方法级中文说明，共覆盖 111 个 Python 文件。
- 为 16 个 PowerShell 脚本补齐文件头、函数参数、命令调用、控制流、副作用和设计理由。
- 为 Bash、Batch、HTML、YAML、TOML 与 Dockerfile 补齐对应语言的工程头。
- 新增 Python、PowerShell、声明式源码三个可重复运行的注释整理工具，均支持只读审计和显式写入。
- 新增 `Test-SourceComments.py` 全仓审计器和 `docs/reference/source-comment-standard.md` 规范说明。
- `Test-Package.ps1` 新增注释质量门，存在缺失时阻止发布。
- 生产源码与发布源码均完成同一套注释整理；Python、PowerShell、Bash 和声明式配置全部通过语法检查。
- 红线测试由文件修改时间改为逐字节 SHA-256 锁定，合法注释变更不再造成假失败。
- 同时修复 Hindsight 在 Windows 上的启动冲突：仅绑定 `127.0.0.1:8888`，不再映射无业务依赖的 `9999` 管理端口。
- 完整回归恢复为 31/31 GREEN；生产主库业务记忆内容哈希在回归前后保持一致。
- 不改变数据库结构、MCP 协议、记忆语义或业务数据。
- 新增 `2026-11-29-r9` 快照。

## 2.0.1 · 2026-11-28

- 修复 Docker Desktop 在 Windows 动态保留端口与固定服务端口冲突时，容器虽健康但 Hindsight `8888`、lore `8765` 未发布到宿主机的问题。
- 看门狗新增端口保留区间检测；命中时短暂暂停 WinNAT，仅对缺失端口的 Compose 服务执行定向重建，随后立即恢复网络服务。
- 修复 `codex_bridge` 在 `tasklist` 返回空值并进入 PID 成员判断时触发 `TypeError`、导致自愈链路中断的问题。
- 补充维护锁和守护进程存活检查，避免桥接层重复拉起守护实例。
- 看门狗和配置脚本保持 PowerShell 5.1 兼容，并使用 UTF-8 BOM 承载中文注释。
- 实测 Hindsight、lore、MemOS 三项探针均为 HTTP 200，11 个 MCP 工具正常，守护 0 个未解决事件，完整回归 31/31 GREEN。
- 新增 `2026-11-28-r8` 快照。

## 2.0.0 · 2026-11-27

- 中文正式名改为“蚁巢”，英文正式名改为 `AntNest Memory`，GitHub 仓库迁移到 `antnest-memory`。
- 根目录正式入口改为 `Install-AntNest.cmd` 与 `Uninstall-AntNest.cmd`，年轮及更早入口归档到 `compat/legacy-launchers/`。
- 安装器脚本改为 `Install-AntNest.ps1` 与 `Uninstall-AntNest.ps1`，发布包改为 `antnest-memory-v2.0.0.zip`。
- 品牌主标切换为用户指定的蚁巢几何图标，包含六边形腔室、琥珀橙断点和小蚂蚁，不包含可见文字。
- 同步更新当前 README、架构、安装、使用、参考、Wiki、服务说明、CI 与发布流程。
- 历史发布说明、旧快照与旧品牌资料保留原称谓用于审计，不改写历史事实。
- `neuro-brain`、`neuro_*`、`NeuroBrain`、`NeuroBrainWatchdog`、`NEURO_*`、数据库、端口和运行数据路径保持不变。
- 新增 `2026-11-27-r7` 快照。

## 1.2.4 · 2026-11-27

- 重新生成无文字树木年轮商标的发布快照。
- 修正 SVG 换行归一化后旧快照哈希不一致的问题。
- 商标视觉与 v1.2.3 相同，不修改系统功能或数据。

## 1.2.3 · 2026-11-27

- 商标改为无文字的黑白极简树木年轮线稿。
- 使用 9 层自然不规则同心年轮路径，保留纯黑纯白、无渐变、无阴影的视觉风格。
- GitHub 社交预览同步改为纯图形，不包含可见文字。

## 1.2.2 · 2026-11-27

- 商标保持白底、纯黑、极简线条、双层圆环和无渐变风格不变。
- 商标主体由线稿大脑替换为中文“年轮”，并转为 SVG 路径，避免终端缺字体导致变形。
- 同步更新 1024×1024 PNG、GitHub 社交预览、品牌规范和使用说明。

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
