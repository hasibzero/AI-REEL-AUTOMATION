# Lets a phone or a second laptop reach the AI Reel site on this machine.
#
# Two things stand in the way, and only one of them is a setting:
#
#   1. The frontend used to call http://localhost:8000. From another device
#      that address means *that device*, so the page loaded and every request
#      failed. Fixed in code -- the UI now talks to whichever host served it.
#
#   2. Windows Firewall blocks inbound connections by default, and the Python
#      and Node processes that serve the site have never been allowed through.
#      That needs administrator rights, so this script asks for them.
#
# Run once, as administrator. To undo: run with -Remove.
param([switch]$Remove)

$ErrorActionPreference = 'Stop'

$ports = @(
    @{ Port = 3000; Name = 'AI Reel UI' }
    @{ Port = 8000; Name = 'AI Reel API' }
    @{ Port = 8188; Name = 'ComfyUI' }
)

# Relaunch elevated, because adding a firewall rule needs it.
$isAdmin = ([Security.Principal.WindowsPrincipal] `
    [Security.Principal.WindowsIdentity]::GetCurrent()
    ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

if (-not $isAdmin) {
    Write-Host "This needs administrator rights. Asking for them..." -ForegroundColor Yellow
    # Build the argument list without an empty entry. Start-Process rejects an
    # empty argument outright, which made the elevated relaunch die silently
    # instead of asking -- the run looked like it did nothing at all.
    $argList = @(
        '-NoProfile'
        '-ExecutionPolicy', 'Bypass'
        '-File', "`"$PSCommandPath`""
    )
    if ($Remove) { $argList += '-Remove' }
    Start-Process powershell -Verb RunAs -ArgumentList $argList -Wait
    return
}

# Open only on the profile this machine is actually using. A rule that also
# covered Public would expose a service that writes files and renders video to
# anything on the network -- including coffee-shop wifi if this is ever taken
# out. The profile is read rather than assumed, because a machine set to Public
# would otherwise look configured and reachable while staying blocked.
$profiles = @('Private', 'Domain')
$active = (Get-NetConnectionProfile -ErrorAction SilentlyContinue |
           Where-Object { $_.NetworkCategory -in $profiles } |
           Select-Object -ExpandProperty NetworkCategory -Unique)
if ($active) {
    $profiles = $active
    Write-Host "Network profile in use: $($profiles -join ', ')" -ForegroundColor DarkGray
}

if ($Remove) {
    foreach ($p in $ports) {
        $name = "$($p.Name) $($p.Port)"
        Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue |
            Remove-NetFirewallRule
        Write-Host "  removed: $name"
    }
    Write-Host ""
    Write-Host "Firewall rules removed." -ForegroundColor Cyan
} else {
    foreach ($p in $ports) {
        $name = "$($p.Name) $($p.Port)"
        Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue |
            Remove-NetFirewallRule
        New-NetFirewallRule -DisplayName $name `
            -Direction Inbound `
            -LocalPort $p.Port `
            -Protocol TCP `
            -Action Allow `
            -Profile $profiles | Out-Null
        Write-Host "  allowed: $name" -ForegroundColor Green
    }

    $lan = Get-NetIPAddress -AddressFamily IPv4 |
        Where-Object { $_.IPAddress -notmatch '^127\.|^169\.254' -and
                       $_.InterfaceAlias -notmatch 'Loopback|vEthernet|WSL' } |
        Select-Object -ExpandProperty IPAddress -First 1

    Write-Host ""
    Write-Host "Open the site from any device on the same network at:" -ForegroundColor Cyan
    Write-Host "    http://$lan`:3000" -ForegroundColor White
    Write-Host ""
    Write-Host "The API and ComfyUI are on $lan`:8000 and $lan`:8188." -ForegroundColor DarkGray
    Write-Host "To undo: powershell -ExecutionPolicy Bypass -File .\Allow-LAN.ps1 -Remove" -ForegroundColor DarkGray
}
