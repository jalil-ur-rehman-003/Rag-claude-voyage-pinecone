# Starts the Pinecone RAG API server in the background.
# Run with: .\start_server.ps1

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$pidFile = Join-Path $scriptDir "server.pid"
$logFile = Join-Path $scriptDir "server.log"
$errFile = Join-Path $scriptDir "server.err.log"

if (Test-Path $pidFile) {
    $existingPid = Get-Content $pidFile
    if (Get-Process -Id $existingPid -ErrorAction SilentlyContinue) {
        Write-Host "Server already running (PID $existingPid). Run .\stop_server.ps1 first if you want to restart."
        exit 1
    }
    Remove-Item $pidFile
}

Push-Location $scriptDir
$process = Start-Process -FilePath "python" -ArgumentList "-m", "uvicorn", "api:app", "--port", "8000" `
    -RedirectStandardOutput $logFile -RedirectStandardError $errFile -PassThru -NoNewWindow
Pop-Location

$process.Id | Out-File -Encoding ascii $pidFile
Write-Host "Server starting (PID $($process.Id)). Logs: $logFile / $errFile"

Start-Sleep -Seconds 3
try {
    Invoke-RestMethod -Uri "http://127.0.0.1:8000/health" -TimeoutSec 5 | Out-Null
    Write-Host "Server is up at http://127.0.0.1:8000"
} catch {
    Write-Host "Server did not respond yet, check $errFile for details."
}
