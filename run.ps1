# ARE (Agentic Research Engine) runner for Windows PowerShell 5.1 and PowerShell 7.
# Starts the FastAPI backend (:8000) and the Vite desktop UI (:1420).
#
#   ./run.ps1             check, then start both servers and open the app
#   ./run.ps1 -Check      only report what is installed and what is missing
#   ./run.ps1 -Install    install missing Python and npm packages first (your choice; nothing installs without it)
#   ./run.ps1 -NoBrowser  do not open the browser
#
# Python: set ARE_PYTHON to pick an interpreter; otherwise the first of .venv, venv, `py -3.11` and `python` that
# has the backend's packages is used.

param(
    [switch]$Check,
    [switch]$Install,
    [switch]$NoBrowser
)

$ErrorActionPreference = "Continue"     # native tools write to stderr; Stop would turn that into a failure in PS 5.1
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

function Say($text, $color = "Gray") { Write-Host $text -ForegroundColor $color }
function Ok($text) { Write-Host "  [ok]      $text" -ForegroundColor Green }
function Warn($text) { Write-Host "  [missing] $text" -ForegroundColor Yellow }
function Bad($text) { Write-Host "  [needed]  $text" -ForegroundColor Red }

Say "==================================================" Cyan
Say "  ARE: Agentic Research Engine" Cyan
Say "==================================================" Cyan

# ─── Python ─────────────────────────────────────────────────────────────────
$required = @("fastapi", "uvicorn", "duckdb", "pyarrow", "pandas", "jinja2", "markdown_it", "docx", "matplotlib")
$optional = [ordered]@{
    "sentence_transformers" = "workspace map uses a local model (otherwise word overlap)"
    "umap"                  = "workspace map layout (otherwise PCA)"
    "lancedb"               = "workspace map vector cache"
}
$requirementFiles = @("services/orchestrator/requirements.txt", "services/data/requirements.txt",
                      "services/intake/requirements.txt", "services/embeddings/requirements.txt",
                      "services/reports/requirements.txt")

function Resolve-Python($cmd, $cmdArgs) {
    try {
        $exe = & $cmd @cmdArgs -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $exe) { return $exe.Trim() }
    } catch { }
    return $null
}

function Missing-Modules($exe, $mods) {
    $list = ($mods | ForEach-Object { "'$_'" }) -join ","
    $code = "import importlib.util as u; print(','.join(m for m in [$list] if u.find_spec(m) is None))"
    $out = & $exe -c $code 2>$null
    if ($LASTEXITCODE -ne 0) { return $mods }
    if (-not $out) { return @() }
    return @($out.Trim().Split(",") | Where-Object { $_ })
}

$candidates = @()
if ($env:ARE_PYTHON) { $candidates += , @($env:ARE_PYTHON, @()) }
foreach ($venv in @(".venv", "venv")) {
    $p = Join-Path $root "$venv\Scripts\python.exe"
    if (Test-Path $p) { $candidates += , @($p, @()) }
}
if (Get-Command py -ErrorAction SilentlyContinue) { $candidates += , @("py", @("-3.11")) }
if (Get-Command python -ErrorAction SilentlyContinue) { $candidates += , @("python", @()) }

$python = $null
$firstPython = $null
foreach ($c in $candidates) {
    $exe = Resolve-Python $c[0] $c[1]
    if (-not $exe) { continue }
    if (-not $firstPython) { $firstPython = $exe }
    if ((Missing-Modules $exe @("fastapi", "uvicorn", "duckdb")).Count -eq 0) { $python = $exe; break }
}
if (-not $python) { $python = $firstPython }

Say "`nPython" White
if (-not $python) {
    Bad "no Python found. Install Python 3.11 and run again (or set ARE_PYTHON)."
    exit 1
}
Ok $python
$missing = Missing-Modules $python $required
if ($missing.Count -gt 0 -and $Install) {
    Say "  installing the backend's Python packages into $python ..." Cyan
    foreach ($f in $requirementFiles) {
        if (Test-Path $f) { & $python -m pip install -r $f }
    }
    & $python -m pip install fastapi "uvicorn[standard]" duckdb pyarrow pandas jinja2 markdown-it-py python-docx matplotlib
    $missing = Missing-Modules $python $required
}
foreach ($m in $required) { if ($missing -contains $m) { Bad "Python package: $m" } }
if ($missing.Count -eq 0) { Ok "backend packages ($($required -join ', '))" }
$optMissing = Missing-Modules $python @($optional.Keys)
foreach ($k in $optional.Keys) {
    if ($optMissing -contains $k) { Warn "$k : $($optional[$k])" }
}

# ─── Node and the desktop app ───────────────────────────────────────────────
Say "`nDesktop app" White
$node = Get-Command node -ErrorAction SilentlyContinue
$nodeModules = Join-Path $root "apps\desktop\node_modules"
# Use the manager that installed node_modules (or whose lockfile is present); npm otherwise
$pkg = "npm"
$pnpmUsed = (Test-Path (Join-Path $nodeModules ".pnpm")) -or (Test-Path (Join-Path $root "apps\desktop\pnpm-lock.yaml")) -or
            (Test-Path (Join-Path $root "pnpm-lock.yaml"))
