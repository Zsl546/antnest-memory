@echo off
setlocal
rem 年轮 Windows 一键安装入口；实际安装逻辑沿用兼容脚本。
call "%~dp0Install-NeuroBrain.cmd" %*
exit /b %errorlevel%
