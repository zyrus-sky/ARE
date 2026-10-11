# Put ARE online through a Cloudflare Tunnel (docs/remote-access.md).
#
#   ./tunnel.ps1                          quick tunnel: a random https://<words>.trycloudflare.com address, protected by
#                                         a password this script makes (no Cloudflare account needed)
#   ./tunnel.ps1 -Password "..."          the same, with this password for this run
#   ./tunnel.ps1 -SavePassword            save a fixed password (asked twice, hidden; stored encrypted for your Windows
#                                         account only); later runs use it. -ForgetPassword goes back to random ones
#   ./tunnel.ps1 -Hostname are.example.io your own domain on Cloudflare, protected by Cloudflare Access
#   ./tunnel.ps1 -Built                   faster for remote use: build the app (npm run build) and tunnel to the backend,
#                                         which serves it on http://localhost:8000 (-NoBuild reuses the last build)
#   ./tunnel.ps1 -Stop                    stop a tunnel whose window was closed, and turn remote access off
#
# ARE has no login of its own: through the API anyone could read files on this PC by path, delete data and use your
# agy and Claude accounts. So the tunnel only stays up once the script has checked that an anonymous visitor is
# turned away. The tunnel forwards to the desktop app on http://localhost:1420, which passes /api to the backend
# (with -Built, to the backend itself); start ARE first (./run.ps1). Local use on this PC never needs the password.

param(
    [string]$Hostname,
    [string]$Password,
    [string]$TunnelName = "are",
    [string]$User = "are",
    [switch]$SavePassword,
    [switch]$ForgetPassword,
    [switch]$Built,
    [switch]$NoBuild,
    [switch]$Stop
)

$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
function Say($text, $color = "Gray") { Write-Host $text -ForegroundColor $color }

$dataDir = Join-Path $root "data\tunnel"
$pwFile = Join-Path $dataDir "password.json"            # the active gate (removed when the tunnel stops)
# the dev server (Vite, which proxies /api), or with -Built the backend serving apps/desktop/dist; both check the password
$port = if ($Built) { 8000 } else { 1420 }
$origin = "http://localhost:$port"
$savedFile = Join-Path $dataDir "saved-password.txt"    # the fixed password, encrypted with Windows DPAPI

function Plain($secure) { (New-Object System.Net.NetworkCredential("", $secure)).Password }

function Stop-Leftovers {
    # tunnels this script started earlier whose window was closed instead of stopped with Ctrl+C
    $mine = Get-CimInstance Win32_Process -Filter "Name='cloudflared.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -match '--url http://localhost:(1420|8000)' -or $_.CommandLine -match "\.cloudflared\\$TunnelName\.yml" }
    foreach ($p in $mine) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
    return @($mine).Count
}

if ($Stop) {
    $n = Stop-Leftovers
    if (Test-Path $pwFile) { Remove-Item $pwFile -Force }
    Say "Stopped $n tunnel process(es); remote access is off." Green
    exit 0
}

# ─── a fixed password ───────────────────────────────────────────────────────
if ($ForgetPassword) {
    if (Test-Path $savedFile) { Remove-Item $savedFile -Force }
    Say "Saved password removed: each tunnel gets a new random password again." Green
    exit 0
}
if ($SavePassword) {
    $first = Read-Host "New tunnel password (at least 12 characters)" -AsSecureString
    $again = Read-Host "Type it again" -AsSecureString
    $p1 = Plain $first
    if ($p1 -ne (Plain $again)) { Say "The two entries differ; nothing saved." Red; exit 1 }
    if ($p1.Length -lt 12) { Say "Use at least 12 characters; nothing saved." Red; exit 1 }
    New-Item -ItemType Directory -Force -Path $dataDir | Out-Null
    # DPAPI: only this Windows account on this PC can decrypt it
    $first | ConvertFrom-SecureString | Set-Content -Path $savedFile -Encoding ascii
    Say "Saved. ./tunnel.ps1 now uses this password (user name: $User)." Green
    exit 0
}

# ─── cloudflared and ARE ────────────────────────────────────────────────────
$cf = Get-Command cloudflared -ErrorAction SilentlyContinue
$exe = if ($cf) { $cf.Source } else {
    @("$env:ProgramFiles\cloudflared\cloudflared.exe", "${env:ProgramFiles(x86)}\cloudflared\cloudflared.exe") |
        Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $exe) { Say "cloudflared is not installed: winget install --id Cloudflare.cloudflared" Red; exit 1 }
