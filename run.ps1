# ARE — Agentic Research Engine Runner for PowerShell
# Starts both the FastAPI Orchestrator backend and the Vite frontend

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $scriptDir

Write-Host "===================================================" -ForegroundColor Cyan
Write-Host "  Starting ARE (Agentic Research Engine) Services  " -ForegroundColor Cyan
Write-Host "===================================================" -ForegroundColor Cyan

# Free up ports 8000 and 1420 if previously occupied
try {
    $existing = Get-NetTCPConnection -LocalPort 8000, 1420 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique
    foreach ($pidToKill in $existing) {
        if ($pidToKill -and $pidToKill -ne $PID) {
            Write-Host "Cleaning up previous process on port ($pidToKill)..." -ForegroundColor Yellow
            Stop-Process -Id $pidToKill -Force -ErrorAction SilentlyContinue
        }
    }
} catch {
    # Ignore network query errors
}

# 1. Check Python
$pythonCmd = "python"
if (-not (Get-Command $pythonCmd -ErrorAction SilentlyContinue)) {
    Write-Error "Python is not installed or not in PATH."
    exit 1
}

# 2. Check Package Manager
$pkgManager = "npm"
if (Get-Command "pnpm" -ErrorAction SilentlyContinue) {
    $pkgManager = "pnpm"
}

Write-Host "[1/2] Starting Orchestrator API backend on http://127.0.0.1:8000..." -ForegroundColor Green
$backend = Start-Process -FilePath $pythonCmd -ArgumentList "-m", "uvicorn", "services.orchestrator.api:app", "--host", "127.0.0.1", "--port", "8000" -WorkingDirectory $scriptDir -PassThru -NoNewWindow

Write-Host "[2/2] Starting Desktop Frontend on http://localhost:1420..." -ForegroundColor Green
$frontend = Start-Process -FilePath "cmd.exe" -ArgumentList "/c", "$pkgManager run dev" -WorkingDirectory "$scriptDir\apps\desktop" -PassThru -NoNewWindow

Write-Host "===================================================" -ForegroundColor Cyan
Write-Host "  ARE is running!" -ForegroundColor Cyan
Write-Host "  - Web UI: http://localhost:1420" -ForegroundColor Yellow
Write-Host "  - API Backend: http://127.0.0.1:8000" -ForegroundColor Yellow
Write-Host "  - Swagger Docs: http://127.0.0.1:8000/docs" -ForegroundColor Yellow
Write-Host "  Press Ctrl+C to stop all services." -ForegroundColor Cyan
Write-Host "===================================================" -ForegroundColor Cyan

try {
    while (-not $backend.HasExited -and -not $frontend.HasExited) {
        Start-Sleep -Seconds 1
    }
} finally {
    Write-Host "`nStopping ARE services..." -ForegroundColor Yellow
    if ($backend -and -not $backend.HasExited) { Stop-Process -Id $backend.Id -Force -ErrorAction SilentlyContinue }
    if ($frontend -and -not $frontend.HasExited) { Stop-Process -Id $frontend.Id -Force -ErrorAction SilentlyContinue }
    Write-Host "All services stopped." -ForegroundColor Green
}
