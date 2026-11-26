# 知枢记忆品牌规范

## 正式名称

- 中文全称：**知枢记忆**
- 中文简称：**知枢**
- 英文名称：`ZhiShu Memory`
- 宣传语：**让记忆在本机生长，让判断跨项目延续。**

首次出现建议写作“知枢记忆（ZhiShu Memory）”，后续统一使用“知枢记忆”或“知枢”。

## 视觉标识

品牌标记名为“黑白脑枢”，以连续单线构成左右大脑半球，中央小圆点代表总脑与裁决枢轴。

- 主标识：[`docs/brand/zhishu-mark.svg`](docs/brand/zhishu-mark.svg)
- 1024×1024 PNG：[`docs/brand/zhishu-mark-1024.png`](docs/brand/zhishu-mark-1024.png)
- GitHub 社交预览：[`docs/brand/zhishu-github-social-preview.png`](docs/brand/zhishu-github-social-preview.png)
- 完整使用规范：[`docs/brand/README.md`](docs/brand/README.md)

主色只使用黑色 `#0A0A0A` 与白色 `#FFFFFF`。该图形是当前品牌标记，尚未进行商标显著性检索或正式注册。

## 产品结构名称

| 对象 | 统一名称 |
|---|---|
| 整体系统 | 知枢记忆 |
| 总控中枢 | 知枢总脑 |
| 环境脑 | 知枢环境脑 |
| 功能脑 | 知枢功能脑 |
| 项目知识库脑 | 知枢项目脑 |
| 主数据库 | 知枢记忆主库 |

## 技术标识兼容规则

以下标识属于运行协议或持久化契约，继续保持不变：

- Python 包与目录：`orchestrator`
- MCP 服务名：`neuro-brain`
- MCP 工具名：`neuro_remember`、`neuro_recall` 等 `neuro_*`
- 核心类名：`NeuroBrain`、`NeuroOrchestrator` 等既有实现名
- Windows 计划任务：`NeuroBrainWatchdog`
- 默认安装目录：`%LOCALAPPDATA%\NeuroBrain`
- 环境变量：`NEURO_*`
- 数据库表、端口和数据路径

这些名称不是产品品牌，而是兼容层。不要在品牌统一时重命名，否则会破坏已有安装、配置、数据库引用和自动化。

## 文档规则

- 当前入口文档、安装器、发布说明和用户界面使用“知枢记忆”。
- 历史验证报告可以保留当时的“Neuro-Brain”或“神经元大脑”称谓，但不得据此判断当前产品名称。
- 技术说明可以写“知枢记忆（工程标识 `neuro-brain`）”。
