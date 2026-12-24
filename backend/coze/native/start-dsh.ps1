[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$StudioUser,
    [Parameter(Mandatory=$true)][string]$Space,
    [Parameter(Mandatory=$true)][string]$Python,
    [Parameter(Mandatory=$true)][string]$Policy,
    [string]$Pwsh,
    [string]$EdaCLI
)
$ErrorActionPreference = 'Stop'
$gateway = (wsl.exe -u root --exec docker inspect coze-server --format '{{range .NetworkSettings.Networks}}{{.Gateway}}{{end}}').Trim()
if ($gateway -notmatch '^172\.(1[6-9]|2\d|3[01])\.\d+\.1$') { throw 'Unexpected Coze gateway' }
if ($StudioUser -notmatch '^[1-9][0-9]{0,18}$' -or $Space -notmatch '^[1-9][0-9]{0,18}$') { throw 'Invalid Coze scope' }
function Get-ChipFlowDshWslPath([string]$File) {
    $native = (Resolve-Path -LiteralPath $File).Path.Replace('\','/')
    $path = (wsl.exe -u root --exec wslpath -a $native).Trim()
    if ($LASTEXITCODE -ne 0 -or !$path) { throw 'Invalid DSH service path' }
    return '"' + $path + '"'
}
$runtime = (Resolve-Path "$PSScriptRoot/../../../.runtime").Path
$script = Get-ChipFlowDshWslPath "$PSScriptRoot/dsh_a2a.py"
$arguments = @('-u','root','--exec','python3','-B',$script,$gateway,'/opt/ai-local/coze-studio-0.5.1/chipflow/dsh.token',
    '--user',$StudioUser,'--space',$Space,'--python-win',(Get-ChipFlowDshWslPath $Python),'--policy',(Get-ChipFlowDshWslPath $Policy))
if ($Pwsh) { $arguments += @('--powershell',(Get-ChipFlowDshWslPath $Pwsh)) }
if ($EdaCLI) { $arguments += @('--eda-cli',(Get-ChipFlowDshWslPath $EdaCLI)) }
$log = Join-Path $runtime ('dsh-a2a-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
$process = Start-Process -FilePath wsl.exe -ArgumentList $arguments -WindowStyle Hidden -RedirectStandardError "$log.err" -RedirectStandardOutput "$log.log" -PassThru
for ($n = 0; $n -lt 60; $n++) {
    if ($process.HasExited) { throw "DSH A2A exited. Check $log.err" }
    if (Select-String -Path "$log.log" -Pattern '^DSH A2A ready ' -Quiet) {
        Write-Output "DSH A2A http://$($gateway):19095 (WSL launcher $($process.Id))"
        return
    }
    Start-Sleep -Milliseconds 500
}
throw "DSH A2A is taking longer than expected. Check $log.log"