if ($pnpmUsed -and (Get-Command pnpm -ErrorAction SilentlyContinue)) { $pkg = "pnpm" }
$frontendOk = $true
if (-not $node) { Bad "Node.js 20 or newer"; $frontendOk = $false } else { Ok "node $(node -v) ($pkg)" }
if ($node -and -not (Test-Path $nodeModules)) {
    if ($Install) {
        Say "  installing the desktop app's packages ..." Cyan
        Push-Location (Join-Path $root "apps\desktop"); & cmd.exe /c "$pkg install"; Pop-Location
    }
    if (-not (Test-Path $nodeModules)) { Bad "apps\desktop\node_modules (run ./run.ps1 -Install)"; $frontendOk = $false }
}
if ($frontendOk -and (Test-Path $nodeModules)) { Ok "apps\desktop\node_modules" }

# ─── Optional parts ─────────────────────────────────────────────────────────
Say "`nOptional" White
$engine = if ($env:ARE_CONTAINER_ENGINE) { $env:ARE_CONTAINER_ENGINE } else { "podman" }
if (Get-Command $engine -ErrorAction SilentlyContinue) {
    $null = & $engine info 2>$null
    if ($LASTEXITCODE -eq 0) { Ok "$engine (sandbox for paper blocks and pack tools)" }
    else { Warn "$engine is installed but not running (podman machine start); tools and blocks cannot run" }
} else { Warn "$engine : sandbox for paper blocks and pack tools" }
$agy = Get-Command agy -ErrorAction SilentlyContinue
if ($agy -or (Test-Path (Join-Path $env:LOCALAPPDATA "agy\bin\agy.exe"))) { Ok "agy (planning, research, Find online)" }
else { Warn "agy : the agents fall back to Claude (API key) or Ollama" }
if (Get-Command ollama -ErrorAction SilentlyContinue) { Ok "ollama (local model fallback)" } else { Warn "ollama : local model fallback" }
$hub = if ($env:HF_HOME) { Join-Path $env:HF_HOME "hub" } else { Join-Path $env:USERPROFILE ".cache\huggingface\hub" }
if (Test-Path (Join-Path $hub "models--sentence-transformers--all-MiniLM-L6-v2")) { Ok "all-MiniLM-L6-v2 in the local model cache (workspace map)" }
else { Warn "all-MiniLM-L6-v2 not cached: the workspace map uses word overlap" }

$ready = ($missing.Count -eq 0) -and $frontendOk
if ($Check) {
    if ($ready) { Say "`nReady to run: ./run.ps1" Green } else { Say "`nNot ready: run ./run.ps1 -Install" Yellow }
    exit 0
}
if (-not $ready) {
    Say "`nSomething required is missing (above). Run ./run.ps1 -Install to install it." Red
    exit 1
}

# ─── Start ──────────────────────────────────────────────────────────────────
# Free the ports, but only from an earlier ARE run (python or node), never another program
foreach ($port in 8000, 1420) {
    $owners = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
              Select-Object -ExpandProperty OwningProcess -Unique
    foreach ($procId in $owners) {
        $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
        if ($proc -and $proc.Id -ne $PID -and $proc.ProcessName -match '^(python|pythonw|py|node)$') {
            Say "Stopping an earlier ARE process on port $port ($($proc.ProcessName) $procId)" Yellow
            Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
        } elseif ($proc) {
            Say "Port $port is used by $($proc.ProcessName) ($procId); stop it and run again." Red
            exit 1
        }
    }
}

function Wait-Url($url, $seconds, $proc = $null) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline) {
        if ($proc -and $proc.HasExited) { return $false }     # it crashed: no point waiting
        try { $null = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 3; return $true } catch { Start-Sleep -Milliseconds 700 }
    }
    return $false
}

# The backend first: it takes a few seconds to load, and the app's /api calls fail until it answers
Say "`nStarting the backend on http://127.0.0.1:8000 (this takes a few seconds) ..." Green
$started = Get-Date
$backend = Start-Process -FilePath $python -ArgumentList "-m", "uvicorn", "services.orchestrator.api:app", "--host", "127.0.0.1", "--port", "8000" `
    -WorkingDirectory $root -PassThru -NoNewWindow
$apiUp = Wait-Url "http://127.0.0.1:8000/docs" 120 $backend
if (-not $apiUp) {
    if ($backend.HasExited) { Say "The backend stopped while starting; its error is above." Red }
    else { Say "The backend did not answer within 120 s; its output is above." Red; & taskkill /PID $backend.Id /T /F 2>$null | Out-Null }
    exit 1
}
Say ("Backend ready in {0:N0} s." -f ((Get-Date) - $started).TotalSeconds) Green

Say "Starting the desktop app on http://localhost:1420 ..." Green
$frontend = Start-Process -FilePath "cmd.exe" -ArgumentList "/c", "$pkg run dev" -WorkingDirectory (Join-Path $root "apps\desktop") -PassThru -NoNewWindow
$uiUp = Wait-Url "http://localhost:1420" 60 $frontend
Say "==================================================" Cyan
Say "  API:      http://127.0.0.1:8000  (docs: /docs)" Yellow
if ($uiUp) { Say "  App:      http://localhost:1420" Yellow } else { Say "  App did not answer within 60 s; see its output above" Red }
Say "  Ctrl+C stops both." Cyan
Say "==================================================" Cyan
if ($apiUp -and $uiUp -and -not $NoBrowser) { Start-Process "http://localhost:1420" }

try {
    while (-not $backend.HasExited -and -not $frontend.HasExited) { Start-Sleep -Seconds 1 }
} finally {
    Say "`nStopping ARE ..." Yellow
    foreach ($p in @($backend, $frontend)) {
        if ($p -and -not $p.HasExited) {
            # the dev server runs under cmd.exe: stop the whole tree
            & taskkill /PID $p.Id /T /F 2>$null | Out-Null
        }
    }
    Say "Stopped." Green
}
