@echo off
setlocal
where pwsh.exe >nul 2>nul
if %errorlevel%==0 (
  set "PS_EXE=pwsh.exe"
) else (
  set "PS_EXE=powershell.exe"
)
"%PS_EXE%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0installer\scripts\Install-NeuroBrain.ps1" %*
set "EXIT_CODE=%errorlevel%"
echo.
if "%EXIT_CODE%"=="0" (
  echo Zhishu Memory installation completed. Review the messages above.
) else (
  echo Zhishu Memory installation failed with exit code %EXIT_CODE%.
)
pause
exit /b %EXIT_CODE%
