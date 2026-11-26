@echo off
setlocal
rem 已归档的工程标识安装入口：转发到当前正式入口，便于旧自动化临时迁移。
call "%~dp0..\..\Install-TreeRing.cmd" %*
exit /b %errorlevel%
