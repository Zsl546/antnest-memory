@echo off
setlocal
rem 蚁巢 Windows 正式安装入口：选择可用的 PowerShell 后调用现行安装器。
where pwsh.exe >nul 2>nul
if %errorlevel%==0 (
  set "PS_EXE=pwsh.exe"
) else (
  set "PS_EXE=powershell.exe"
)
"%PS_EXE%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\scripts\Install-AntNest.ps1" %*
set "EXIT_CODE=%errorlevel%"
echo.
if "%EXIT_CODE%"=="0" (
  echo AntNest Memory installation completed. Review the messages above.
) else (
  echo AntNest Memory installation failed with exit code %EXIT_CODE%.
)
pause
exit /b %EXIT_CODE%
