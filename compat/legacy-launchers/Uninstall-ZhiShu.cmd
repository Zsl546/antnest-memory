@echo off
rem 注释版本：2026-11-29-v2
rem 语言与运行环境：Windows Batch（cmd.exe）。
rem 命名格式：旧文件名保持原样，正式入口使用 AntNest 命名。
rem 文件目的：兼容知枢时期的卸载入口名称。
rem 主要实现逻辑：单跳调用仓库根目录 Uninstall-AntNest.cmd。
rem 方案优势：避免旧入口继续引用多级别名，降低后续清理时断链的风险。
setlocal
rem 已归档的知枢卸载入口：直接转发到蚁巢现行入口，避免多级失效引用。
call "%~dp0..\..\Uninstall-AntNest.cmd" %*
exit /b %errorlevel%
