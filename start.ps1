$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$portableRoot = Join-Path $projectRoot 'ComfyUI_windows_portable'
$pythonExe = Join-Path $portableRoot 'python_embeded\python.exe'
$webScript = Join-Path $projectRoot 'webui\server.py'
function Resolve-ProjectPath([string]$value, [string]$fallback) {
    if (-not $value) { return Join-Path $projectRoot $fallback }
    if ([IO.Path]::IsPathRooted($value)) { return [IO.Path]::GetFullPath($value) }
    return [IO.Path]::GetFullPath((Join-Path $projectRoot $value))
}
$modelsDir = Resolve-ProjectPath $env:MODELS_DIR 'models'
$outputDir = Resolve-ProjectPath $env:OUTPUT_DIR 'outputs'
$logs = Join-Path $projectRoot 'logs'
$webUrl = 'http://127.0.0.1:8190'
New-Item -ItemType Directory -Force -Path $logs | Out-Null

function Test-LocalPort([int]$port) {
    return [bool](Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)
}

function Wait-LocalPort([int]$port, $process, [int]$timeoutMs) {
    $deadline = [DateTime]::UtcNow.AddMilliseconds($timeoutMs)
    while ([DateTime]::UtcNow -lt $deadline) {
        if (Test-LocalPort $port) { return $true }
        if ($process -and $process.HasExited) { return $false }
        Start-Sleep -Milliseconds 250
    }
    return (Test-LocalPort $port)
}

Write-Host 'Starting AI image generator'
Write-Host ''

$comfy = $null
if (Test-LocalPort 8188) {
    Write-Host 'ComfyUI API: already running'
} elseif (Test-Path -LiteralPath $pythonExe) {
    # --disable-auto-launch overrides the auto_launch that --windows-standalone-build turns on.
    New-Item -ItemType Directory -Force -Path $modelsDir, $outputDir | Out-Null
    $arguments = '-s ComfyUI\main.py --windows-standalone-build --disable-auto-launch --listen 127.0.0.1 --port 8188 --models-directory "' + $modelsDir + '" --output-directory "' + $outputDir + '" --lowvram'
    $comfy = Start-Process -FilePath $pythonExe -ArgumentList $arguments -WorkingDirectory $portableRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $logs 'comfy.stdout.log') -RedirectStandardError (Join-Path $logs 'comfy.stderr.log')
    Set-Content -LiteralPath (Join-Path $logs 'comfy.pid') -Value $comfy.Id
    Write-Host 'ComfyUI API: starting'
} else {
    Write-Host 'ComfyUI API: not running and no portable package found. Start your configured ComfyUI at http://127.0.0.1:8188 first, or unpack the portable package as ComfyUI_windows_portable.'
}

if (Test-LocalPort 8190) {
    Write-Host 'Web UI: already running'
} else {
    $webPython = $pythonExe
    if (-not (Test-Path -LiteralPath $webPython)) {
        $command = Get-Command python.exe -ErrorAction SilentlyContinue
        if ($command) {
            $webPython = $command.Source
            try { & $webPython -c 'import sys; assert sys.version_info >= (3, 10)' 2>$null } catch { $LASTEXITCODE = 1 }
        }
        if (-not $command -or $LASTEXITCODE -ne 0) {
            throw 'Web UI requires Python 3.10 or newer. Install Python or unpack ComfyUI_windows_portable with its embedded Python.'
        }
    }
    $web = Start-Process -FilePath $webPython -ArgumentList ('-s "' + $webScript + '"') -WorkingDirectory $projectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $logs 'webui.stdout.log') -RedirectStandardError (Join-Path $logs 'webui.stderr.log')
    Set-Content -LiteralPath (Join-Path $logs 'webui.pid') -Value $web.Id
    Write-Host 'Web UI: starting'
    if (-not (Wait-LocalPort 8190 $web 30000)) {
        Get-Content -LiteralPath (Join-Path $logs 'webui.stderr.log') -Tail 20 -ErrorAction SilentlyContinue | Write-Host
        throw 'Web UI failed to start. See logs\webui.stderr.log'
    }
}

if ($comfy) {
    Write-Host 'Waiting for ComfyUI API to be ready'
    if (-not (Wait-LocalPort 8188 $comfy 180000)) {
        Write-Host 'ComfyUI API: not ready yet, generation will fail until it is up'
    }
}

Write-Host ''
Write-Host 'Services'
Write-Host '  ComfyUI API   http://127.0.0.1:8188'
Write-Host '  Web UI        http://127.0.0.1:8190'
Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } | ForEach-Object { Write-Host "  Web UI (LAN)  http://$($_.IPAddress):8190" }

Write-Host ''
try {
    Start-Process $webUrl
    Write-Host "Opening $webUrl"
} catch {
    Write-Host "Open this address manually: $webUrl"
}
