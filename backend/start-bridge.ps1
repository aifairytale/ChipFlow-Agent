# Run an on-demand local worker in this Windows session. No scheduled task or service.
[CmdletBinding()]
param([switch] $Stop)
$ErrorActionPreference='Stop'
$root = Split-Path -Parent $PSScriptRoot
$runtime = Join-Path $root '.runtime'
[void](New-Item -ItemType Directory -Path $runtime -Force)
$pidFile = Join-Path $runtime 'worker.pid'
$ready = Join-Path $runtime 'queue\bridge.ready'
if ($Stop) {
    [void](New-Item -ItemType File -Path (Join-Path $runtime 'worker.stop') -Force)
    Write-Output 'Stop requested. A running job will finish first.'
    return
}
if ((Test-Path -LiteralPath $pidFile) -and (Test-Path -LiteralPath $ready)) {
    $workerId = [int](Get-Content -LiteralPath $pidFile -Raw)
    $alive = Get-Process -Id $workerId -ErrorAction SilentlyContinue
    if ($alive -and ((Get-Date) - (Get-Item -LiteralPath $ready).LastWriteTime).TotalSeconds -lt 30) {
        Write-Output "ChipFlow bridge already running (PID $workerId)"
        return
    }
}
$pythonPath = (Get-Command python -CommandType Application | Select-Object -First 1).Source
$launchedAt = (Get-Date).AddSeconds(-1)
$proc = Start-Process -FilePath $pythonPath -WindowStyle Hidden -WorkingDirectory $root -PassThru -ArgumentList '-X','utf8','-u','backend\bridge.py' -RedirectStandardOutput (Join-Path $runtime 'bridge.log') -RedirectStandardError (Join-Path $runtime 'bridge-error.log')
for ($i=0; $i -lt 40; $i++) {
    Start-Sleep -Milliseconds 250
    if ($proc.HasExited) { throw "Failed to start bridge. Check .runtime\bridge-error.log" }
    if ((Test-Path -LiteralPath $pidFile) -and (Test-Path -LiteralPath $ready)) {
        # On Windows a venv launcher may hand off to a second python.exe.
        $workerId = [int](Get-Content -LiteralPath $pidFile -Raw)
        if (((Get-Item -LiteralPath $ready).LastWriteTime -ge $launchedAt) -and (Get-Process -Id $workerId -ErrorAction SilentlyContinue)) {
            Write-Output "ChipFlow bridge ready (PID $workerId)"
            return
        }
    }
}
throw 'Bridge did not announce readiness within 10 seconds.'
