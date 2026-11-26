@echo off
setlocal
rem 已归档的工程标识卸载入口：转发到当前正式入口。
call "%~dp0..\..\Uninstall-TreeRing.cmd" %*
exit /b %errorlevel%
