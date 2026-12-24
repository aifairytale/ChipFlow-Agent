[CmdletBinding()]
param(
    [string]$StudioUser,
    [string]$Space,
    [string]$EdaCLI,
    [string]$Python,
    [string]$Node,
    [string]$Pwsh,
    [string]$Policy,
    [ValidateSet('workspace-write','danger-full-access')]
    [string]$CodexSandbox,
    [switch]$Remember,
    [switch]$WhenConfigured,
    [switch]$StatusOnly,
    [switch]$Stop
)
$ErrorActionPreference = 'Stop'
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../../../.runtime'))
$file = Join-Path $root 'windows-runtime.json'
if ($WhenConfigured -and !(Test-Path -LiteralPath $file -PathType Leaf)) { return }
if ($Stop -and ($Remember -or $StatusOnly)) { throw 'Use -Stop separately' }
$settings = @{}
if (Test-Path -LiteralPath $file -PathType Leaf) {
    $saved = Get-Content -LiteralPath $file -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($key in @('StudioUser','Space','EdaCLI','Python','Node','Pwsh','Policy','CodexSandbox')) {
        $settings[$key] = [string]$saved.$key
    }
}
foreach ($key in @('StudioUser','Space','EdaCLI','Python','Node','Pwsh','Policy','CodexSandbox')) {
    if ($PSBoundParameters.ContainsKey($key)) { $settings[$key] = $PSBoundParameters[$key] }
}
foreach ($key in @('StudioUser','Space')) {
    if ($settings[$key] -notmatch '^[1-9][0-9]{1,19}$' -or !$settings[$key]) {
        throw 'First use requires -StudioUser <id> -Space <id> -EdaCLI <path> -Remember'
    }
}
if (!$Stop) {
    if (!$settings.Python) { $settings.Python = (& python.exe -I -c 'import sys;print(sys._base_executable)').Trim() }
    if (!$settings.Node) { $settings.Node = (Get-Command node.exe -CommandType Application | Select-Object -First 1).Source }
    if (!$settings.Pwsh) { $settings.Pwsh = (Get-Command pwsh.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source }
    if (!$settings.Policy) { $settings.Policy = Join-Path $PSScriptRoot 'runtime/easyeda-policy.json' }
    foreach ($key in @('Python','Node','Pwsh','Policy','EdaCLI')) {
        if ($key -eq 'Pwsh' -and !$settings[$key]) { continue }
        if (!$settings[$key] -or !(Test-Path -LiteralPath $settings[$key] -PathType Leaf)) {
            throw "Windows runtime file missing. Set -$key"
        }
        $settings[$key] = (Resolve-Path -LiteralPath $settings[$key]).Path
    }
}
New-Item -ItemType Directory -Path $root -Force | Out-Null
$helper = (wsl.exe -u root --exec wslpath -a ($PSScriptRoot.Replace('\','/') + '/runtime/service_status.py')).Trim()
if ($LASTEXITCODE -ne 0 -or !$helper) { throw 'WSL is unavailable' }
function Get-ChipFlowServiceStatus {
    $arguments = @('-u','root','--exec','python3','-B',$helper)
    if ($Stop) { $arguments += '--stop' }
    $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    $result = ($settings | ConvertTo-Json -Compress) | wsl.exe @arguments
    if ($LASTEXITCODE -ne 0 -or !$result) { throw 'Could not verify Windows runtime services' }
    return ($result | ConvertFrom-Json)
}
$mutex = [Threading.Mutex]::new($false,'Local\ChipFlowStudioNativeStartup')
if (!$mutex.WaitOne(60000)) { throw 'Another Windows runtime startup is in progress' }
try {
    $withDsh = Test-Path -LiteralPath (Join-Path $root 'dsh.json') -PathType Leaf
    $state = Get-ChipFlowServiceStatus
    if ($Stop) { Write-Output 'Windows runtime stopped'; return }
    if (!$StatusOnly -and (!$state.worker -or !$state.codex -or ($withDsh -and !$state.dsh))) {
        $options = @{Python=$settings.Python; Node=$settings.Node; Pwsh=$settings.Pwsh; Policy=$settings.Policy; EdaCLI=$settings.EdaCLI}
        if (!$state.worker) {
            & "$PSScriptRoot/runtime/start-skills.ps1" @options -StudioUser $settings.StudioUser -Space $settings.Space
        }
        if (!$state.codex) { & "$PSScriptRoot/start-codex.ps1" @options }
        if ($withDsh -and !$state.dsh) {
            & "$PSScriptRoot/start-dsh.ps1" -StudioUser $settings.StudioUser -Space $settings.Space -Python $settings.Python -Pwsh $settings.Pwsh -EdaCLI $settings.EdaCLI -Policy $settings.Policy
        }
        $state = Get-ChipFlowServiceStatus
        if (!$state.worker -or !$state.codex -or ($withDsh -and !$state.dsh)) { throw 'Windows runtime did not start' }
    }
    if ($Remember -and !$StatusOnly) {
        $temp = $file + '.tmp'
        [IO.File]::WriteAllText($temp,($settings | ConvertTo-Json),[Text.UTF8Encoding]::new($false))
        Move-Item -LiteralPath $temp -Destination $file -Force
    }
    Write-Output "Windows runtime - Skills PID $($state.worker), Codex A2A PID $($state.codex), DSH A2A PID $($state.dsh)"
} finally {
    $mutex.ReleaseMutex()
    $mutex.Dispose()
}
