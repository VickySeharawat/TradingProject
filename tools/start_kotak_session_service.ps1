param(
    [int]$Port = 8765
)

$root = Split-Path -Parent $PSScriptRoot
$healthUrl = "http://127.0.0.1:$Port/health"
$reports = Join-Path $root "reports"
$stdoutLog = Join-Path $reports "kotak_session_service.stdout.log"
$stderrLog = Join-Path $reports "kotak_session_service.stderr.log"
$python = (& cmd.exe /c "python -c ""import sys; print(sys.executable)""" 2>$null)
if ($python) {
    $python = $python.Trim()
}
if (-not $python) {
    $candidate = Join-Path $env:LOCALAPPDATA "Microsoft\WindowsApps\PythonSoftwareFoundation.Python.3.12_qbz5n2kfra8p0\python.exe"
    $python = $candidate
}
if (-not $python) {
    throw "Could not resolve Python executable."
}

try {
    $existing = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 $healthUrl
    if ($existing.StatusCode -eq 200) {
        Write-Output "Restarting existing Kotak session service to reload local_secrets.json..."
        try {
            $shutdown = Invoke-WebRequest `
                -UseBasicParsing `
                -TimeoutSec 2 `
                -Method Post `
                -ContentType "application/json" `
                -Body "{}" `
                "http://127.0.0.1:$Port/shutdown"
        } catch {
        }
        Start-Sleep -Milliseconds 500
    }
} catch {
}

New-Item -ItemType Directory -Force -Path $reports | Out-Null
$process = Start-Process `
    -FilePath $python `
    -ArgumentList "tools\kotak_session_service.py", "--port", "$Port" `
    -WorkingDirectory $root `
    -WindowStyle Hidden `
    -RedirectStandardOutput $stdoutLog `
    -RedirectStandardError $stderrLog `
    -PassThru

for ($attempt = 0; $attempt -lt 10; $attempt++) {
    Start-Sleep -Milliseconds 500
    try {
        $response = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 $healthUrl
        if ($response.StatusCode -eq 200) {
            Write-Output "Kotak session service started at http://127.0.0.1:$Port with PID $($process.Id)"
            exit 0
        }
    } catch {
    }
}

if (-not $process.HasExited) {
    Stop-Process -Id $process.Id -Force
}
throw "Kotak session service did not become healthy at $healthUrl. Check $stderrLog."
