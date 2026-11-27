@echo off
setlocal
rem 已归档的知枢安装入口：直接转发到蚁巢现行入口，避免多级失效引用。
call "%~dp0..\..\Install-AntNest.cmd" %*
exit /b %errorlevel%
