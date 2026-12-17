# Windows 11 local relay launcher, requires Python 3
[CmdletBinding()]
param([ValidateRange(1024,65535)][int]$Port=8080)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$state = Join-Path $env:LOCALAPPDATA "EastmoneyChatGPT"
New-Item -ItemType Directory -Path $state -Force | Out-Null
$tokenFile = Join-Path $state "relay-token.txt"
$confFile = Join-Path $state "render-env.txt"
$relayOut = Join-Path $state "relay-stdout.log"
$relayErr = Join-Path $state "relay-stderr.log"
$tunnelOut = Join-Path $state "tunnel-stdout.log"
$tunnelErr = Join-Path $state "tunnel-stderr.log"

$py=Get-Command py -ErrorAction SilentlyContinue
$pythonArgs=@("-3")
if (-not $py) {
    $py=Get-Command python -ErrorAction SilentlyContinue
    $pythonArgs=@()
}
if (-not $py) {
    throw "Python 3 未安装。请安装 Python 3.12+，勾选 Add to PATH。"
}
$pythonExe=$py.Source
Push-Location $here
$relayProcess=$null
$tunnelProcess=$null
try {
    Write-Host "[1/5] 安装 Python 依赖 httpx ..." -ForegroundColor Cyan
    & $pythonExe @pythonArgs -m pip install --disable-pip-version-check "httpx>=0.27,<1"
    if ($LASTEXITCODE -ne 0) { throw "依赖安装失败。请检查网络和 pip。" }

    if (-not (Test-Path $tokenFile)) {
        $random=New-Object byte[] 32
        $rng=[System.Security.Cryptography.RandomNumberGenerator]::Create()
        try { $rng.GetBytes($random) } finally { $rng.Dispose() }
        $token=[Convert]::ToBase64String($random).TrimEnd("=").Replace("+","-").Replace("/","_")
        [System.IO.File]::WriteAllText($tokenFile,$token,[System.Text.Encoding]::UTF8)
    }
    $token=[System.IO.File]::ReadAllText($tokenFile).Trim()
    if ($token.Length -lt 24) { throw "令牌文件不合法：$tokenFile" }

    Write-Host "[2/5] 启动 127.0.0.1:$Port ..." -ForegroundColor Cyan
    $env:CN_RELAY_TOKEN=$token
    $env:PORT="$Port"
    $env:BIND_HOST="127.0.0.1"
    $argsForPython=@() + $pythonArgs + @("-u","cn_relay.py")
    $relayProcess=Start-Process -FilePath $pythonExe -ArgumentList $argsForPython -WorkingDirectory $here -PassThru -WindowStyle Hidden -RedirectStandardOutput $relayOut -RedirectStandardError $relayErr
    $ready=$false
    for($i=0; $i -lt 20; $i++) {
        if ($relayProcess.HasExited) { throw "代理启动失败，检查日志：$relayErr" }
        try {
            $health=Invoke-RestMethod -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 2
            if($health.status -eq "ok") { $ready=$true; break }
        } catch { Start-Sleep -Milliseconds 500 }
    }
    if(-not $ready) { throw "代理未就绪。检查 $relayErr，或端口 $Port 是否被占用。" }

    Write-Host "[3/5] 测试本机东方财富行情 ..." -ForegroundColor Cyan
    $probe="http://127.0.0.1:$Port/v1/quote?secid=0.002242&fields=f43%2Cf57%2Cf58"
    try {
        $sample=Invoke-RestMethod -Uri $probe -Headers @{Authorization=("Bearer "+$token)} -TimeoutSec 32
        if($sample.rc -ne 0 -or $sample.data.f57 -ne "002242" -or !$sample.data.f43) { throw "返回字段异常" }
        Write-Host ("成功取得 {0}（002242）的原始价格字段 {1}" -f $sample.data.f58,$sample.data.f43) -ForegroundColor Green
    } catch {
        throw "本机无法取得东方财富数据，尚未开启隧道。错误：$($_.Exception.Message)"
    }

    Write-Host "[4/5] 准备 Cloudflare Tunnel ..." -ForegroundColor Cyan
    $toolsDir=Join-Path $state "tools"
    New-Item -ItemType Directory -Force -Path $toolsDir | Out-Null
    $cloudflared=Join-Path $toolsDir "cloudflared.exe"
    $installed=Get-Command cloudflared -ErrorAction SilentlyContinue
    if ($installed) {
        $cloudflared=$installed.Source
    } elseif (-not (Test-Path $cloudflared)) {
        if (-not [Environment]::Is64BitOperatingSystem) { throw "目前仅支持 64 位 Windows。" }
        $official="https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
        Write-Host "从 Cloudflare 官方 GitHub Releases 下载 cloudflared ..."
        Invoke-WebRequest -Uri $official -OutFile $cloudflared -UseBasicParsing
    }
    if(-not (Test-Path $cloudflared)){ throw "cloudflared 未找到；请从 Cloudflare 官方网站安装。" }

    Write-Host "[5/5] 开启 HTTPS 临时隧道 ..." -ForegroundColor Cyan
    $tunnelProcess=Start-Process -FilePath $cloudflared -ArgumentList @("tunnel","--url","http://127.0.0.1:$Port") -WorkingDirectory $here -PassThru -WindowStyle Hidden -RedirectStandardError $tunnelErr -RedirectStandardOutput $tunnelOut
    $url=$null
    for($i=0; $i -lt 60; $i++) {
        if ($tunnelProcess.HasExited) { throw "隧道进程退出，检查日志：$tunnelErr" }
        $combined=""
        if(Test-Path $tunnelErr){$combined += [System.IO.File]::ReadAllText($tunnelErr)}
        if(Test-Path $tunnelOut){$combined += [System.IO.File]::ReadAllText($tunnelOut)}
        $match=[regex]::Match($combined,'https://[a-z0-9-]+\.trycloudflare\.com')
        if($match.Success){$url=$match.Value; break}
        Start-Sleep -Seconds 1
    }
    if(-not $url){throw "未获得 Cloudflare 公网地址，请检查 $tunnelErr。如已有 cloudflared config.yaml 请先移开。"}

    $settings=@("CN_RELAY_BASE_URL=$url","CN_RELAY_TOKEN=$token") -join [Environment]::NewLine
    [System.IO.File]::WriteAllText($confFile,$settings,[System.Text.Encoding]::UTF8)
    Write-Host ""
    Write-Host "================= 启动成功 =================" -ForegroundColor Green
    Write-Host "请在 Render Environment 中添加："
    Write-Host ("CN_RELAY_BASE_URL = " + $url) -ForegroundColor Cyan
    Write-Host ("CN_RELAY_TOKEN    = " + $token) -ForegroundColor Cyan
    Write-Host "Render: https://dashboard.render.com/web/srv-dchpcm9ksfps73a1c7r0"
    Write-Host "本地配置包含密钥，请勿上传到 GitHub：" $confFile
    Write-Host "保持电脑和本窗口运行；关闭窗口将停止服务。"
    Write-Host "临时隧道重新启动后地址可能变化，需要更新 Render URL。"
    Write-Host "============================================"
    while($true) {
        Start-Sleep -Seconds 2
        if ($relayProcess.HasExited) { throw "代理进程退出：$relayErr" }
        if ($tunnelProcess.HasExited) { throw "隧道退出：$tunnelErr" }
    }
} finally {
    Write-Host "关闭本机代理和隧道 ..." -ForegroundColor Yellow
    if($tunnelProcess -and -not $tunnelProcess.HasExited) { Stop-Process -Id $tunnelProcess.Id -Force -ErrorAction SilentlyContinue }
    if($relayProcess -and -not $relayProcess.HasExited) { Stop-Process -Id $relayProcess.Id -Force -ErrorAction SilentlyContinue }
    Pop-Location
}
