@echo off
setlocal
rem 已归档的旧品牌安装入口：仅用于兼容旧脚本。
call "%~dp0Install-NeuroBrain.cmd" %*
exit /b %errorlevel%
