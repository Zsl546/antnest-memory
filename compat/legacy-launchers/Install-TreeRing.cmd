@echo off
rem 注释版本：2026-11-29-v2
rem 语言与运行环境：Windows Batch（cmd.exe）。
rem 命名格式：旧文件名保持原样，正式入口使用 AntNest 命名。
rem 文件目的：兼容年轮时期的安装入口名称。
rem 主要实现逻辑：单跳调用仓库根目录 Install-AntNest.cmd。
rem 方案优势：迁移不破坏旧快捷方式，同时不保留重复安装代码。
setlocal
rem 已归档的年轮安装入口：仅转发到蚁巢现行入口，便于旧自动化临时迁移。
call "%~dp0..\..\Install-AntNest.cmd" %*
exit /b %errorlevel%
