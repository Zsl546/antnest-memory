@echo off
setlocal
rem 年轮 Windows 卸载入口；默认保留数据，卸载逻辑沿用兼容脚本。
call "%~dp0Uninstall-NeuroBrain.cmd" %*
exit /b %errorlevel%
