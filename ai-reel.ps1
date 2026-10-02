<#
.SYNOPSIS
    AI Reel - one-click starter/stopper (PM2 supervised).
    Double-click Start-AI-Reel.bat, or run: .\ai-reel.ps1 -Action start
#>

param(
    [ValidateSet('start','stop','restart','logs','status')]
    [string]$Action = 'start',

    # Session defaults for a batch, so a run can pick its models without
    # touching the UI. A topic pinned in the UI still overrides these.
    [string]$Model = '',
    [ValidateSet('fast','balanced','high_detail','ultra')]
    [string]$Quality = '',
    [ValidateSet('word','sentence','karaoke')]
    [string]$Caption = ''
)

$BASE_DIR = "H:\AI REEL"
$ECOSYSTEM = "$BASE_DIR\ecosystem.config.js"

# Stores the session defaults in the same database the API and worker read, so
# a topic created a minute later inherits them. Set before the services start:
# the API resolves the default when a topic is created, not at startup.
function Set-SessionDefaults {
    $db = "$BASE_DIR\data\topics.db"
    if (-not (Test-Path $db)) {
        Write-Host "  [!] no database yet at $db, skipping session defaults" -ForegroundColor Yellow
        return
    }
    $env:DB_PATH = $db
    $code = @"
import sys
sys.path.insert(0, r'$BASE_DIR')
from src.db.repository import TopicRepository
repo = TopicRepository(r'$db')
set_default = False
if r'''$Model''':
    repo.set_session_default(repo.DEFAULT_WRITING_MODEL, r'''$Model''')
    print('writing model : ' + r'''$Model''')
    set_default = True
if r'''$Quality''':
    repo.set_session_default(repo.DEFAULT_QUALITY, r'''$Quality''')
    print('image quality : ' + r'''$Quality''')
    set_default = True
if r'''$Caption''':
    repo.set_session_default(repo.DEFAULT_CAPTION_MODE, r'''$Caption''')
    print('caption mode  : ' + r'''$Caption''')
    set_default = True
if not set_default:
    print('no batch overrides given; using the UI defaults')
"@
    $out = "$env:TEMP\ai-reel-defaults-$PID.py"
    Set-Content -LiteralPath $out -Value $code -Encoding UTF8
    try {
        & "$BASE_DIR\venv\Scripts\python.exe" $out
    } catch {
        Write-Host "  [!] could not store batch defaults: $_" -ForegroundColor Yellow
    } finally {
        Remove-Item $out -Force -ErrorAction SilentlyContinue
    }
}

function Test-Port($Port) {
    try {
        $c = New-Object Net.Sockets.TcpClient
        $r = $c.BeginConnect("127.0.0.1", $Port, $null, $null)
        $ok = $r.AsyncWaitHandle.WaitOne(800)
        $c.Close()
        return $ok
    } catch { return $false }
}

function Read-DotEnv($Path) {
    # Parse a .env into a hashtable.
    #
    # Used to hand the Facebook page credentials to n8n, which reads them from
    # its own environment. Quoted values are unwrapped and export lines and
    # comments ignored, so a .env written for pydantic still reads correctly.
    $out = @{}
    if (-not (Test-Path $Path)) { return $out }
    foreach ($line in Get-Content -LiteralPath $Path) {
        $t = $line.Trim()
        if (-not $t -or $t.StartsWith('#') -or -not $t.Contains('=')) { continue }
        $k, $v = $t.Split('=', 2)
        $k = $k.Trim()
        if ($k -notmatch '^[A-Za-z_][A-Za-z0-9_]*$') { continue }
        $v = $v.Trim()
        if ($v.Length -ge 2 -and (($v[0] -eq '"' -and $v[-1] -eq '"') -or ($v[0] -eq "'" -and $v[-1] -eq "'"))) {
            $v = $v.Substring(1, $v.Length - 2)
        }
        $out[$k] = $v
    }
    return $out
}

function Wait-Healthy($Name, $Port, $Seconds, $Path = "/") {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-Port $Port) {
            try {
                $r = Invoke-WebRequest "http://127.0.0.1:$Port$Path" -UseBasicParsing -TimeoutSec 5
                if ($r.StatusCode -lt 500) { Write-Host "  [ok] $Name :$Port" -ForegroundColor Green; return $true }
            } catch { }
        }
        Start-Sleep 3
    }
    Write-Host "  [!!] $Name :$Port did not come up in ${Seconds}s" -ForegroundColor Red
    return $false
}

