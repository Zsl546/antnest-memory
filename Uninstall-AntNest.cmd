@echo off
rem 注释版本：2026-11-29-v2
rem 语言与运行环境：Windows Batch（cmd.exe），优先调用 pwsh，缺失时回退 Windows PowerShell。
rem 命名格式：批处理环境变量使用大写下划线，外部脚本和参数保留原标识符。
rem 文件目的：作为蚁巢 Windows 卸载稳定入口，并转交数据保留/清除相关参数。
rem 主要实现逻辑：选择 PowerShell -> 调用 Uninstall-AntNest.ps1 -> 保存退出码 -> 暂停显示结果。
rem 方案优势：把高危卸载逻辑隔离在 PowerShell 中，批处理不解析业务参数，减少重复实现和误删风险。
setlocal
rem 蚁巢 Windows 正式卸载入口：默认保留数据，实际逻辑由卸载器负责。
where pwsh.exe >nul 2>nul
if %errorlevel%==0 (
  set "PS_EXE=pwsh.exe"
) else (
  set "PS_EXE=powershell.exe"
)
"%PS_EXE%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\scripts\Uninstall-AntNest.ps1" %*
set "EXIT_CODE=%errorlevel%"
echo.
pause
exit /b %EXIT_CODE%
