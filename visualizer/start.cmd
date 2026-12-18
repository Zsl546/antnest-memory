@echo off
rem 注释版本：2026-11-29-v2
rem 语言与运行环境：Windows 命令提示符，调用本机 Python 3.10+ 启动本地只读可视窗口。
rem 命名格式：环境变量使用 UPPER_SNAKE_CASE，标签使用小写语义名。
rem 文件目的：给用户提供可双击入口；不安装依赖、不修改注册表、不启动蚁巢业务服务。
rem 主要逻辑：优先使用 ANTNEST_PYTHON，其次 py -3，再其次 PATH 中的 python。
rem 方案优势：使用 cmd 与 chcp 65001 避免 Windows PowerShell 5.1 的无 BOM 中文解析问题。
chcp 65001 >nul
setlocal
set "SCRIPT_DIR=%~dp0"
set "LAUNCHER=%SCRIPT_DIR%antnest_live\launcher.py"

if defined ANTNEST_PYTHON goto use_configured_python
where py >nul 2>nul
if not errorlevel 1 goto use_py_launcher
where python >nul 2>nul
if not errorlevel 1 goto use_python
goto no_python

:use_configured_python
"%ANTNEST_PYTHON%" "%LAUNCHER%" %*
goto finish

:use_py_launcher
py -3 "%LAUNCHER%" %*
goto finish

:use_python
python "%LAUNCHER%" %*
goto finish

:no_python
echo 未找到 Python 3。请安装 Python 3.10 或设置 ANTNEST_PYTHON 后重试。
pause
exit /b 1

:finish
exit /b %errorlevel%