# Kill stale duplicates: python processes launched from THIS project folder
# outside PM2 (manual uvicorns/workers fighting for the same ports).
# G:\comfy and other folders are never touched.
function Stop-StaleDuplicates {
    $me = $PID
    $victims = Get-CimInstance Win32_Process -Filter "Name='python.exe' or Name='pythonw.exe'" |
        Where-Object { $_.CommandLine -like '*H:\AI REEL*' -and $_.ProcessId -ne $me }
    foreach ($v in $victims) {
        try {
            # Spare PM2's own children: they are reaped by `pm2 delete all` below.
            $parent = (Get-CimInstance Win32_Process -Filter "ProcessId=$($v.ProcessId)").ParentProcessId
            $pname = (Get-CimInstance Win32_Process -Filter "ProcessId=$parent").Name
            if ($pname -like '*pm2*' -or $pname -like '*node*') { continue }
            Write-Host "  Stopping stale duplicate PID $($v.ProcessId): $($v.CommandLine.Substring(0, [Math]::Min(90, $v.CommandLine.Length)))..." -ForegroundColor Yellow
            Stop-Process -Id $v.ProcessId -Force -ErrorAction SilentlyContinue
        } catch { }
    }
}

if (-not (Test-Path $ECOSYSTEM)) {
    Write-Error "Run setup-native.ps1 first!"
    exit 1
}
if (-not (Get-Command pm2 -ErrorAction SilentlyContinue)) {
    Write-Error "PM2 not found. Run: npm install -g pm2"
    exit 1
}

function Wait-ComfyReady($Seconds = 420) {
    # A listening ComfyUI is not a working one.
    #
    # /system_stats answers happily on a server that has no models, and that is
    # exactly the state this pipeline failed in: every graph was rejected with
    # "unet_name not in []" while the health check reported [ok] the whole time.
    # The loaders are asked what they can actually load, so a missing model is
    # reported here by name instead of at the first image.
        # The model field is matched by name, not by taking the first dropdown:
    # UNETLoader also exposes weight_dtype, and checking that would report a
    # missing model on a server that has one.
    $needed = @{ UNETLoader = 'unet_name'; CLIPLoader = 'clip_name'; VAELoader = 'vae_name' }
    $deadline = (Get-Date).AddSeconds($Seconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-Port 8188) {
            try {
                foreach ($node in $needed.Keys) {
                    $r = Invoke-RestMethod "http://127.0.0.1:8188/object_info/$node" -TimeoutSec 10
                    $field = $needed[$node]
                    $choices = $r.$node.input.required.$field[0]
                    if (-not (@($choices | Where-Object { $_ -like '*qwen*' }))) {
                        Write-Host "  [!!] ComfyUI cannot load a Qwen model for $node ($field)" -ForegroundColor Red
                        Write-Host "       it offers: $(if ($choices) { $choices -join ', ' } else { 'nothing' })" -ForegroundColor DarkGray
                        Write-Host "       the server is up but has no models; check the ComfyUI path in ecosystem.config.js" -ForegroundColor DarkGray
                        return $false
                    }
                }
                return $true
            } catch { }
        }
        Start-Sleep 4
    }
    return $false
}

