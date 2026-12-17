# Windows PowerShell 5.1 compatible, ASCII-only local market relay launcher.
# Run from the unpacked repository via run_local_relay.cmd.
[CmdletBinding()]
param([ValidateRange(1024,65535)][int]$Port=8080)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $MyInvocation.MyCommand.Path
$state = Join-Path $env:LOCALAPPDATA "EastmoneyChatGPT"
New-Item -ItemType Directory -Path $state -Force | Out-Null

$tokenFile = Join-Path $state "relay-token.txt"
$configFile = Join-Path $state "render-env.txt"
$relayStdout = Join-Path $state "relay-stdout.log"
$relayStderr = Join-Path $state "relay-stderr.log"
$tunnelStdout = Join-Path $state "tunnel-stdout.log"
$tunnelStderr = Join-Path $state "tunnel-stderr.log"

# Cloudflared keeps log files open. File.ReadAllText() uses non-sharing access on
# Windows PowerShell 5.1 and fails while the child process is writing.
function Read-SharedText([string]$Path) {
    if (-not [System.IO.File]::Exists($Path)) { return "" }
    $handle = $null
    $reader = $null
    try {
        $handle = [System.IO.File]::Open(
            $Path,
            [System.IO.FileMode]::Open,
            [System.IO.FileAccess]::Read,
            [System.IO.FileShare]::ReadWrite
        )
        $reader = New-Object System.IO.StreamReader($handle, [System.Text.Encoding]::UTF8, $true)
        return $reader.ReadToEnd()
    } catch [System.IO.IOException] {
        return ""
    } finally {
        if ($null -ne $reader) { $reader.Dispose() }
        elseif ($null -ne $handle) { $handle.Dispose() }
    }
}

