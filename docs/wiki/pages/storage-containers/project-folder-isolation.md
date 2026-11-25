---
title: 项目文件夹隔离
topic: storage-containers
entity_type: 机制
aliases: [项目隔离, targets 隔离, 目录即隔离边界, project_folder]
sources: [raw/存储容器分类与内容详解.md, raw/神经元大脑B版-现有功能完整讲解.md]
schema_version: v2
---
# 项目文件夹隔离

## 摘要
第 ⑦ 类容器以"目录即隔离边界"实现项目隔离：每个项目一个文件夹，检索用 targets=[slug] 指定遍历目录。实测 search(targets=[项目A]) 命中 1、[其它项目] 零命中，隔离成立。

## 定义
项目隔离是 ⑦ 类容器的约束，而非独立文件容器。kb_container.project_folder(slug) 建立项目目录；library_bridge 的 search(query, targets) 只遍历 targets 指定的项目目录，故 targets 本身就是隔离边界。目录层级为根 folder → 项目 folder → 原始剪藏 / 提炼摘要 / 溯源清单三个子 folder，旁挂全局精选层。

## 关键论点
- 项目与文件夹一一对应，节点落在项目目录内，跨项目检索需显式给出多个 targets。
- 实测：search(targets=[项目A]) 命中 1，targets=[其它项目] 零命中，隔离成立。
- 扁平落点 api-microsaas-chrome/ 与层级副本指向同一节点。
- 重复执行 init_kb_containers 幂等，不产生重复节点；新进程数据仍在。
- 常驻路径由 kb_container.py 注入，未改 library_bridge 默认值以兼容 /tmp 测试。
- 全局精选层默认跳过 TTL（生存时间）淘汰，作为只读回灌源跨项目复用。
- 隔离只覆盖文件侧；主库 kb_staging / kb_provenance 以 project 区分项目。

## 证据 / 来源
- 出自 [[knowledge-base-resident-container]]；原文见 raw/存储容器分类与内容详解.md §⑦ 知识库常驻层·真实目录树
- 出自 [[global-curated-physical-layout]]；原文见 raw/存储容器分类与内容详解.md §⑦ 知识库常驻层·新增知识库独立管理者
- 出自 [[sqlite-main-database]]；原文见 raw/存储容器分类与内容详解.md §① 中枢主库·9 张表
- 出自 [[storage-containers-overview]]；原文见 raw/存储容器分类与内容详解.md §总览：7 大类存储容器
- 出自 [[environment-brain-databases]]；原文见 raw/神经元大脑B版-现有功能完整讲解.md §5.1 总大脑与五环境

## 关联
- 基础：[[storage-containers-overview]], [[knowledge-base-resident-container]]
- 对比：[[environment-brain-databases]], [[sqlite-main-database]], [[global-curated-physical-layout]]
- 应用：[[outbox-retry-queue]]
