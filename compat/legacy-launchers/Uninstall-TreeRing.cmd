@echo off
rem 注释版本：2026-11-29-v2
rem 语言与运行环境：Windows Batch（cmd.exe）。
rem 命名格式：旧文件名保持原样，正式入口使用 AntNest 命名。
rem 文件目的：兼容年轮时期的卸载入口名称。
rem 主要实现逻辑：单跳调用仓库根目录 Uninstall-AntNest.cmd。
rem 方案优势：旧脚本可继续工作，同时卸载安全规则只需维护一份。
setlocal
rem 已归档的年轮卸载入口：仅转发到蚁巢现行入口，便于旧自动化临时迁移。
call "%~dp0..\..\Uninstall-AntNest.cmd" %*
exit /b %errorlevel%
