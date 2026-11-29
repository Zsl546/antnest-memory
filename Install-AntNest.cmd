@echo off
rem 注释版本：2026-11-29-v2
rem 语言与运行环境：Windows Batch（cmd.exe），优先调用 pwsh，缺失时回退 Windows PowerShell。
rem 命名格式：批处理环境变量使用大写下划线，外部脚本和参数保留原标识符。
rem 文件目的：作为蚁巢 Windows 一键安装的稳定入口，并把所有参数原样交给安装器。
rem 主要实现逻辑：选择 PowerShell 可执行文件 -> 调用 Install-AntNest.ps1 -> 保存退出码 -> 输出结果 -> 等待用户阅读。
rem 方案优势：批处理只承担启动和退出码转发，复杂安装逻辑留在可测试的 PowerShell 中，兼顾双击体验和可维护性。
setlocal
rem 蚁巢 Windows 正式安装入口：选择可用的 PowerShell 后调用现行安装器。
where pwsh.exe >nul 2>nul
if %errorlevel%==0 (
  set "PS_EXE=pwsh.exe"
) else (
  set "PS_EXE=powershell.exe"
)
"%PS_EXE%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\scripts\Install-AntNest.ps1" %*
set "EXIT_CODE=%errorlevel%"
echo.
if "%EXIT_CODE%"=="0" (
  echo AntNest Memory installation completed. Review the messages above.
) else (
  echo AntNest Memory installation failed with exit code %EXIT_CODE%.
)
pause
exit /b %EXIT_CODE%
