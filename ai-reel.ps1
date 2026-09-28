<# 
.SYNOPSIS
    AI Reel - Daily Start/Stop Script
#>

param(
    [ValidateSet('start','stop','restart','logs','status')]
    [string]$Action = 'start'
)

$BASE_DIR = "H:\AI REEL"
$ECOSYSTEM = "$BASE_DIR\ecosystem.config.js"

if (-not (Test-Path $ECOSYSTEM)) {
    Write-Error "Run setup-native.ps1 first!"
    exit 1
}

switch ($Action) {
    'start' {
        Write-Host "Starting AI Reel services..." -ForegroundColor Cyan
        pm2 start $ECOSYSTEM
        Write-Host "Done. Access: http://localhost:3000" -ForegroundColor Green
    }
    'stop' {
        Write-Host "Stopping AI Reel services..." -ForegroundColor Yellow
        pm2 stop all
        Write-Host "Done." -ForegroundColor Green
    }
    'restart' {
        Write-Host "Restarting AI Reel services..." -ForegroundColor Cyan
        pm2 restart all
        Write-Host "Done." -ForegroundColor Green
    }
    'logs' {
        pm2 logs
    }
    'status' {
        pm2 list
    }
}