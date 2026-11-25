# Risen-Trade DEMO -- second, fully separate engine: own terminal, bridge port 8774, own DB bensim_risen.
# 2026-11-25 user: channel the only strategy on both demo accounts. Logs: logs/risen_bridge.log, logs/risen_live.log.
# Stop: kill this watchdog (powershell with 'bensim.second' in its command line) + its python children.
$root = Split-Path $PSScriptRoot
$loop = @"
`$env:PYTHONPATH='$root'; Set-Location '$root'
`$env:MT5_PATH='E:\MT5\Risen-Demo\terminal64.exe'; `$env:MT5_PORTABLE='1'; `$env:BENSIM_MT5_AUTOLOGIN='0'
`$env:BENSIM_BRIDGE_URL='http://127.0.0.1:8774'; `$env:BENSIM_ACCOUNT_ID='risen_demo_100k'; `$env:BENSIM_SYMBOL_SUFFIX='.r'
`$env:BENSIM_DB_URL='postgresql://openterminalui:openterminalui@localhost:5432/bensim_risen'; `$env:BENSIM_SECONDARY='1'
`$env:BENSIM_BOOKS='channel'; `$env:BENSIM_LIVE_SYMBOLS=' '; `$env:BENSIM_BENNETT='off'; `$env:BENSIM_FAIZ='off'; `$env:BENSIM_FLOW='off'; `$env:BENSIM_RATES='off'
while (`$true) {
  `$b = Start-Process python -ArgumentList '-m','bensim.second','bridge' -NoNewWindow -PassThru -RedirectStandardOutput '$root\logs\risen_bridge.log' -RedirectStandardError '$root\logs\risen_bridge.err'
  Start-Sleep 20
  python -m bensim.second live *>> '$root\logs\risen_live.log'
  Stop-Process -Id `$b.Id -Force -ErrorAction SilentlyContinue
  Start-Sleep 30
}
"@
Start-Process powershell -WindowStyle Hidden -ArgumentList '-NoProfile', '-Command', $loop
