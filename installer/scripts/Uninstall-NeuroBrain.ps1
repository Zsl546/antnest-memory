#Requires -Version 5.1
[CmdletBinding()]
param(
    [string]$InstallRoot = (Join-Path $env:LOCALAPPDATA 'NeuroBrain'),
    [switch]$PurgeInstallRoot
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$InstallRoot = [System.IO.Path]::GetFullPath($InstallRoot)
$ServiceRoot = Join-Path $InstallRoot 'service'
$StateFile = Join-Path $InstallRoot 'install-state.json'

if ($PurgeInstallRoot) {
    if (-not (Test-Path -LiteralPath $StateFile -PathType Leaf)) {
        throw '拒绝清除：install-state.json 不存在，无法证明该目录由本安装器创建。'
    }
    if ($InstallRoot -in @([System.IO.Path]::GetPathRoot($InstallRoot), $env:USERPROFILE, $env:LOCALAPPDATA)) {
        throw "拒绝清除过宽路径：$InstallRoot"
    }
}

if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)) {
    $arguments = @(
        '-NoProfile','-ExecutionPolicy','Bypass','-File',('"' + $PSCommandPath + '"'),
        '-InstallRoot',('"' + $InstallRoot + '"')
    )
    if ($PurgeInstallRoot) { $arguments += '-PurgeInstallRoot' }
    Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList ($arguments -join ' ')
    exit 0
}

$uninstallScript = Join-Path $ServiceRoot 'uninstall_service.ps1'
if (Test-Path -LiteralPath $uninstallScript) {
    & 'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe' `
        -NoProfile -ExecutionPolicy Bypass -File $uninstallScript
}

$pidRoot = Join-Path $ServiceRoot 'pids'
if (Test-Path -LiteralPath $pidRoot) {
    Get-ChildItem -LiteralPath $pidRoot -Filter '*.pid' -File | ForEach-Object {
        $text = (Get-Content -LiteralPath $_.FullName -Raw).Trim()
        $procId = 0
        if ([int]::TryParse($text, [ref]$procId)) {
            $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
            if ($proc) { Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue }
        }
    }
}

if ($PurgeInstallRoot) {
    $resolved = [System.IO.Path]::GetFullPath($InstallRoot)
    $allowedParent = [System.IO.Path]::GetFullPath((Join-Path $env:LOCALAPPDATA 'NeuroBrain'))
    if ($resolved -ne $allowedParent) {
        throw "为安全起见，-PurgeInstallRoot 默认只允许清理默认目录：$allowedParent"
    }
    Remove-Item -LiteralPath $resolved -Recurse -Force
    Write-Host "已清除安装目录：$resolved"
} else {
    Write-Host '已移除计划任务并停止服务；数据目录保留。'
    Write-Host "如需彻底删除，请显式使用 -PurgeInstallRoot（仅默认安装目录允许）。"
}
