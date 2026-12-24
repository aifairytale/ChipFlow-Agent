@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0backend\coze\native\start-runtime.ps1" -WhenConfigured -Stop
if errorlevel 1 goto failed
wsl.exe -d Ubuntu-22.04 -u root -- bash /opt/ai-local/manage stop coze
if not errorlevel 1 exit /b 0
:failed
echo Could not stop Studio. Check for running jobs.
pause
exit /b 1
