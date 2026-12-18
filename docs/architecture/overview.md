<p align="center">
  <img src="../brand/antnest-mark.svg" width="164" alt="蚁巢品牌标识">
</p>

# 蚁巢

**蚁巢（AntNest Memory）** 把 **Hindsight + Obsidian + lore + lore-kb + MemOS** 五工具统一编排，解决多记忆系统并联时的**功能重叠**与**噪音污染**。
核心是一个 `Neuro-Orchestrator` 中枢：Codex 只面对一个记忆入口，去重/门控/降噪/分层/融合全部在内部完成。

> 对外名称统一为“蚁巢”；`neuro-brain`、`NeuroBrain` 等工程标识保持兼容，用于既有数据库、端口、计划任务和 MCP 配置。

> ✅ **无 LLM Key 即可完整运行**——门控、去重、衰减、融合、永久存储、Obsidian 投影全部不依赖 LLM。

## 全量落地结构快照

![蚁巢六层结构与真实链路](diagrams/six-layer-structure-2026-12-18.png)

该图是 2026-12-18 19:20 的静态快照，展示 Codex 会话租约与监督器生命周期、Cortex 双循环、环境/功能/项目脑、Guardian 加固层、五引擎、离线嵌入服务、Docker 持久卷与只读可视化链路。图中的数量、健康状态和节点结果会随运行变化，实时状态以 `neuro_status` 与 `neuro_guard_status` 为准；可编辑源文件为 [结构分层图 HTML](diagrams/six-layer-structure.html)。

---

## 一键开始

```bash
cd /workspace/neuro-brain
bash setup.sh                 # 本地核心（无 Key，约 10 秒）
.venv/bin/python demo/demo.py # 看降噪闭环演示
```

接入 Codex：把 `config/codex-config.generated.toml` 里的 `[mcp_servers.neuro-brain]` 段落合并进 `~/.codex/config.toml`，重启 Codex 即可用自然语言调用 `neuro_remember / neuro_recall / neuro_correct / neuro_status`。

> **给 Codex 的提示词**：[`Agent 规则`](../reference/agent-policy.md) 可放到项目根目录或作为 `~/.codex/AGENTS.md` 使用。当前入口包含 11 个工具、检索纪律与安全约束。

如需启用引擎（有 Key/订阅后）：
```bash
cp docker/.env.example docker/.env   # 填 LLM_API_KEY
bash setup.sh --with-engines          # 拉起 Hindsight
```

---

## 三个核心问题，这样解决

**① 功能重叠** → 五工具按大脑分区严格分工，一条记忆按类型只投给需要的少数引擎，绝不广播。详见 [架构设计](design.md)。

**② 噪音污染** → 六道防线：写入门控 → 语义去重 → 分层路由 → 冲突消解（supersede 审计链）→ 陈旧衰减 → RRF 检索融合。

**③ lore / lore-kb 硬冲突** → 两者命令名与包名完全相同，通过 Docker 容器 / 独立 venv 物理隔离，永不共存于同一 Python 环境。

---

## 常用 CLI

```bash
.venv/bin/neuro remember "内容"       # 写（自动门控+去重+分层）
.venv/bin/neuro recall "查询"         # 读（融合+衰减+去噪）
.venv/bin/neuro correct <id> "新内容" # 纠错（保留审计链）
.venv/bin/neuro maintain              # 衰减归档
.venv/bin/neuro snapshot              # 投影到 Obsidian
.venv/bin/neuro status                # 状态
```

---

## 目录

- [`../reference/agent-policy.md`](../reference/agent-policy.md) — 给 Codex 的提示词与防噪音纪律
- [`implementation-principles.md`](implementation-principles.md) — 实现原理详解
- [`design.md`](design.md) — 架构与降噪机制总览
- `orchestrator/` — 中枢源代码
- `config/` — Codex MCP 配置模板
- `docker/` — 五工具隔离部署 Compose
- `obsidian-vault/` — Obsidian 知识库（只读投影）
- `demo/` — 降噪闭环演示
- `setup.sh` — 一键安装
