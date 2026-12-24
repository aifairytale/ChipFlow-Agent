@echo off
setlocal
wsl.exe -d Ubuntu-22.04 -u root -- bash /opt/ai-local/manage start coze
if errorlevel 1 powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0backend\coze\native\wait-coze.ps1"
if errorlevel 1 goto failed
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0backend\coze\native\start-runtime.ps1" -WhenConfigured
if errorlevel 1 goto failed
for /L %%i in (1,1,60) do (
  curl.exe --noproxy "*" -fsL --max-time 3 -o NUL "http://127.0.0.1:8888/" && goto ready
  timeout /t 2 /nobreak >nul
)
:failed
echo Studio or its configured Windows runtime could not start. Check the error above and .runtime logs.
pause
exit /b 1
:ready
start "" "http://127.0.0.1:8888/"
