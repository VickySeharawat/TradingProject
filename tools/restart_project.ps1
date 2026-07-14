param(
    [int]$DashboardPort = 5173,
    [int]$NseDashboardPort = 5174,
    [int]$KotakPort = 8765,
    [int]$DeltaPort = 8766,
    [int]$DeltaHistoryHours = 168
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$dataDir = Join-Path $root "data"
$reportsDir = Join-Path $root "reports"
$python = (Get-Command python.exe -ErrorAction Stop).Source

$managedPatterns = @(
    "trading_ai\.delta_stream_service",
    "tools[\\/]+delta_continuous_paper\.py",
    "tools[\\/]+delta_intelligence_capture\.py",
    "tools[\\/]+delta_candle_capture\.py",
    "tools[\\/]+delta_metric_history\.py",
    "tools[\\/]+delta_agent_performance\.py",
    "tools[\\/]+indian_continuous_paper\.py",
    "tools[\\/]+nifty50_ma_paper\.py",
    "tools[\\/]+refresh_nse_research_pipeline\.py",
    "tools[\\/]+kotak_session_service\.py",
    "Trading Agent(?:_backup_[^\\/]*)?[\\/]dashboard[\\/].*vite",
    "Trading Agent(?:_backup_[^\\/]*)?[\\/]dashboard[\\/].*npm",
    "Trading Agent(?:_backup_[^\\/]*)?[\\/]nse-dashboard[\\/].*vite",
    "Trading Agent(?:_backup_[^\\/]*)?[\\/]nse-dashboard[\\/].*npm"
)

function Get-ManagedProcesses {
    Get-CimInstance Win32_Process | Where-Object {
        $commandLine = [string]$_.CommandLine
        $allowedExecutable = (
            $_.Name -like "python*" -or
            $_.Name -eq "node.exe" -or
            $_.Name -eq "cmd.exe"
        )
        $allowedExecutable -and (
            $managedPatterns | Where-Object { $commandLine -match $_ }
        )
    }
}

function Get-ProcessTreeIds {
    param([int[]]$RootIds)

    $allProcesses = @(Get-CimInstance Win32_Process)
    $ids = [System.Collections.Generic.HashSet[int]]::new()
    $queue = [System.Collections.Generic.Queue[int]]::new()
    foreach ($id in $RootIds) {
        if ($ids.Add($id)) {
            $queue.Enqueue($id)
        }
    }
    while ($queue.Count -gt 0) {
        $parentId = $queue.Dequeue()
        foreach ($child in $allProcesses | Where-Object { $_.ParentProcessId -eq $parentId }) {
            if ($ids.Add([int]$child.ProcessId)) {
                $queue.Enqueue([int]$child.ProcessId)
            }
        }
    }
    return @($ids)
}

function Wait-HttpHealth {
    param(
        [string]$Url,
        [string]$Name,
        [int]$Attempts = 20
    )

    for ($attempt = 1; $attempt -le $Attempts; $attempt++) {
        try {
            $response = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 $Url
            if ($response.StatusCode -eq 200) {
                Write-Host "[OK] $Name"
                return
            }
        } catch {
        }
        Start-Sleep -Milliseconds 500
    }
    throw "$Name did not become healthy at $Url."
}

function Start-HiddenWorker {
    param(
        [string]$Name,
        [string[]]$Arguments
    )

    Start-Process `
        -FilePath $python `
        -ArgumentList $Arguments `
        -WorkingDirectory $root `
        -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $dataDir "$Name.log") `
        -RedirectStandardError (Join-Path $dataDir "$Name.error.log") | Out-Null
}

Set-Location $root
New-Item -ItemType Directory -Force -Path $dataDir, $reportsDir | Out-Null

Write-Host "Stopping existing Trading Agent processes..."
$managed = @(Get-ManagedProcesses)
if ($managed.Count -gt 0) {
    $processIds = Get-ProcessTreeIds -RootIds @($managed.ProcessId)
    foreach ($processId in $processIds | Sort-Object -Descending) {
        Stop-Process -Id $processId -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 1
}
Remove-Item -LiteralPath (Join-Path $dataDir "delta_paper_runner.pid") `
    -Force -ErrorAction SilentlyContinue

Write-Host "Refreshing latest NSE CM/F&O daily reports..."
try {
    $nseReportLog = Join-Path $reportsDir "nse_daily_report_refresh.log"
    & $python (Join-Path $PSScriptRoot "refresh_nse_daily_reports.py") `
        *> $nseReportLog
    if ($LASTEXITCODE -ne 0) {
        throw "NSE daily report refresh exited with code $LASTEXITCODE."
    }
    Write-Host "[OK] NSE daily reports"
} catch {
    $_ | Out-File `
        -FilePath (Join-Path $reportsDir "nse_daily_report_refresh.error.log") `
        -Encoding utf8
    Write-Warning "NSE daily report refresh failed; application startup will continue."
}

Write-Host "Refreshing latest BSE cash UDiFF report..."
try {
    $bseReportLog = Join-Path $reportsDir "bse_daily_report_refresh.log"
    & $python (Join-Path $PSScriptRoot "refresh_bse_daily_report.py") `
        *> $bseReportLog
    if ($LASTEXITCODE -ne 0) {
        throw "BSE daily report refresh exited with code $LASTEXITCODE."
    }
    Write-Host "[OK] BSE daily report"
} catch {
    $_ | Out-File `
        -FilePath (Join-Path $reportsDir "bse_daily_report_refresh.error.log") `
        -Encoding utf8
    Write-Warning "BSE daily report refresh failed; application startup will continue."
}

Write-Host "Refreshing official NIFTY/BANKNIFTY/VIX history..."
try {
    $indexReportLog = Join-Path $reportsDir "nse_official_index_refresh.log"
    & $python (Join-Path $PSScriptRoot "refresh_nse_official_indices.py") `
        *> $indexReportLog
    if ($LASTEXITCODE -ne 0) {
        throw "NSE official index refresh exited with code $LASTEXITCODE."
    }
    Write-Host "[OK] NSE official index history"
} catch {
    $_ | Out-File `
        -FilePath (Join-Path $reportsDir "nse_official_index_refresh.error.log") `
        -Encoding utf8
    Write-Warning "NSE index refresh failed; application startup will continue."
}

Write-Host "Starting incremental NSE research refresh..."
Start-HiddenWorker -Name "nse_research_refresh" -Arguments @(
    "tools/refresh_nse_research_pipeline.py"
)

Write-Host "Starting Kotak session service..."
& (Join-Path $PSScriptRoot "start_kotak_session_service.ps1") -Port $KotakPort

if ($DeltaHistoryHours -gt 0) {
    Write-Host "Refreshing Delta BTCUSD/ETHUSD candle history..."
    try {
        $deltaHistoryLog = Join-Path $reportsDir "delta_historical_candle_refresh.log"
        & $python (Join-Path $PSScriptRoot "delta_historical_candles.py") `
            --symbols "BTCUSD,ETHUSD" `
            --hours $DeltaHistoryHours `
            --resolution "1m" `
            --chunk-hours 24 `
            --candle-file (Join-Path $dataDir "delta_crypto_mark_candles.jsonl") `
            --raw-dir (Join-Path $dataDir "history/raw/delta_startup") `
            --manifest-file (Join-Path $dataDir "history/manifests/delta_startup.json") `
            *> $deltaHistoryLog
        if ($LASTEXITCODE -ne 0) {
            throw "Delta candle refresh exited with code $LASTEXITCODE."
        }
        Write-Host "[OK] Delta candle history"
    } catch {
        $_ | Out-File `
            -FilePath (Join-Path $reportsDir "delta_historical_candle_refresh.error.log") `
            -Encoding utf8
        Write-Warning "Delta candle history refresh failed; application startup will continue with stored candles."
    }
}

Write-Host "Starting Delta public stream..."
Start-Process `
    -FilePath $python `
    -ArgumentList "-m", "trading_ai.delta_stream_service" `
    -WorkingDirectory $root `
    -WindowStyle Hidden `
    -RedirectStandardOutput (Join-Path $dataDir "delta_stream_service.log") `
    -RedirectStandardError (Join-Path $dataDir "delta_stream_service.error.log") | Out-Null
Wait-HttpHealth -Url "http://127.0.0.1:$DeltaPort/health" -Name "Delta stream"

Write-Host "Starting paper-validation workers..."
Start-HiddenWorker -Name "indian_paper_worker" -Arguments @(
    "tools/indian_continuous_paper.py",
    "--watchlist", "NIFTY,BANKNIFTY,FINNIFTY",
    "--interval-seconds", "60",
    "--iterations", "0",
    "--apply-exits",
    "--refresh-react-dashboard",
    "--react-dashboard-data", "nse-dashboard/public/indian-dashboard-data.json"
)
Start-HiddenWorker -Name "nifty50_paper_worker" -Arguments @(
    "tools/nifty50_ma_paper.py",
    "--iterations", "0"
)
Start-HiddenWorker -Name "delta_intelligence_worker" -Arguments @(
    "tools/delta_intelligence_capture.py",
    "--interval-seconds", "5",
    "--iterations", "0",
    "--json"
)
Start-HiddenWorker -Name "delta_candles_worker" -Arguments @(
    "tools/delta_candle_capture.py",
    "--watch-interval", "60"
)
Start-HiddenWorker -Name "delta_metrics_worker" -Arguments @(
    "tools/delta_metric_history.py",
    "--watch-interval", "300"
)
Start-HiddenWorker -Name "delta_performance_worker" -Arguments @(
    "tools/delta_agent_performance.py",
    "--watch-interval-seconds", "60",
    "--json"
)

$runnerResponse = Invoke-RestMethod `
    -Method Post `
    -ContentType "application/json" `
    -Body "{}" `
    -Uri "http://127.0.0.1:$DeltaPort/runner/start"
if (-not $runnerResponse.active) {
    throw "Delta paper runner did not start."
}
Write-Host "[OK] Delta paper runner"

Write-Host "Starting Crypto dashboard..."
Start-Process `
    -FilePath "npm.cmd" `
    -ArgumentList "run", "dev", "--", "--port", "$DashboardPort" `
    -WorkingDirectory (Join-Path $root "dashboard") `
    -WindowStyle Hidden `
    -RedirectStandardOutput (Join-Path $dataDir "dashboard.log") `
    -RedirectStandardError (Join-Path $dataDir "dashboard.error.log") | Out-Null
Wait-HttpHealth -Url "http://127.0.0.1:$DashboardPort" -Name "Crypto dashboard"

Write-Host "Starting NSE dashboard..."
Start-Process `
    -FilePath "npm.cmd" `
    -ArgumentList "run", "dev", "--", "--port", "$NseDashboardPort" `
    -WorkingDirectory (Join-Path $root "nse-dashboard") `
    -WindowStyle Hidden `
    -RedirectStandardOutput (Join-Path $dataDir "nse_dashboard.log") `
    -RedirectStandardError (Join-Path $dataDir "nse_dashboard.error.log") | Out-Null
Wait-HttpHealth -Url "http://127.0.0.1:$NseDashboardPort" -Name "NSE dashboard"

Write-Host ""
Write-Host "Trading Agent started successfully."
Write-Host "Crypto dashboard: http://127.0.0.1:$DashboardPort"
Write-Host "NSE dashboard: http://127.0.0.1:$NseDashboardPort"
Write-Host "Kotak API: http://127.0.0.1:$KotakPort"
Write-Host "Delta API: http://127.0.0.1:$DeltaPort"
Write-Host "Mode: paper only; live order placement remains disabled."
