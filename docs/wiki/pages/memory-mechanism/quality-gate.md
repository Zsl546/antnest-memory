---
title: 写入门控 QualityGate
topic: memory-mechanism
entity_type: 机制
aliases: [写入门控, QualityGate, 门控, 质量闸门]
sources: [raw/PRINCIPLES.md, raw/神经元大脑B版-现有功能完整讲解.md]
schema_version: v2
---
# 写入门控 QualityGate

## 摘要
写入门控是记忆进入系统的第一道关，用四道串联检查拦截闲聊、裸链接与乱码。过关后计算 0~1 质量分，供后续重要性排序使用。

## 定义
写入门控（QualityGate）指 `gate.py` 在 `NeuroBrain.remember()` 入口对候选文本执行的准入检查。四关依次为长度、噪音模式、信息密度、停用词占比；任一关不通过即短路拒收，不进入去重与落库。质量分（quality score）是过关后的附加评分，并非准入条件本身。

## 关键论点
- 四关串联、短路拒收：长度 <8、命中噪音正则、信息密度 <0.18、停用词占比 >0.55 均拒收。
- 噪音模式拦裸 URL、纯符号、寒暄词与 JSON 残留。
- 信息密度 = 唯一字符数 / 总字符数，"哈哈哈哈"类低信息文本被拦。
- 质量分 = 0.5×信息密度 + 0.3×min(长度/60,1) + 0.2×结构信号。
- 结构信号取数字与逗号密集度，倾向保留具体事实而非空话。
- 示例："好的"长度不足被拒；"偏好函数式编程"过四关，得分约 0.68。
- 阈值集中于 config.py::GateConfig，便于统一调参。

## 证据 / 来源
- 出自 [[semantic-dedup]] 前置关系；原文见 raw/PRINCIPLES.md §第 1 层：写入门控（QualityGate）—— 拦住垃圾
- 出自门控四关与质量分；原文见 raw/神经元大脑B版-现有功能完整讲解.md §4.2 第 1 层：写入门控（QualityGate）—— 拦住垃圾
- 出自降噪阈值真实值；原文见 raw/神经元大脑B版-现有功能完整讲解.md §8.1 降噪阈值真实值（出处：config.py）

## 关联
- 基础：无（写入链路第一道关）
- 对比：[[token-budget-gate]]（出口裁剪 vs 入口准入）
- 应用：[[semantic-dedup]], [[engine-router]], [[supersede]], [[temporal-decay]], [[rrf-fusion]], [[snapshot-to-vault]]
