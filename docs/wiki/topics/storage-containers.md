<!-- 本文件由 build_index.py 自动生成，请勿手动编辑 -->
# 存储容器

共 7 页。

## 组件
- [[sqlite-main-database]] SQLite 中枢主库 — ~/.neuro-brain/memory.db 是权威数据源（source of truth），记忆先落这里再投外部引擎。它由 store.py 的 MemoryStore 以 sqlite3 管理，开启 WAL（预写日志），用 9 张表承载记忆、审计、队列与生命周期。
- [[outbox-retry-queue]] outbox 重试队列 — outbox 是 ① 中枢主库内承载投递失败重试的表，也是补丁模块 outbox.py 的名字。它把引擎写入失败的条目暂存，按指数退避重放，修补失败即永久丢失的 P0（最高优先级）隐患。
- [[global-curated-physical-layout]] 全局精选层物理落点 — 全局精选层在第 ⑦ 类容器中有两处目录落点：项目库下的 _全局精选/ 是只读回灌源，根下的 全局精选/ 是 _safe_name 剥离下划线后的落点。它长期复用，默认跳过 TTL（生存时间）淘汰。
- [[environment-brain-databases]] 环境大脑独立库 — 第 ② 类是五个环境大脑各自的 SQLite（结构化查询语言数据库）独立库，落在 ~/.neuro-brain/envs/<env>.db。总大脑 Cortex（皮层）只审核、不持有环境库句柄，隔离命门可观测。
- [[knowledge-base-resident-container]] 知识库常驻容器 — 第 ⑦ 类容器 data/knowledge-base/ 是项目知识库的文件侧物理落点，以 .node.json 节点按项目隔离常驻。它 2026-11-22 从 /tmp 临时目录改为项目内常驻，与 ① 的扩展表配合构成完整知识库。

## 架构
- [[storage-containers-overview]] 七类存储容器总览 — 神经元大脑把数据分为 7 类物理常驻容器：中枢主库、多环境库、巩固层、图谱层、调度层、文件投影层、知识库常驻层。① 是唯一权威源，扩展表在 ①、文件本体在 ⑦。

## 机制
- [[project-folder-isolation]] 项目文件夹隔离 — 第 ⑦ 类容器以"目录即隔离边界"实现项目隔离：每个项目一个文件夹，检索用 targets=[slug] 指定遍历目录。实测 search(targets=[项目A]) 命中 1、[其它项目] 零命中，隔离成立。
