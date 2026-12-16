param([switch]$OpenBrowser)
$ErrorActionPreference = 'Stop'
$webRoot = $PSScriptRoot
if (!$env:VITE_PYTHON_API_URL) { $env:VITE_PYTHON_API_URL = 'http://127.0.0.1:8088/api/python' }
$webUrl = 'http://127.0.0.1:5173'
$stateDir = Join-Path $webRoot '.local'
$viteEntry = Join-Path $webRoot 'node_modules/vite/bin/vite.js'
$statePath = Join-Path $stateDir 'web-process.json'

function Test-Neurol {
    try {
        $response = Invoke-WebRequest -Uri $webUrl -UseBasicParsing -TimeoutSec 2
        return ($response.StatusCode -eq 200 -and $response.Content -match '<title>Neurol')
    } catch { return $false }
}

if (Test-Neurol) {
    Write-Host "Neurol is already running: $webUrl"
    if ($OpenBrowser) { Start-Process $webUrl }
    exit 0
}
$listener = Get-NetTCPConnection -State Listen -LocalPort 5173 -ErrorAction SilentlyContinue
if ($listener) {
    throw 'Port 5173 is used by another service. No process was stopped.'
}
$nodePath = (Get-Command node.exe -ErrorAction Stop).Source
if (!(Test-Path -LiteralPath $viteEntry)) {
    Push-Location $webRoot
    try {
        & npm.cmd ci
        if ($LASTEXITCODE -ne 0) { throw 'npm ci failed. Check the installation output.' }
    } finally { Pop-Location }
}
New-Item -ItemType Directory -Force -Path $stateDir | Out-Null
$outPath = Join-Path $stateDir 'web.stdout.log'
$errPath = Join-Path $stateDir 'web.stderr.log'
$nodeArgs = @('"' + $viteEntry + '"', '--host', '127.0.0.1', '--port', '5173', '--strictPort')
$webProcess = Start-Process -FilePath $nodePath -ArgumentList $nodeArgs -WorkingDirectory $webRoot -WindowStyle Hidden -RedirectStandardOutput $outPath -RedirectStandardError $errPath -PassThru
@{pid=$webProcess.Id;startedUtc=$webProcess.StartTime.ToUniversalTime().ToString('o');entry=$viteEntry} | ConvertTo-Json | Set-Content -LiteralPath $statePath -Encoding UTF8
$watch = [Diagnostics.Stopwatch]::StartNew()
do {
    if (Test-Neurol) {
        Write-Host "Neurol is ready: $webUrl"
        Write-Host "The web service runs in the background. You may close this window."
        Write-Host "After restarting Windows, run start-web.cmd again."
        Write-Host "To stop it, use stop-web.cmd."
        Write-Host "Consultation requires the Neurol API. Set VITE_PYTHON_API_URL before starting if needed."
        if ($OpenBrowser) { Start-Process $webUrl }
        exit 0
    }
    $webProcess.Refresh()
    if ($webProcess.HasExited) { break }
    Start-Sleep -Milliseconds 400
} while ($watch.Elapsed.TotalSeconds -lt 30)
Write-Host "Startup did not complete. Check these logs:"
Write-Host $outPath
Write-Host $errPath
exit 1
