@echo off
setlocal
rem 已归档的年轮卸载入口：仅转发到蚁巢现行入口，便于旧自动化临时迁移。
call "%~dp0..\..\Uninstall-AntNest.cmd" %*
exit /b %errorlevel%