switch ($Action) {
    'start' {
        Write-Host "== AI Reel start ==" -ForegroundColor Cyan
        Set-Location $BASE_DIR
        if ($Model -or $Quality -or $Caption) {
            Write-Host "-- Batch defaults for this session --" -ForegroundColor Cyan
            Set-SessionDefaults
            Write-Host ""
        }
        Write-Host "-- Clearing stale duplicate processes..." -ForegroundColor Gray
        Stop-StaleDuplicates
        pm2 delete all 2>$null | Out-Null
        Write-Host "-- Starting services (comfyui, worker, api, frontend; n8n follows once they are up)..." -ForegroundColor Gray
        # Ollama is deliberately not started here: it is started by hand, so
        # this script only reports whether it is up. The LLM chain treats it as
        # the offline floor, so its absence costs the paid links a round trip
        # rather than breaking anything, and a hard failure here would blame
        # the launcher for something it was asked not to manage.
        # n8n starts LAST, after everything else is healthy. It is the heaviest
        # thing here on first load -- a large Node app reading its database --
        # and it competes with ComfyUI while that is still loading models. It
        # is also the only one nothing depends on: without it reels still
        # render and still land in ready-to-upload, they are just not posted
        # automatically, so it has no business delaying a working pipeline.
        $core = "comfyui,worker,api,frontend"
        pm2 start $ECOSYSTEM --only $core | Out-Null
        pm2 save | Out-Null
        Write-Host "-- Waiting for services..." -ForegroundColor Gray
        $ok = $true
        $ok = (Wait-Healthy "API" 8000 90 "/health") -and $ok
        $ok = (Wait-Healthy "UI" 3000 90) -and $ok
        # ComfyUI is asked what it can load, not just whether it is listening:
        # a server with no models answers /system_stats happily and then
        # rejects every graph.
        if (Wait-ComfyReady 420) {
            Write-Host "  [ok] ComfyUI :8188 (models loaded)" -ForegroundColor Green
        } else {
            $ok = $false
        }
        if (Test-Port 11434) { Write-Host "  [ok] Ollama :11434 (started separately)" -ForegroundColor Green }
        else {
            Write-Host "  [--] Ollama :11434 not running. Start it when you want local models." -ForegroundColor Yellow
        }

        # Now the core is up, n8n can have the machine.
        if (Test-Port 5678) {
            Write-Host "  [ok] n8n :5678 already running" -ForegroundColor Green
        } else {
            # The workflow reads the page credentials from its own environment
            # as $env.FB_PAGE_ID and $env.FB_PAGE_ACCESS_TOKEN. They are passed
            # in from the project .env rather than written into the n8n config
            # or committed here: one place holds the token, and it is the place
            # already written to be secret. Anything already exported wins, so a
            # temporary override does not need the file edited.
            $creds = Read-DotEnv "$BASE_DIR\.env"
            foreach ($k in @("FB_PAGE_ID", "FB_PAGE_ACCESS_TOKEN")) {
                if ($creds.ContainsKey($k)) { Set-Item -Path "env:$k" -Value $creds[$k] }
            }
            Write-Host "-- Starting n8n last, so it does not compete with ComfyUI..." -ForegroundColor Gray
            pm2 start $ECOSYSTEM --only n8n --update-env | Out-Null
            pm2 save | Out-Null
            if (Wait-Healthy "n8n" 5678 180 "/healthz") {
                $missing = @()
                foreach ($k in @("FB_PAGE_ID", "FB_PAGE_ACCESS_TOKEN")) {
                    if (-not $creds.ContainsKey($k)) { $missing += $k }
                }
                if ($missing) {
                    Write-Host "  [ok] n8n :5678, but no $($missing -join ' or ') in .env -- auto-posting will fail" -ForegroundColor Yellow
                } else {
                    Write-Host "  [ok] n8n :5678 (auto-posting, page credentials loaded)" -ForegroundColor Green
                }
            } else {
                # Not a failure: the pipeline is up and reels still render.
                Write-Host "  [--] n8n :5678 did not come up. Reels still render; no auto-posting." -ForegroundColor Yellow
            }
        }
        # Report anything PM2 could not keep running, while this window is
        # still open. PM2 retries a crashed app a few times and then gives up;
        # a service that died silently here used to be discovered later, as a
        # page that simply never loaded.
        $dead = pm2 jlist 2>$null | ConvertFrom-Json | Where-Object { $_.pm2_env.status -ne 'online' }
        if ($dead) {
            Write-Host ""
            Write-Host "-- Not running --" -ForegroundColor Red
            foreach ($a in $dead) {
                $why = (pm2 describe $a.name 2>&1 | Select-String -Pattern "error log path|script path" | Select-Object -First 1)
                Write-Host "  [$($a.name)] $($a.pm2_env.status) after $($a.pm2_env.restart_time) restart(s)" -ForegroundColor Red
                if ($why) { Write-Host "      $($why.ToString().Trim())" -ForegroundColor DarkGray }
            }
            Write-Host "  Run .\ai-reel.ps1 -Action logs to read the output." -ForegroundColor Yellow
            $ok = $false
        }
        if ($ok) {
            Write-Host "All systems go: http://localhost:3000" -ForegroundColor Green
            Start-Process "http://localhost:3000"
        } else {
            Write-Host "Some services failed to start. Run .\ai-reel.ps1 -Action logs" -ForegroundColor Red
            pm2 list
        }
    }
    'stop' {
        Write-Host "Stopping AI Reel services..." -ForegroundColor Yellow
        pm2 stop all
        Stop-StaleDuplicates
        Write-Host "Done." -ForegroundColor Green
    }
    'restart' {
        Write-Host "Restarting AI Reel services..." -ForegroundColor Cyan
        & $PSCommandPath -Action stop
        Start-Sleep 3
        & $PSCommandPath -Action start
    }
    'logs' {
        pm2 logs
    }
    'status' {
        pm2 list
    }
}
