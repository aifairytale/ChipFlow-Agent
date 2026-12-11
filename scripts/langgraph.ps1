# 运行 LangGraph CLI 的 PowerShell 包装脚本。
#
# Windows 默认代码页是 GBK，而 langgraph CLI 的输出含 emoji，
# 直接运行会抛 UnicodeEncodeError；这里固定 Python 使用 UTF-8。
#
# 注意：PowerShell 默认执行策略禁止运行 .ps1 脚本。
# 若提示「禁止运行脚本」，改用 scripts\langgraph.cmd，或执行：
#   powershell -ExecutionPolicy Bypass -File .\scripts\langgraph.ps1 validate
#
# 用法：
#   .\scripts\langgraph.ps1 validate
#   .\scripts\langgraph.ps1 dev --no-browser --no-reload --port 2024

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    $env:PYTHONUTF8 = "1"
    $env:PYTHONIOENCODING = "utf-8"
    uv run langgraph @args
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