if ($Built -and -not $NoBuild) {
    Say "Building the app (npm run build) ..." Green
    Push-Location (Join-Path $root "apps\desktop")
    & cmd.exe /c "npm run build"
    $built = $LASTEXITCODE -eq 0
    Pop-Location
    if (-not $built) { Say "The build failed (above); nothing was put online." Red; exit 1 }
}
if ($Built -and -not (Test-Path (Join-Path $root "apps\desktop\dist\index.html"))) {
    Say "There is no build yet: run without -NoBuild, or npm run build in apps\desktop." Red; exit 1
}
try { $null = Invoke-WebRequest -Uri $origin -UseBasicParsing -TimeoutSec 5 }
catch {
    $what = if ($Built) { "The backend is not answering on $origin" } else { "ARE is not running on $origin" }
    Say "$what. Start it first: ./run.ps1" Red; exit 1
}

function Status($url, $cred) {
    # status code (and redirect target) of a request through the tunnel, without following redirects
    $curlArgs = @("-s", "-o", "NUL", "-m", "10", "-w", "%{http_code} %{redirect_url}")
    if ($cred) { $curlArgs += @("-u", $cred) }
    $out = & curl.exe @curlArgs $url 2>$null
    return "$out".Trim()
}

$proc = $null
if ((Stop-Leftovers) -gt 0) { Say "Stopped a tunnel left running by an earlier run." Yellow }

