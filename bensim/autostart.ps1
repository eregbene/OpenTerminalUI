# bensim autostart / health keeper -- idempotent: run by the Windows task "bensim autostart" at logon and every 5 minutes.
# Makes sure, in order: Docker + Postgres up -> the bensim MT5 terminal running -> port 8773 free for our bridge (or held
# by it) -> the engine watchdog running (it starts the bridge + engine) -> the trading chain at High priority.
# Changes nothing that is already fine. Log: logs/autostart.log. Kill switch for trading stays bensim.STOP.
$ErrorActionPreference = "Continue"
$root = Split-Path $PSScriptRoot
$log = Join-Path $root "logs\autostart.log"
$terminal = "E:\MT5\Bensim-100K\terminal64.exe"
$port = 8773
function Log($m) { Add-Content $log "$(Get-Date -Format s) $m" }

# one run at a time: the logon and 5-minute triggers fire together after a reboot -> two watchdogs, which kill each
# other's bridge (2026-10-14)
$mutex = New-Object System.Threading.Mutex($false, "Global\bensim_autostart")
if (-not $mutex.WaitOne(0)) { exit 0 }

# Safety: without admin rights Windows hides other processes' command lines, so the bridge / watchdog cannot be
# recognised -- repairing blind once killed the real bridge. Not elevated -> change nothing, just say so.
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { Log "WARN not elevated -- no repairs (the task must run with highest privileges)"; exit 1 }
$blind = Get-CimInstance Win32_Process -Filter "name='python.exe' or name='powershell.exe'" | Where-Object { -not $_.CommandLine }
if ($blind) { Log "WARN $(@($blind).Count) process command line(s) unreadable -- no repairs this run"; exit 1 }

# 0. TradeGuard (gf's account guard) -- separate from Bensim, ignores bensim.STOP; first so a slow Postgres can't delay it
$tg = Get-CimInstance Win32_Process -Filter "name='powershell.exe'" | Where-Object { $_.CommandLine -like '*bensim.tradeguard live*' }
if (-not $tg) { & (Join-Path $root "bensim\start_tradeguard.ps1"); Log "started the TradeGuard watchdog" }

# 1. Docker Desktop (it starts Postgres itself: restart policy unless-stopped)
$dockerExe = Join-Path $env:LOCALAPPDATA "Programs\DockerDesktop\Docker Desktop.exe"
if (-not (Get-Process "Docker Desktop" -ErrorAction SilentlyContinue) -and (Test-Path $dockerExe)) {
    Start-Process $dockerExe; Log "started Docker Desktop"
}
$pg = $false
for ($i = 0; $i -lt 36; $i++) {
    docker exec openterminalui-postgres-1 pg_isready -U openterminalui -d bensim *> $null
    if ($LASTEXITCODE -eq 0) { $pg = $true; break }
    Start-Sleep 10
}
if (-not $pg) { Log "WARN Postgres not ready after 6 min (the engine retries on its own)" }

# 2. the bensim MT5 terminal (the bridge would also launch it, but starting it first avoids a slow first connect)
$term = Get-CimInstance Win32_Process -Filter "name='terminal64.exe'" | Where-Object { $_.ExecutablePath -ieq $terminal }
if (-not $term -and (Test-Path $terminal)) { Start-Process $terminal; Log "started MT5 terminal $terminal"; Start-Sleep 45 }

# 3. port 8773: reserved by Windows (Hyper-V) or held by a process that is not our bridge -> fix / report
$excluded = netsh interface ipv4 show excludedportrange protocol=tcp | ForEach-Object {
    if ($_ -match '^\s*(\d+)\s+(\d+)') { if ($port -ge [int]$Matches[1] -and $port -le [int]$Matches[2]) { $_ } } }
if ($excluded) { Log "ERROR port $port is in a Windows excluded range ($excluded) -- the bridge cannot bind; reboot or change MT5_ACCOUNT_100K_BRIDGE_PORT" }
$bridges = @(Get-CimInstance Win32_Process -Filter "name='python.exe'" | Where-Object { $_.CommandLine -like '*bensim.mt5_bridge*' })
$owner = (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1).OwningProcess
if ($owner -and -not ($bridges.ProcessId -contains $owner)) {
    $name = (Get-Process -Id $owner -ErrorAction SilentlyContinue).ProcessName
    Stop-Process -Id $owner -Force -ErrorAction SilentlyContinue; Log "freed port $port from pid $owner ($name)"
}
if ($bridges.Count -gt 1) {  # duplicates: keep the one that owns the port
    $bridges | Where-Object { $_.ProcessId -ne $owner } | ForEach-Object {
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; Log "stopped duplicate bridge pid $($_.ProcessId)" }
}

