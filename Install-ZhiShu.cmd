@echo off
setlocal
call "%~dp0Install-NeuroBrain.cmd" %*
exit /b %errorlevel%
