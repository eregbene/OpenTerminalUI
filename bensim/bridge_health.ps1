# Bridge health alarm (2026-12-02). 2026-11-29 the ICM bridge failed with "IPC timeout" for ~20 h (MT5 path case mismatch)
# and nothing said so. Called by autostart.ps1 every 5 min: if the bridge port has no listener for >= 15 min -> ALARM line
# in the autostart log + a desktop popup (at 15 min, then every 2 h while it stays down). Changes nothing else.
param([int]$Port, [string]$Name, [string]$StateDir, [string]$Log, [switch]$NoPopup)
$state = Join-Path $StateDir "bridge_down_$Port.txt"
if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) {
    if (Test-Path $state) { Remove-Item $state; Add-Content $Log "$(Get-Date -Format s) OK $Name bridge port $Port is back" }
    exit 0
}
if (-not (Test-Path $state)) { Set-Content $state (Get-Date -Format o) }
$mins = [int]((Get-Date) - [datetime](Get-Content $state)).TotalMinutes
if ($mins -lt 15) { exit 0 }
$msg = "Bensim ALARM: $Name MT5 bridge (port $Port) down for $mins min - its strategies cannot trade. See logs\autostart.log"
Add-Content $Log "$(Get-Date -Format s) ALARM $msg"
if (-not $NoPopup -and ($mins -lt 20 -or $mins % 120 -lt 5)) { msg * /TIME:3600 $msg }
exit 2
