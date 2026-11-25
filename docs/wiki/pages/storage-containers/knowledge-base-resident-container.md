---
title: 知识库常驻容器
topic: storage-containers
entity_type: 组件
aliases: [知识库常驻层, 第七类容器, 知识库文件侧落点, data/knowledge-base]
sources: [raw/存储容器分类与内容详解.md]
schema_version: v2
---
# 知识库常驻容器

## 摘要
第 ⑦ 类容器 data/knowledge-base/ 是项目知识库的文件侧物理落点，以 .node.json 节点按项目隔离常驻。它 2026-11-22 从 /tmp 临时目录改为项目内常驻，与 ① 的扩展表配合构成完整知识库。

## 定义
常驻根目录为 data/knowledge-base/，可用 NEURO_LIBRARY_ROOT 覆盖。kb_container.py 以 ensure_kb_root()、project_folder(slug)、init_kb_containers(projects_cfg) 建根、建项目目录并幂等初始化。每个 .node.json 即一个节点（剪藏/文档的元数据与正文），node_id = n_ + 内容 SHA-256 前 12 位，是稳定幂等键。

## 关键论点
- 目录树含 6 处结构：项目库根、项目文件夹、原始剪藏 / 提炼摘要 / 溯源清单三个子文件夹、全局精选层。
- 节点由 clip / upload 生成，search 按 targets 遍历目录。
- 种子节点 n_3165209240c4.node.json 在「原始剪藏」与扁平检索落点各有一份副本。
- 种子节点记 is_seed=true、full_text_fetched=false，是占位元数据而非联网全文。
- 9/9 自验证通过：根目录在项目内、6 目录齐全、项目隔离成立、init 幂等、数据持久。
- 旧版 root 指向 /tmp 且 folder_node_id 为「待建」，不算常驻；本次已落地项目内。
- 新增 kb_manager.py 独立管理节点生命周期，不改现有模块。

## 证据 / 来源
- 出自 [[storage-containers-overview]]；原文见 raw/存储容器分类与内容详解.md §⑦ 知识库常驻层·装什么
- 出自 [[project-folder-isolation]]；原文见 raw/存储容器分类与内容详解.md §⑦ 知识库常驻层·真实目录树
- 出自 [[global-curated-physical-layout]]；原文见 raw/存储容器分类与内容详解.md §⑦ 知识库常驻层·真实目录树
- 出自 [[distill]]；原文见 raw/存储容器分类与内容详解.md §⑦ 知识库常驻层·新增知识库独立管理者
- 出自 [[sqlite-main-database]]；原文见 raw/存储容器分类与内容详解.md §总览：7 大类存储容器

## 关联
- 基础：[[storage-containers-overview]]
- 对比：[[sqlite-main-database]], [[environment-brain-databases]], [[global-curated-physical-layout]]
- 应用：[[project-folder-isolation]], [[outbox-retry-queue]]
