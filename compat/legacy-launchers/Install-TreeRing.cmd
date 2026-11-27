@echo off
setlocal
rem 已归档的年轮安装入口：仅转发到蚁巢现行入口，便于旧自动化临时迁移。
call "%~dp0..\..\Install-AntNest.cmd" %*
exit /b %errorlevel%