try {
    # ARE's own password gate: every request through any tunnel needs it (vite.config.ts)
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $shownPassword = $null
    if (-not $Password -and (Test-Path $savedFile)) {
        try {
            $Password = Plain (ConvertTo-SecureString -String (Get-Content $savedFile -Raw).Trim())
            $shownPassword = "your saved password"
        } catch {
            Say "The saved password could not be read (saved by another Windows account?); using a random one." Yellow
        }
    }
    if (-not $Password) {
        $alphabet = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        $bytes = New-Object byte[] 20
        $rng.GetBytes($bytes)
        $Password = -join ($bytes | ForEach-Object { $alphabet[$_ % $alphabet.Length] })
    }
    if (-not $shownPassword) { $shownPassword = $Password }
    $saltBytes = New-Object byte[] 16
    $rng.GetBytes($saltBytes)
    $salt = -join ($saltBytes | ForEach-Object { $_.ToString("x2") })
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $hash = -join ($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($salt + $Password)) | ForEach-Object { $_.ToString("x2") })
    New-Item -ItemType Directory -Force -Path $dataDir | Out-Null
    "{`"salt`": `"$salt`", `"sha256`": `"$hash`"}" | Set-Content -Path $pwFile -Encoding ascii

    if (-not $Hostname) {
        # ─── quick tunnel ───────────────────────────────────────────────────
        $log = Join-Path $dataDir "cloudflared.log"
        if (Test-Path $log) { Remove-Item $log -Force }
        Say "Starting a quick tunnel ..." Green
        # Host header rewritten to localhost so Vite's host check accepts it; Cloudflare's cf-* headers still mark
        # every tunnel request, which is what the password gate keys on.
        $proc = Start-Process -FilePath $exe -PassThru -WindowStyle Hidden -RedirectStandardError $log `
            -ArgumentList "tunnel", "--no-autoupdate", "--url", $origin, "--http-host-header", "localhost:$port"
        $url = $null
        $deadline = (Get-Date).AddSeconds(45)
        while (-not $url -and (Get-Date) -lt $deadline -and -not $proc.HasExited) {
            Start-Sleep -Seconds 1
            if (Test-Path $log) {
                $m = Select-String -Path $log -Pattern "https://[a-z0-9-]+\.trycloudflare\.com" | Select-Object -First 1
                if ($m) { $url = $m.Matches[0].Value }
            }
        }
        if (-not $url) { Say "cloudflared did not give an address; see $log" Red; exit 1 }

        # the gate must turn away an anonymous visitor and let the password in
        $anon = ""; $authed = ""
        $deadline = (Get-Date).AddSeconds(90)
        while ((Get-Date) -lt $deadline) {
            $anon = Status "$url/" $null
            if ($anon -match "^(401|403|200)") { break }       # anything else: the new address is not live yet
            Start-Sleep -Seconds 3
        }
        $authed = Status "$url/" "${User}:$Password"
        if ($anon -notmatch "^401" -or $authed -notmatch "^200") {
            Say "Stopping: the password gate is not working as it should (anonymous: '$anon', with password: '$authed')." Red
            $gate = if ($Built) { "services/orchestrator/webapp.py" } else { "apps/desktop/vite.config.ts" }
            Say "Make sure ARE was started after the latest $gate (restart ./run.ps1)." Yellow
            exit 1
        }
        Say "==================================================" Cyan
        Say "  ARE is online at $url" Yellow
        Say "  User name: $User" Yellow
        Say "  Password:  $shownPassword" Yellow
        Say "  The address changes every time the tunnel starts. Share it only with people you trust:" Cyan
        Say "  they get full use of ARE. Ctrl+C stops the tunnel (ARE keeps running locally)." Cyan
        Say "==================================================" Cyan
    } else {
        # ─── named tunnel on your domain + Cloudflare Access ────────────────
        if (-not (Test-Path (Join-Path $env:USERPROFILE ".cloudflared\cert.pem"))) {
            Say "First log in to Cloudflare and pick your domain: cloudflared tunnel login" Yellow
            exit 1
        }
        $cfDir = Join-Path $env:USERPROFILE ".cloudflared"
        $list = & $exe tunnel list --output json 2>$null | Out-String
        $tunnel = $null
        if ($list.Trim()) { $tunnel = ($list | ConvertFrom-Json) | Where-Object { $_.name -eq $TunnelName } | Select-Object -First 1 }
        if (-not $tunnel) {
            Say "Creating the tunnel '$TunnelName' ..." Cyan
            & $exe tunnel create $TunnelName
            $tunnel = (& $exe tunnel list --output json 2>$null | Out-String | ConvertFrom-Json) |
                      Where-Object { $_.name -eq $TunnelName } | Select-Object -First 1
            if (-not $tunnel) { Say "Could not create the tunnel." Red; exit 1 }
        }
        $creds = Join-Path $cfDir "$($tunnel.id).json"
        if (-not (Test-Path $creds)) { Say "The tunnel's credentials are missing ($creds)." Red; exit 1 }
        Say "Routing $Hostname to the tunnel ..." Cyan
        & $exe tunnel route dns $TunnelName $Hostname 2>&1 | ForEach-Object { Say "  $_" }
        $config = Join-Path $cfDir "$TunnelName.yml"
        @"
tunnel: $($tunnel.id)
credentials-file: $creds
ingress:
  - hostname: $Hostname
    service: $origin
    originRequest:
      httpHostHeader: localhost:$port
  - service: http_status:404
"@ | Set-Content -Path $config -Encoding ascii
        Say "Starting the tunnel ..." Green
        $proc = Start-Process -FilePath $exe -ArgumentList "tunnel", "--no-autoupdate", "--config", "`"$config`"", "run", $TunnelName `
                    -PassThru -WindowStyle Hidden
        $r = ""
        $protected = $false
        $deadline = (Get-Date).AddSeconds(60)
        while ((Get-Date) -lt $deadline -and -not $proc.HasExited) {
            Start-Sleep -Seconds 3
            $r = Status "https://$Hostname/" $null
            if ($r -match "^(301|302|303|307) https://[^/]+\.cloudflareaccess\.com/") { $protected = $true; break }
            if ($r -match "^(200|401|403)") { break }
        }
        if (-not $protected) {
            Say "Stopping: https://$Hostname is not behind Cloudflare Access (got '$r')." Red
            Say "Add an Access application for $Hostname that allows only your email (docs/remote-access.md)." Yellow
            exit 1
        }
        Say "==================================================" Cyan
        Say "  ARE is online at https://$Hostname (Cloudflare Access login first)" Yellow
        Say "  Then ARE asks for user name '$User' and password: $shownPassword" Yellow
        Say "  Ctrl+C stops the tunnel (ARE keeps running locally)." Cyan
        Say "==================================================" Cyan
    }
    while (-not $proc.HasExited) { Start-Sleep -Seconds 1 }
}
finally {
    if ($proc -and -not $proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
    if (Test-Path $pwFile) { Remove-Item $pwFile -Force -ErrorAction SilentlyContinue }   # remote access off again
    Say "Tunnel stopped; remote access is off." Green
}
