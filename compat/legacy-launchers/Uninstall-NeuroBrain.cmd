@echo off
rem 注释版本：2026-11-29-v2
rem 语言与运行环境：Windows Batch（cmd.exe）。
rem 命名格式：旧文件名和环境变量保持原样，以维持兼容。
rem 文件目的：把已归档的 NeuroBrain 卸载命令转发到蚁巢正式入口。
rem 主要实现逻辑：单跳调用仓库根目录 Uninstall-AntNest.cmd，并传递全部参数。
rem 方案优势：旧调用保持可用，同时卸载策略仍由唯一正式实现控制。
setlocal
rem 已归档的工程标识卸载入口：转发到当前正式入口。
call "%~dp0..\..\Uninstall-AntNest.cmd" %*
exit /b %errorlevel%
