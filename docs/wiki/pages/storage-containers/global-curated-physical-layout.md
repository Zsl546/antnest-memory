---
title: 全局精选层物理落点
topic: storage-containers
entity_type: 组件
aliases: [全局精选目录, 全局精选层落点, 全局精选目录落点]
sources: [raw/存储容器分类与内容详解.md]
schema_version: v2
---
# 全局精选层物理落点

## 摘要
全局精选层在第 ⑦ 类容器中有两处目录落点：项目库下的 _全局精选/ 是只读回灌源，根下的 全局精选/ 是 _safe_name 剥离下划线后的落点。它长期复用，默认跳过 TTL（生存时间）淘汰。

## 定义
物理落点指精选节点在 data/knowledge-base/ 目录树中的实际存放位置，而非其晋升机制（见 [[global-curated-layer]]）。_全局精选/ 挂在 NeuroBrain项目库 之下并标注为只读回灌源；根层另有 全局精选/，由 _safe_name 剥离前导下划线后生成，是同一逻辑层的另一处落点。

## 关键论点
- _全局精选/ 与 全局精选/ 并存：前者带下划线、位于项目库内，后者剥离下划线、位于根目录。
- 全局精选层是只读回灌源：检索时可被复用，不参与项目库的写入。
- 长期复用节点默认豁免 TTL：与摘要节点一同跳过 90 天压缩与 120 天删除处置。
- 目录树共 6 处结构，全局精选层是独立于项目三个子文件夹的一支。
- 该落点属本地降级实现；真实云端资料库尚未连接，space_id 仍为占位值。
- 它与 ① 中的精选相关表分工：表存结构化状态，文件本体在 ⑦。

## 证据 / 来源
- 出自 [[knowledge-base-resident-container]] 目录树；原文见 raw/存储容器分类与内容详解.md §⑦ 知识库常驻层·真实目录树
- 出自 [[global-curated-layer]] 只读回灌定位；原文见 raw/存储容器分类与内容详解.md §⑦ 知识库常驻层·装什么
- 出自 [[ttl-lifecycle-state-machine]] TTL 豁免；原文见 raw/存储容器分类与内容详解.md §⑦ 知识库常驻层·新增知识库独立管理者
- 出自 [[sqlite-main-database]] 表与文件分工；原文见 raw/存储容器分类与内容详解.md §总览：7 大类存储容器
- 出自 [[storage-containers-overview]] 常驻容器定义；原文见 raw/存储容器分类与内容详解.md §⑦ 知识库常驻层·怎么实现

## 关联
- 基础：[[storage-containers-overview]], [[knowledge-base-resident-container]]
- 对比：[[project-folder-isolation]], [[sqlite-main-database]], [[environment-brain-databases]]
- 应用：[[outbox-retry-queue]], [[global-curated-layer]], [[ttl-lifecycle-state-machine]]
