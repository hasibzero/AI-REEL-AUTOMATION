# Restarts n8n with the Facebook page credentials in its environment.
#
# The workflow reads them as $env.FB_PAGE_ID / $env.FB_PAGE_ACCESS_TOKEN, and
# n8n only gets those from the process it inherits. The project launcher does
# this already; this exists so n8n can be restarted on its own after a .env
# change without taking the rest of the pipeline down with it.
#
# The token is read, never printed.
param([switch]$Quiet)

$ErrorActionPreference = 'Stop'
$envFile = "H:\AI REEL\.env"
$ecosystem = "H:\AI REEL\ecosystem.config.js"

$creds = @{}
foreach ($line in Get-Content -LiteralPath $envFile) {
    $t = $line.Trim()
    if (-not $t -or $t.StartsWith('#') -or -not $t.Contains('=')) { continue }
    $k, $v = $t.Split('=', 2)
    $k = $k.Trim(); $v = $v.Trim()
    if ($v.Length -ge 2 -and (($v[0] -eq '"' -and $v[-1] -eq '"') -or ($v[0] -eq "'" -and $v[-1] -eq "'"))) {
        $v = $v.Substring(1, $v.Length - 2)
    }
    if ($k -match '^[A-Za-z_][A-Za-z0-9_]*$') { $creds[$k] = $v }
}

$missing = @()
foreach ($k in @("FB_PAGE_ID", "FB_PAGE_ACCESS_TOKEN")) {
    if ($creds.ContainsKey($k) -and $creds[$k]) { Set-Item -Path "env:$k" -Value $creds[$k] }
    else { $missing += $k }
}
if ($missing) {
    Write-Host "  [!] missing from .env: $($missing -join ', ')" -ForegroundColor Yellow
}

# Restart rather than start: n8n may already be up, and PM2 needs --update-env
# to hand over the variables this process just set.
pm2 restart n8n --update-env 2>&1 | Out-Null

$deadline = (Get-Date).AddSeconds(180)
while ((Get-Date) -lt $deadline) {
    try {
        $r = Invoke-WebRequest "http://127.0.0.1:5678/healthz" -UseBasicParsing -TimeoutSec 8
        if ($r.StatusCode -eq 200) {
            if (-not $Quiet) {
                Write-Host "  [ok] n8n restarted with the page credentials in its environment" -ForegroundColor Green
            }
            exit 0
        }
    } catch { }
    Start-Sleep 4
}
Write-Host "  [--] n8n did not answer on 5678" -ForegroundColor Yellow
exit 1