$relay = $null
$tunnel = $null
Push-Location $repo
try {
    Write-Host "[1/5] Locating Python and installing dependencies..." -ForegroundColor Cyan
    $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($launcher) {
        $pythonExe = (& $launcher.Source -3 -c "import sys; print(sys.executable)") | Select-Object -Last 1
    } else {
        $launcher = Get-Command python.exe -ErrorAction SilentlyContinue
        if (-not $launcher) {
            throw "Python 3 was not found. Install Python 3.12+ and enable Add to PATH."
        }
        $pythonExe = (& $launcher.Source -c "import sys; print(sys.executable)") | Select-Object -Last 1
    }
    if ($LASTEXITCODE -ne 0 -or -not $pythonExe -or -not (Test-Path $pythonExe)) {
        throw "Could not locate a working Python interpreter. Check the Python installation."
    }
    & $pythonExe -m pip install --disable-pip-version-check "httpx>=0.27,<1"
    if ($LASTEXITCODE -ne 0) {
        throw "pip install failed. Check your Python installation and internet connection."
    }

    if (-not (Test-Path $tokenFile)) {
        $bytes = New-Object byte[] 32
        $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
        $generated = [Convert]::ToBase64String($bytes).TrimEnd("=").Replace("+","-").Replace("/","_")
        [System.IO.File]::WriteAllText($tokenFile,$generated,[System.Text.Encoding]::ASCII)
    }
    $token = [System.IO.File]::ReadAllText($tokenFile).Trim()
    if ($token.Length -lt 24) { throw "Invalid token file: $tokenFile" }

    Write-Host "[2/5] Starting local proxy on 127.0.0.1:$Port..." -ForegroundColor Cyan
    $env:CN_RELAY_TOKEN = $token
    $env:PORT = "$Port"
    $env:BIND_HOST = "127.0.0.1"
    $relay = Start-Process -FilePath $pythonExe -ArgumentList @("-u","cn_relay.py") -WorkingDirectory $repo -WindowStyle Hidden -PassThru -RedirectStandardOutput $relayStdout -RedirectStandardError $relayStderr
    $healthy = $false
    for ($i=0; $i -lt 25; $i++) {
        if ($relay.HasExited) { throw "Local proxy exited. Read: $relayStderr" }
        try {
            $check = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 2
            if ($check.status -eq "ok") { $healthy = $true; break }
        } catch {
            Start-Sleep -Milliseconds 500
        }
    }
    if (-not $healthy) { throw "Local proxy did not start. Check: $relayStderr" }

    Write-Host "[3/5] Testing the upstream Eastmoney API..." -ForegroundColor Cyan
    $probe = "http://127.0.0.1:$Port/v1/quote?secid=0.002242&fields=f43%2Cf57%2Cf58"
    try {
        $quote = Invoke-RestMethod -Uri $probe -Headers @{ Authorization = ("Bearer " + $token) } -TimeoutSec 40
        if ($quote.rc -ne 0 -or $quote.data.f57 -ne "002242" -or -not $quote.data.f43) {
            throw "Upstream returned unexpected data"
        }
        Write-Host ("API OK: {0} (002242), unscaled field f43={1}" -f $quote.data.f58,$quote.data.f43) -ForegroundColor Green
    } catch {
        throw "Eastmoney API cannot be reached from this PC. No tunnel was opened. Details: $($_.Exception.Message)"
    }

    Write-Host "[4/5] Installing Cloudflare tunnel client if needed..." -ForegroundColor Cyan
    $tools = Join-Path $state "tools"
    New-Item -ItemType Directory -Path $tools -Force | Out-Null
    $cloudflared = Join-Path $tools "cloudflared.exe"
    $found = Get-Command cloudflared.exe -ErrorAction SilentlyContinue
    if ($found) {
        $cloudflared = $found.Source
    } elseif (-not (Test-Path $cloudflared)) {
        if (-not [Environment]::Is64BitOperatingSystem) { throw "This launcher requires 64-bit Windows." }
        $download = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
        Write-Host "Downloading cloudflared from the official GitHub releases..."
        Invoke-WebRequest -Uri $download -OutFile $cloudflared -UseBasicParsing
    }
    if (-not (Test-Path $cloudflared)) {
        throw "cloudflared not found. Install it from the Cloudflare website and retry."
    }

    Write-Host "[5/5] Starting Cloudflare temporary HTTPS tunnel..." -ForegroundColor Cyan
    $tunnel = Start-Process -FilePath $cloudflared -ArgumentList @("tunnel","--url","http://127.0.0.1:$Port") -WorkingDirectory $repo -WindowStyle Hidden -PassThru -RedirectStandardOutput $tunnelStdout -RedirectStandardError $tunnelStderr
    $publicUrl = $null
    for ($i=0; $i -lt 60; $i++) {
        if ($tunnel.HasExited) { throw "cloudflared exited. Read: $tunnelStderr" }
        $logs = ""
        $logs += Read-SharedText $tunnelStderr
        $logs += Read-SharedText $tunnelStdout
        $match = [regex]::Match($logs,"https://[a-z0-9-]+\.trycloudflare\.com")
        if ($match.Success) { $publicUrl = $match.Value; break }
        Start-Sleep -Seconds 1
    }
    if (-not $publicUrl) {
        throw "No tunnel URL was generated. Check: $tunnelStderr"
    }
    $lines = @("CN_RELAY_BASE_URL=$publicUrl","CN_RELAY_TOKEN=$token")
    [System.IO.File]::WriteAllLines($configFile,$lines,[System.Text.Encoding]::ASCII)

    Write-Host ""
    Write-Host "=========== LOCAL RELAY STARTED ===========" -ForegroundColor Green
    Write-Host "Add the following environment variables in Render:"
    Write-Host ("CN_RELAY_BASE_URL = " + $publicUrl) -ForegroundColor Cyan
    Write-Host ("CN_RELAY_TOKEN    = " + $token) -ForegroundColor Cyan
    Write-Host "Render settings: https://dashboard.render.com/web/srv-dchpcm9ksfps73a1c7r0"
    Write-Host ("Private config file: " + $configFile)
    Write-Host "Keep this window open. Do not share your token."
    Write-Host "Quick tunnel URLs change after a restart."
    Write-Host "==========================================="
    while ($true) {
        Start-Sleep -Seconds 2
        if ($relay.HasExited) { throw "Local proxy stopped. See: $relayStderr" }
        if ($tunnel.HasExited) { throw "Tunnel stopped. See: $tunnelStderr" }
    }
} finally {
    Write-Host "Stopping local proxy and tunnel..." -ForegroundColor Yellow
    if ($tunnel -and -not $tunnel.HasExited) {
        Stop-Process -Id $tunnel.Id -Force -ErrorAction SilentlyContinue
    }
    if ($relay -and -not $relay.HasExited) {
        Stop-Process -Id $relay.Id -Force -ErrorAction SilentlyContinue
    }
    Pop-Location
}
