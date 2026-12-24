# Fetch isolated, pinned upstream checkouts. Existing edits or a different remote stop the operation.
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$base = Join-Path $root 'upstream\easyeda'
[void](New-Item -ItemType Directory -Path $base -Force)
$repos = [ordered]@{
    'easyeda-eprj3-skill' = '93c2598e19ca433f833a32ad727aaaf3543c37ac'
    'easyeda-client-cli' = '5452c638fca802ea29e27277479a56d869feb10a'
    'easyeda-cli-skill' = '0bbcd31e0903db6b4ca2db35129d8a68fea27bb0'
    'easyeda-format-skill' = 'dd668f5ba5148365c89df0b45d5afc5e60ce8404'
    'easyeda-api-skill' = '0a4d671b3df9bcb5c305d32cca30452854be6697'
}

function Invoke-ChipFlowGit {
    param([string[]] $GitArguments)
    & git @GitArguments
    if ($LASTEXITCODE -ne 0) { throw "Git failed ($LASTEXITCODE)" }
}

foreach ($name in $repos.Keys) {
    $path = Join-Path $base $name
    $url = "https://github.com/easyeda/$name.git"
    $sha = $repos[$name]
    if (-not (Test-Path -LiteralPath $path)) {
        Invoke-ChipFlowGit -GitArguments @('clone','--no-checkout','--filter=blob:none',$url,$path)
        Invoke-ChipFlowGit -GitArguments @('-C',$path,'checkout','--detach',$sha)
    }
    if (-not (Test-Path -LiteralPath (Join-Path $path '.git'))) { throw "Not an upstream checkout: $name" }
    $origin = Invoke-ChipFlowGit -GitArguments @('-C',$path,'remote','get-url','origin')
    $head = Invoke-ChipFlowGit -GitArguments @('-C',$path,'rev-parse','HEAD')
    $edits = Invoke-ChipFlowGit -GitArguments @('-C',$path,'status','--porcelain')
    if (($origin -ne $url) -or ($head -ne $sha) -or $edits) {
        throw "Expected clean official snapshot $name $sha. Preserving existing checkout."
    }
    Write-Output "$name $head"
}
