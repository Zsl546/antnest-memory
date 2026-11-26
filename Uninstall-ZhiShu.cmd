@echo off
setlocal
call "%~dp0Uninstall-NeuroBrain.cmd" %*
exit /b %errorlevel%
