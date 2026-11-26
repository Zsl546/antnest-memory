# 知识底座（Wiki）编译报告

> 编译日期：2026-11-22 · 工具：wiki-creator v1.2.0（Karpathy 原生 LLM Wiki 范式）
> 根目录：`/workspace/neuro-brain/.wiki-creator`（项目模式，与项目绑定）
> 状态：**首次完整编译成功，lint 全绿（15 项结构检查全空）**

---

## 一、这次做了什么

此前底座只有 init 骨架（SCHEMA 空主题清单、`page_count=0`），从未真正编译。本次把项目积累的权威知识文档编译成一个可查询、多级索引、零向量的 Wiki 知识库。

**按 wiki-creator 创建工作流 §4.1 执行**：
1. raw/ 纳入 11 份知识性文档（管家确认"知识文档为主"，排除 FINAL 交付报告与测试台账等过程性文档）；
2. 管家确认主题清单（6 主题领域分类），写入 SCHEMA 并把 schema_version 从 v1 递增到 v2；
3. `diff.py` → 11 份全新资料（首次编译）；
4. 6 个编译成员并行按主题建页（各自独立目录、互不冲突）；
5. `build_index.py` 生成两级索引 + 271 条反链；
6. `lint.py` 全库体检，15 项全绿。

---

## 二、主题与页面清单（6 主题 / 42 页）

| 主题 slug | 名称 | 页数 | 核心页面 |
|---|---|---|---|
| `architecture` | 架构总览 | 5 | system-overview、six-defense-lines、five-engine-roles、mcp-tools、permanent-memory |
| `memory-mechanism` | 记忆机制 | 8 | quality-gate、semantic-dedup、engine-router、supersede、temporal-decay、rrf-fusion、snapshot-to-vault、token-budget-gate |
| `brain-orchestration` | 多环境与总大脑 | 8 | five-environment-brains、cortex-dual-loop、responsibility-boundaries、output-writeback-contract、three-tier-adjudication、neuro-get-guidance、project-vector-brain-integration、rrf-decision-support |
| `knowledge-lifecycle` | 知识库与生命周期 | 8 | project-vector-knowledge-base、ttl-lifecycle-state-machine、ninety-day-archive-review、hundred-twenty-day-delete-candidate、distill、provenance-and-tombstone、contamination-defense、global-curated-layer |
| `storage-containers` | 存储容器 | 7 | storage-containers-overview、sqlite-main-database、knowledge-base-resident-container、environment-brain-databases、project-folder-isolation、global-curated-physical-layout、outbox-retry-queue |
| `cost-and-verification` | 降本与验证 | 6 | token-cost-reduction-overview、prefix-cache-stable-prompt、local-first-algorithms、judge-on-demand、full-stack-verification、cqrs-independent-verification |

**合计 42 页**，每页 < 1500 字、5 节结构齐全、每条关键论点带 `raw/<文件> §<章节>` 来源锚点。

---

## 三、raw 原始资料（11 份，唯一可信源）

ARCHITECTURE.md、PRINCIPLES.md、神经元大脑-融合统一完整文档.md、神经元大脑B版-现有功能完整讲解.md、存储容器分类与内容详解.md、架构设计文档.md、新增功能工作原理说明.md、落地清单-纯增量.md、项目向量库大脑接入总脑-架构设计.md、总大脑与codex职责边界-输出回写契约设计.md、项目级向量知识库与记忆生命周期设计.md。

---

## 四、lint 体检结果（全绿）

```json
{
  "page_count": 42, "indexed_page_count": 42, "topic_count": 6,
  "orphans": [], "dangling_links": [], "nonconforming_links": [],
  "missing_pages": [], "missing_cross_refs": [], "duplicate_slugs": {},
  "entity_type_orphans": [], "topic_orphans": [], "topic_missing": [],
  "schema_version_drift": [], "missing_source_section": [],
  "unsourced_pages": [], "oversized_topics": []
}
```

build_index 报告：42 页全部入索引、零 unindexed、6 主题齐全、271 条反链、零重复 slug、零非规范链接、11 raw 全部登记。

---

## 五、诚实边界与已知事项

1. **raw 内部表述冲突**：主力 raw《项目级向量知识库与记忆生命周期设计》成文较早，其中"90 天压缩时生成摘要"的表述与后续用户纠正的最终边界（精简提炼独立、90 天纯归档待审不产摘要）冲突。编译时**按最新正确边界成页**，来源锚点仍如实指向原文对应章节，未编造事实。raw 保持只读未改动。
2. **零向量范式**：本 Wiki 不用向量/语义检索，查询靠两级索引 + wikilink 多跳。语义相似度检索由项目本身的向量知识库（`data/knowledge-base/`）承担，两者职责不同。
3. **访问方式**：查询请走 `index.md → topics/<主题>.md → pages/<主题>/<slug>.md` 三步递进，入口永远是 index.md，不要盲扫目录。

---

## 六、编译报告（范式要求输出）

- **建了哪些主题**：6 个（架构总览 / 记忆机制 / 多环境与总大脑 / 知识库与生命周期 / 存储容器 / 降本与验证）。
- **建了哪些页**：42 页，见上表。
- **悬空链接**：0；缺页 0；重复 slug 0；缺来源 0。
- **建议补什么资料**：本轮纳入的 11 份以设计/原理为主；若后续想让知识底座覆盖"真实运行台账"，可另建主题纳入 FINAL 系列交付报告（需管家确认新增主题）。
