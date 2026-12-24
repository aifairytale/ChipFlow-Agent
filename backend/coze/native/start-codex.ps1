param(
    [string]$EdaCLI = '',
    [string]$Python = '',
    [string]$Node = '',
    [string]$Pwsh = '',
    [string]$Policy = (Join-Path $PSScriptRoot 'runtime/easyeda-policy.json')
)
$ErrorActionPreference = 'Stop'
$gateway = (wsl.exe -u root --exec docker inspect coze-server --format '{{range .NetworkSettings.Networks}}{{.Gateway}}{{end}}').Trim()
if ($gateway -notmatch '^172\.(1[6-9]|2\d|3[01])\.\d+\.1$') { throw 'Unexpected Coze gateway' }
$script = (wsl.exe -u root --exec wslpath -a ($PSScriptRoot.Replace('\','/') + '/codex_a2a.py')).Trim()
$dir = '/opt/ai-local/coze-studio-0.5.1/chipflow'
$runtime = (Resolve-Path "$PSScriptRoot/../../../.runtime").Path
$models = (wsl.exe -u root --exec wslpath -a ($env:USERPROFILE.Replace('\','/') + '/.codex/models_cache.json')).Trim()
$arguments = @('-u','root','--exec','python3','-B',('"' + $script + '"'),$gateway,"$dir/codex.token","--models",('"' + $models + '"'))
if ($EdaCLI) {
    if (!$Python) { $Python = (& python.exe -I -c 'import sys;print(sys._base_executable)').Trim() }
    if (!$Node) { $Node = (Get-Command node.exe -CommandType Application | Select-Object -First 1).Source }
    if (!$Pwsh) { $Pwsh = (Get-Command pwsh.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source }
}
foreach ($arg in @(@('--eda-cli',$EdaCLI),@('--policy',$Policy),@('--python-win',$Python),@('--node',$Node),@('--powershell',$Pwsh))) {
    if ($arg[1]) {
        $f = (Resolve-Path -LiteralPath $arg[1]).Path.Replace('\','/')
        $path = (wsl.exe -u root --exec wslpath -a $f).Trim()
        if ($LASTEXITCODE -ne 0 -or !$path) {throw 'Invalid path'}
        $arguments += @($arg[0],('"' + $path + '"'))
    }
}
$log = Join-Path $runtime ('codex-a2a-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
$process = Start-Process -FilePath wsl.exe -ArgumentList $arguments -WindowStyle Hidden -RedirectStandardError "$log.err" -RedirectStandardOutput "$log.log" -PassThru
for ($n = 0; $n -lt 60; $n++) {
    if ($process.HasExited) { throw "Codex A2A exited. Check $log.err" }
    if (Select-String -Path "$log.log" -Pattern '^Codex A2A ready ' -Quiet) {
        Write-Output "Codex A2A http://${gateway}:19094 (WSL launcher $($process.Id))"
        return
    }
    Start-Sleep -Milliseconds 500
}
throw "Codex A2A is taking longer than expected. Check $log.log"
