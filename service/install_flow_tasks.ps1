# --- 蚁巢 PowerShell 源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，使用系统内置命令与 .NET 基础类型。
# 命名格式：函数使用 Verb-Noun；参数和局部变量使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：组织 install_flow_tasks.ps1 的 PowerShell 实现
# 主要实现逻辑：按 PowerShell 管道和 AST/文件 API 顺序执行；函数前的说明解释局部输入、输出与副作用。
# 方案优势：参数化 PowerShell 脚本可直接调用系统 API，同时保留类型校验和结构化错误处理；
# 相比外部拼装命令字符串，显式参数和原生命令更容易审计、排错和跨 PowerShell 版本验证。
$ErrorActionPreference = "Stop"

# 兼容旧安装入口：历史上此脚本注册 outbox、maintenance、scheduler 三个开机/定时任务。
# 新架构把这些动作统一交给 Codex 会话监督器，因此这里只执行迁移清理，不再恢复自动触发器。
$legacyTasks = @(
    "NeuroBrainOutbox",
    "NeuroBrainMaintenance",
    "NeuroBrainScheduler"
)
foreach ($taskName in $legacyTasks) {
    Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "REMOVED AUTO TASK $taskName"
}

# 保留 watchdog 的禁用恢复定义并创建租约目录；真正运行时启动由 MCP 桥接触发。
& (Join-Path $PSScriptRoot "install_service.ps1")
