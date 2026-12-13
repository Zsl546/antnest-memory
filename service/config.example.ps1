# --- 蚁巢 PowerShell 源码说明 ---
# 注释版本：2026-11-29-v2
# 语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，使用系统内置命令与 .NET 基础类型。
# 命名格式：函数使用 Verb-Noun；参数和局部变量使用 PascalCase；常量使用 UPPER_SNAKE_CASE。
# 文件目的：语言与运行环境：Windows PowerShell 5.1 / PowerShell 7，使用系统内置命令与 .NET 基础类型。
# 主要实现逻辑：按 PowerShell 管道和 AST/文件 API 顺序执行；函数前的说明解释局部输入、输出与副作用。
# 方案优势：参数化 PowerShell 脚本可直接调用系统 API，同时保留类型校验和结构化错误处理；
# 相比外部拼装命令字符串，显式参数和原生命令更容易审计、排错和跨 PowerShell 版本验证。
$NB = @{
    ProjectRoot  = (Join-Path (Split-Path -Parent $PSScriptRoot) 'app')
    ServiceRoot  = $PSScriptRoot
    # native 使用本机虚拟环境；docker 使用 ComposeProject/ComposeFile 指定的容器编排。
    ServiceMode  = 'native'
    ComposeProject = 'docker'
    ComposeFile  = (Join-Path (Split-Path -Parent $PSScriptRoot) 'app\docker\docker-compose.full.yml')
    DockerDesktop = 'C:\Program Files\Docker\Docker\Docker Desktop.exe'
    JavaHome     = 'C:\Program Files\Microsoft\jdk-21.0.13.102-hotspot'
    Neo4jDir     = (Join-Path (Split-Path -Parent $PSScriptRoot) 'tools\neo4j')
    QdrantDir    = (Join-Path (Split-Path -Parent $PSScriptRoot) 'tools\qdrant')
    TaskName     = 'NeuroBrainWatchdog'
    TaskNames    = @(
        'NeuroBrainWatchdog',
        'NeuroBrainMaintenance',
        'NeuroBrainOutbox',
        'NeuroBrainScheduler'
    )
    LeaseRoot    = (Join-Path $PSScriptRoot 'leases')
    Neo4jPassword = $env:NEURO_NEO4J_PASSWORD
    LoreApiKey    = $env:NEURO_LORE_API_KEY
}