# 4. the watchdog loop (starts the bridge when missing, runs the engine, restarts both after failures)
$wd = Get-CimInstance Win32_Process -Filter "name='powershell.exe'" | Where-Object { $_.CommandLine -like '*python -m bensim.live*' }
if (-not $wd) { & (Join-Path $root "bensim\start_live.ps1"); Log "started the engine watchdog"; Start-Sleep 60 }

# 4b. Risen-Trade DEMO (2026-11-25): its terminal + its own watchdog (bensim.second; port 8774, DB bensim_risen)
$risenTerm = "E:\MT5\Risen-Demo\terminal64.exe"
if (-not (Get-CimInstance Win32_Process -Filter "name='terminal64.exe'" | Where-Object { $_.ExecutablePath -ieq $risenTerm }) -and (Test-Path $risenTerm)) {
    Start-Process $risenTerm -ArgumentList '/portable'; Log "started MT5 terminal $risenTerm"; Start-Sleep 45 }
$rwd = Get-CimInstance Win32_Process -Filter "name='powershell.exe'" | Where-Object { $_.CommandLine -like '*bensim.second live*' }
if (-not $rwd) { & (Join-Path $root "bensim\start_risen.ps1"); Log "started the Risen engine watchdog" }
# 4c. Lewis Kelly model on the Risen DEMO (2026-11-25 user GO): NY 07-10, $500 risk, magic 770400
$lkwd = Get-CimInstance Win32_Process -Filter "name='powershell.exe'" | Where-Object { $_.CommandLine -like '*lk_live.py live*' }
if (-not $lkwd -and (Test-Path "D:\trading\new_strategy_lewis_jeafx\start_lk.ps1")) { & "D:\trading\new_strategy_lewis_jeafx\start_lk.ps1"; Log "started the Lewis Kelly demo watchdog" }
# 4d. Faiz NEWS-ONLY on the ICM DEMO (2026-11-26 user GO): 25 FX, $500 risk, magic 770500
$fzwd = Get-CimInstance Win32_Process -Filter "name='powershell.exe'" | Where-Object { $_.CommandLine -like '*faiz_news_live.py*live*' }
if (-not $fzwd -and (Test-Path "D:\trading\faiz_news_live\start_fzn.ps1")) { & "D:\trading\faiz_news_live\start_fzn.ps1"; Log "started the Faiz news-only demo watchdog" }

# 4e. bridge health alarm: a port without a listener for >= 15 min -> ALARM + desktop popup (2026-11-29 outage went unseen)
foreach ($b in @(@{p = 8773; n = "ICM 100k"}, @{p = 8774; n = "Risen"})) {
    & (Join-Path $root "bensim\bridge_health.ps1") -Port $b.p -Name $b.n -StateDir (Join-Path $root "logs") -Log $log }

# 5. priorities: live trading always beats research (MT5, bridge, engine, Docker/Postgres at High)
$high = @()
$high += Get-CimInstance Win32_Process -Filter "name='terminal64.exe'" | Where-Object { $_.ExecutablePath -ieq $terminal }
$high += Get-CimInstance Win32_Process -Filter "name='terminal64.exe'" | Where-Object { $_.ExecutablePath -ieq $risenTerm }
$high += Get-CimInstance Win32_Process -Filter "name='python.exe'" | Where-Object { $_.CommandLine -like '*bensim.mt5_bridge*' -or $_.CommandLine -like '*bensim.live*' -or $_.CommandLine -like '*bensim.second*' }
$high += Get-CimInstance Win32_Process | Where-Object { $_.Name -in @('vmmemWSL', 'vmmem', 'com.docker.backend.exe') }
foreach ($p in $high) {
    $proc = Get-Process -Id $p.ProcessId -ErrorAction SilentlyContinue
    if ($proc -and $proc.PriorityClass -ne 'High') {
        try { $proc.PriorityClass = 'High'; Log "priority High: $($proc.ProcessName) pid $($proc.Id)" } catch { }
    }
}
