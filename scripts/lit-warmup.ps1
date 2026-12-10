# Nightly warm-up: bring the campus egress up shortly before the scheduled
# literature run, so the run does not spend its first minutes on a 502 self-heal.
# Intended to be triggered by a Windows scheduled task (see docs/RUNBOOK.md).
# ASCII only (Windows PowerShell 5.1 friendly).

. "$PSScriptRoot\config.ps1"

$logPath = Join-Path $LogDir 'lit-warmup.log'
function Log($message) {
    $line = ('{0} {1}' -f (Get-Date).ToString('yyyy-MM-dd HH:mm:ss'), $message)
    Add-Content -Path $logPath -Value $line -Encoding UTF8
}

Log 'warmup start'
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'campus-egress-on.ps1') 2>&1 |
    ForEach-Object { Log ('  ' + $_) }

$check = Test-CampusEgress
$brief = ($check.Text -replace '\s+', ' ')
if ($brief.Length -gt 160) { $brief = $brief.Substring(0, 160) }
if ($check.Ok) { Log ('warmup OK ' + $brief) } else { Log ('warmup FAILED ' + $brief) }
