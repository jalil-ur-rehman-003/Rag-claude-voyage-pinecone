# Stops the Pinecone RAG API server started by start_server.ps1.
# Run with: .\stop_server.ps1

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$pidFile = Join-Path $scriptDir "server.pid"

if (-not (Test-Path $pidFile)) {
    Write-Host "No server.pid file found. Is the server running?"
    exit 1
}

$serverPid = Get-Content $pidFile
if (Get-Process -Id $serverPid -ErrorAction SilentlyContinue) {
    # "uv run" spawns uvicorn as a child process, so the whole tree must be killed
    Get-CimInstance Win32_Process -Filter "ParentProcessId = $serverPid" | ForEach-Object {
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
    }
    Stop-Process -Id $serverPid -Force -ErrorAction SilentlyContinue
    Write-Host "Stopped server (PID $serverPid and child processes)."
} else {
    Write-Host "No process found with PID $serverPid (already stopped?)."
}

Remove-Item $pidFile
