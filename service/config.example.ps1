# 安装器会在 service\config.ps1 生成实际配置；本文件只展示字段。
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
    Neo4jPassword = $env:NEURO_NEO4J_PASSWORD
    LoreApiKey    = $env:NEURO_LORE_API_KEY
}
