# Compose can return before a cold InnoDB / Elasticsearch startup has finished.
# Only wait for health checks of running Coze dependencies. A configuration
# failure or an exited container must still be reported to the caller.
$ErrorActionPreference = 'Stop'
$env:WSL_UTF8 = '1'
$deadline = [DateTime]::UtcNow.AddMinutes(15)
$previous = ''
while ($true) {
    $dependencies = @(wsl.exe -d Ubuntu-22.04 -u root --exec docker ps --filter 'name=^/coze-' --filter 'status=running' --filter 'health=unhealthy' --filter 'health=starting' --format '{{.Names}}')
    if ($LASTEXITCODE -ne 0) { exit 1 }
    $waiting = @($dependencies | Where-Object { $_ -match '^coze-(mysql|redis|elasticsearch|minio|milvus|etcd|nsqlookupd|nsqd)$' } | Sort-Object)
    if ($waiting.Count -eq 0) {
        if (!$previous) { exit 1 }
        Write-Output 'Checking Coze startup again...'
        wsl.exe -d Ubuntu-22.04 -u root -- bash /opt/ai-local/manage start coze
        if ($LASTEXITCODE -eq 0) { exit 0 }
        $previous = ''
        continue
    }
    $current = $waiting -join ', '
    if ([DateTime]::UtcNow -ge $deadline) { throw "Timed out waiting for $current" }
    if ($current -ne $previous) {
        Write-Output "Waiting for Coze services to finish starting: $current"
        $previous = $current
    }
    Start-Sleep -Seconds 5
}
