$ErrorActionPreference = 'Stop'
$statePath = Join-Path $PSScriptRoot '.local/web-process.json'
if (!(Test-Path -LiteralPath $statePath)) { Write-Host 'No web process started by this launcher was recorded.'; exit 0 }
$state = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
$webProcess = Get-Process -Id $state.pid -ErrorAction SilentlyContinue
if (!$webProcess) { Write-Host 'The web service has already stopped.'; exit 0 }
$processInfo = Get-CimInstance Win32_Process -Filter "ProcessId = $($state.pid)"
$expectedEntry = Join-Path $PSScriptRoot 'node_modules/vite/bin/vite.js'
$sameStart = $webProcess.StartTime.ToUniversalTime().ToString('o') -eq $state.startedUtc
if (!$sameStart -or !$processInfo.CommandLine -or !$processInfo.CommandLine.Contains($expectedEntry)) {
    throw 'The recorded process no longer matches this Neurol web service.'
}
Stop-Process -Id $state.pid
Write-Host 'Neurol web service stopped. Start it again with start-web.cmd.'
