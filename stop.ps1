$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
foreach ($service in @('webui', 'comfy')) {
    $pidFile = Join-Path $projectRoot "logs\$service.pid"
    if (-not (Test-Path -LiteralPath $pidFile)) { continue }
    $servicePid = [int](Get-Content -LiteralPath $pidFile -Raw)
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$servicePid" -ErrorAction SilentlyContinue
    $webScript = Join-Path $projectRoot 'webui\server.py'
    $ownedWeb = $service -eq 'webui' -and $process.CommandLine -match [regex]::Escape($webScript)
    $ownedComfy = $service -eq 'comfy' -and $process.ExecutablePath -like "$projectRoot*"
    if ($process -and ($ownedWeb -or $ownedComfy)) {
        Stop-Process -Id $servicePid -ErrorAction SilentlyContinue
        Write-Host "Stopped $service (PID $servicePid)"
    }
    Remove-Item -LiteralPath $pidFile
}
