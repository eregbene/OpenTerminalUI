# Weekly backup of the bensim databases (main ICM engine + Risen engine) from the Docker Postgres container.
# Writes D:\Backups\bensim\<db>_<date>.dump (pg_dump custom format) and keeps the newest 8 per database (about 2 months).
# Restore:  docker cp <file> openterminalui-postgres-1:/tmp/r.dump
#           docker exec openterminalui-postgres-1 pg_restore -U openterminalui -d <db> --clean --if-exists /tmp/r.dump
# Scheduled weekly by the Windows task "bensim DB backup" (Sunday 11:00, RunLevel Highest; docs/justin_bennett_smc.md 7.5).
param([string]$Dir = "D:\Backups\bensim", [int]$Keep = 8, [string]$Container = "openterminalui-postgres-1",
      [string[]]$Dbs = @("bensim", "bensim_risen"))
$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force $Dir | Out-Null
$log = Join-Path $Dir "backup.log"
$stamp = Get-Date -Format "yyyy-MM-dd_HHmm"
$failed = 0
foreach ($db in $Dbs) {
    $file = Join-Path $Dir "${db}_$stamp.dump"
    try {
        # dump inside the container, then copy the file out (piping binary through PowerShell 5 corrupts it)
        docker exec $Container pg_dump -U openterminalui -d $db -Fc -Z 6 -f /tmp/backup.dump
        if ($LASTEXITCODE -ne 0) { throw "pg_dump failed ($LASTEXITCODE)" }
        docker cp "${Container}:/tmp/backup.dump" $file
        if ($LASTEXITCODE -ne 0) { throw "docker cp failed ($LASTEXITCODE)" }
        docker exec $Container rm -f /tmp/backup.dump | Out-Null
        $mb = [math]::Round((Get-Item $file).Length / 1MB, 1)
        # strict name match: "bensim_<date>" must not also prune "bensim_risen_<date>"
        Get-ChildItem $Dir -Filter "*.dump" | Where-Object { $_.Name -match "^${db}_\d{4}-\d{2}-\d{2}_\d{4}\.dump$" } |
            Sort-Object Name -Descending | Select-Object -Skip $Keep | Remove-Item -Force
        Add-Content $log "$(Get-Date -Format s) OK $file ($mb MB)"
        Write-Output "backup OK: $file ($mb MB)"
    } catch {
        Add-Content $log "$(Get-Date -Format s) FAILED ${db}: $_"
        Write-Output "backup FAILED ${db}: $_"
        $failed++
    }
}
if ($failed) { exit 1 }
