param(
    [int]$DashboardPort = 5174,
    [int]$KotakPort = 8765
)

$root = Split-Path -Parent $PSScriptRoot
$dashboard = Join-Path $root "nse-dashboard"
$dashboardUrl = "http://127.0.0.1:$DashboardPort"

& (Join-Path $PSScriptRoot "start_kotak_session_service.ps1") -Port $KotakPort

try {
    $existing = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 $dashboardUrl
    if ($existing.StatusCode -eq 200) {
        Write-Output "NSE dashboard is already running at $dashboardUrl"
        exit 0
    }
} catch {
}

Start-Process `
    -FilePath "npm.cmd" `
    -ArgumentList "run", "dev", "--", "--port", "$DashboardPort" `
    -WorkingDirectory $dashboard `
    -WindowStyle Hidden

for ($attempt = 0; $attempt -lt 10; $attempt++) {
    Start-Sleep -Milliseconds 500
    try {
        $response = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 $dashboardUrl
        if ($response.StatusCode -eq 200) {
            Write-Output "NSE dashboard started at $dashboardUrl"
            exit 0
        }
    } catch {
    }
}

throw "NSE dashboard did not become healthy at $dashboardUrl."
