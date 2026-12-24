param(
    [string]$Root = '/opt/ai-local/coze-studio-0.5.1/chipflow',
    [string]$StudioUser = '',
    [string]$EdaCLI = '',
    [string]$Space = '',
    [string]$Policy = (Join-Path $PSScriptRoot 'easyeda-policy.json'),
    [string]$Python = '',
    [string]$Node = '',
    [string]$Pwsh = ''
)
$ErrorActionPreference = 'Stop'
if ($Root -notmatch '^/[a-zA-Z0-9_./-]+$') { throw 'Invalid WSL root path' }
function ConvertTo-SkillsPath([string]$Path) {
    if ($Path -match '"') { throw 'Invalid path' }
    $value = wsl.exe -u root --exec wslpath -a ($Path.Replace('\','/'))
    if ($LASTEXITCODE -ne 0 -or !$value) { throw 'Could not convert to WSL path' }
    return ('"' + $value.Trim() + '"')
}
$worker = ConvertTo-SkillsPath (Join-Path $PSScriptRoot 'worker.py')
$argv = @('-u','root','--exec','python3','-B',$worker,"$Root/agents")
if ($Space) {
    if ($StudioUser -notmatch '^[1-9][0-9]{1,19}$' -or $Space -notmatch '^[1-9][0-9]{1,19}$') {
        throw 'Provide -StudioUser and -Space for Windows native execution'
    }
    if (!$Python) { $Python = (& python.exe -I -c 'import sys;print(sys._base_executable)').Trim() }
    if (!$Node) { $Node = (Get-Command node.exe -CommandType Application | Select-Object -First 1).Source }
    if (!$Pwsh) { $Pwsh = (Get-Command pwsh.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source }
    if ($Pwsh) { $argv += @('--powershell',(ConvertTo-SkillsPath $Pwsh)) }
    foreach ($item in @($Python,$Node,$Policy)) {
        if (!(Test-Path -LiteralPath $item -PathType Leaf)) { throw "Missing native runtime file $item" }
    }
    $argv += @('--space',$Space,'--native-python',(ConvertTo-SkillsPath $Python),'--node',(ConvertTo-SkillsPath $Node),'--policy',(ConvertTo-SkillsPath $Policy))
}
if ($Space -and !$EdaCLI) { $argv += @('--eda-user',$StudioUser) }
if ($EdaCLI) {
    if ($StudioUser -notmatch '^[1-9][0-9]{1,19}$' -or !(Test-Path -LiteralPath $EdaCLI -PathType Leaf)) {
        throw 'Provide both -StudioUser and -EdaCLI to enable the native plugin'
    }
    $argv += @('--eda-user',$StudioUser,'--eda-cli',(ConvertTo-SkillsPath $EdaCLI),'--temp',(ConvertTo-SkillsPath $env:TEMP))
}
$runtime = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../../../../.runtime'))
New-Item -ItemType Directory -Path $runtime -Force | Out-Null
$log = Join-Path $runtime ('skills-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
$process = Start-Process -FilePath wsl.exe -ArgumentList $argv -WindowStyle Hidden -RedirectStandardError "$log.err" -RedirectStandardOutput "$log.log" -PassThru
for ($n = 0; $n -lt 60; $n++) {
    if ($process.HasExited) { throw "Skills exited. Check $log.err" }
    if (Select-String -Path "$log.log" -Pattern '^Skills ready ' -Quiet) {
        Get-Content -Path "$log.log" -First 1
        return
    }
    Start-Sleep -Milliseconds 500
}
throw "Skills is taking longer than expected. Check $log.log"
