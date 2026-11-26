@echo off
setlocal
rem 已归档的旧品牌卸载入口：仅用于兼容旧脚本。
call "%~dp0Uninstall-NeuroBrain.cmd" %*
exit /b %errorlevel%
