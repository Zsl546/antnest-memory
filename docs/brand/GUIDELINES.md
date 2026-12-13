# 蚁巢品牌规范

## 正式名称

- 中文正式名：**蚁巢**
- 英文正式名：`AntNest Memory`
- GitHub 仓库名：`antnest-memory`

中文名只使用“蚁巢”两个字，不在品牌名后追加“记忆”“系统”“大脑”等后缀。英文名固定为 `AntNest Memory`。

## 视觉标识

品牌图形使用无文字的蚁巢几何标记：深炭灰背景上由五个暖象牙白六边形腔室连成巢体，以四个琥珀橙断点表示连接节点，并在右上开口外侧放置一只极简小蚂蚁。图形表达“多源信息归入同一巢体、各层分工协作、记忆持续沉积”的产品含义。

- 主标识：[`antnest-mark.svg`](antnest-mark.svg)
- 1024×1024 PNG：[`antnest-mark-1024.png`](antnest-mark-1024.png)
- GitHub 社交预览：[`antnest-github-social-preview.png`](antnest-github-social-preview.png)
- 视觉资产说明：[`README.md`](README.md)

核心色为深炭灰 `#23252A`、暖象牙白 `#FFF4D6` 与琥珀橙 `#F28A32`。该图形是当前品牌标记，尚未进行商标显著性检索或正式注册。

## 组件名称

| 对象 | 统一名称 |
|---|---|
| 总控中枢 | 总脑 |
| 环境脑 | 环境脑 |
| 功能脑 | 功能脑 |
| 项目知识库脑 | 项目脑 |
| 主数据库 | 主数据库 |

组件名称独立使用，不与品牌名拼接。

## 技术标识兼容规则

以下标识属于运行协议或持久化契约，继续保持不变：

- Python 包与目录：`orchestrator`
- MCP 服务名：`neuro-brain`
- MCP 工具名：`neuro_remember`、`neuro_recall` 等 `neuro_*`
- 核心类名：`NeuroBrain`、`NeuroOrchestrator` 等既有实现名
- Windows 人工恢复任务：`NeuroBrainWatchdog`（默认禁用）
- 默认安装目录：`%LOCALAPPDATA%\NeuroBrain`
- 环境变量：`NEURO_*`
- 数据库表、端口和数据路径

这些名称不是产品品牌，而是兼容层。品牌统一不得重命名它们，否则会破坏已有安装、配置、数据库引用和自动化。

## 文档与历史规则

- 当前入口文档、安装器、发布说明和用户界面统一使用“蚁巢”。
- 英文界面、发布包和 GitHub 仓库使用 `AntNest Memory`。
- 历史发布记录可以保留当时的旧品牌称谓，用于审计，不得据此判断当前名称。
- 技术说明可以写“蚁巢（工程标识 `neuro-brain`）”。
