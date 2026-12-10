# Nightly warm-up: bring the campus egress AND the managed Edge instances up a few
# minutes before the scheduled literature run, so the run does not spend its first
# minutes on a 502 self-heal or on "CDP port not listening".
# Intended to be triggered by a Windows scheduled task (see docs/RUNBOOK.md).
#
# Probing uses netstat and .NET instead of Get-NetTCPConnection / Get-NetIPAddress:
# those cmdlets are WMI-backed and can take tens of seconds per call.
# ASCII only (Windows PowerShell 5.1 friendly).

. "$PSScriptRoot\config.ps1"

$logPath = Join-Path $LogDir 'lit-warmup.log'
function Log($message) {
    $line = ('{0} {1}' -f (Get-Date).ToString('yyyy-MM-dd HH:mm:ss'), $message)
    Add-Content -Path $logPath -Value $line -Encoding UTF8
}
function PortUp([int]$port) {
    $hit = netstat -ano | Select-String (':' + $port + '\s') | Where-Object { $_.Line -match 'LISTENING' }
    return [bool]$hit
}
function Get-CampusNic {
    foreach ($n in [Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()) {
        if ($n.OperationalStatus -ne 'Up') { continue }
        if ($CampusAdapter -and $n.Name -ne $CampusAdapter) { continue }
        try { $idx = $n.GetIPProperties().GetIPv4Properties().Index } catch { continue }
        foreach ($a in $n.GetIPProperties().UnicastAddresses) {
            if ($a.Address.AddressFamily -ne [Net.Sockets.AddressFamily]::InterNetwork) { continue }
            $ip = $a.Address.IPAddressToString
            if ($ip -like $CampusSubnet) { return [pscustomobject]@{ Ip = $ip; Index = $idx; Name = $n.Name } }
        }
    }
    # fall back to any adapter when the configured name does not match (renamed NIC, USB adapter, ...)
    foreach ($n in [Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()) {
        if ($n.OperationalStatus -ne 'Up') { continue }
        try { $idx = $n.GetIPProperties().GetIPv4Properties().Index } catch { continue }
        foreach ($a in $n.GetIPProperties().UnicastAddresses) {
            if ($a.Address.AddressFamily -ne [Net.Sockets.AddressFamily]::InterNetwork) { continue }
            $ip = $a.Address.IPAddressToString
            if ($ip -like $CampusSubnet) { return [pscustomobject]@{ Ip = $ip; Index = $idx; Name = $n.Name } }
        }
    }
    return $null
}

Log 'warmup start'

# ---- 1) managed Edge instances -------------------------------------------
$missing = @($BrowserPorts | Where-Object { -not (PortUp $_) })
if ($missing.Count -gt 0) {
    Log ('browsers missing=' + ($missing -join ','))
    & schtasks.exe /run /tn $BrowserTask 2>&1 | ForEach-Object { Log ('  schtasks: ' + $_) }
    for ($i = 0; $i -lt $BrowserWaitSeconds -and $missing.Count -gt 0; $i++) {
        Start-Sleep -Seconds 1
        $missing = @($BrowserPorts | Where-Object { -not (PortUp $_) })
    }
}
$ready = @($BrowserPorts | Where-Object { PortUp $_ })
Log ('browsers ready=' + ($ready -join ','))
if ($missing.Count -gt 0) {
    Log ('browsers STILL MISSING=' + ($missing -join ',') + ' (check: schtasks /run /tn ' + $BrowserTask + ')')
}

# ---- 2) campus egress ----------------------------------------------------
$check = Test-CampusEgress
if ($check.Ok) {
    $brief = ($check.Text -replace '\s+', ' ')
    Log ('egress already OK ' + $brief.Substring(0, [Math]::Min(110, $brief.Length)))
} else {
    $nic = Get-CampusNic
    if (-not $nic) {
        Log ('egress FAILED: no address matching ' + $CampusSubnet + ' on any adapter')
    } else {
        foreach ($line in (netstat -ano | Select-String (':' + $EgressPort + '\s') | Where-Object { $_.Line -match 'LISTENING' })) {
            $owner = [int](($line.Line -split '\s+') | Where-Object { $_ } | Select-Object -Last 1)
            Stop-Process -Id $owner -Force -ErrorAction SilentlyContinue
        }
        Start-Sleep -Milliseconds 500
        Start-Process -FilePath $EnvPython -WindowStyle Hidden `
            -ArgumentList @('-u', $EgressScript, '--interface', $nic.Index, '--source', $nic.Ip, '--port', $EgressPort) `
            -RedirectStandardOutput (Join-Path $LogDir 'campus-egress.out.log') `
            -RedirectStandardError  (Join-Path $LogDir 'campus-egress.err.log')
        for ($i = 0; $i -lt 40 -and -not (PortUp $EgressPort); $i++) { Start-Sleep -Milliseconds 250 }
        $check = Test-CampusEgress
        $brief = ($check.Text -replace '\s+', ' ')
        if ($check.Ok) { Log ('egress started nic=' + $nic.Name + ' idx=' + $nic.Index + ' src=' + $nic.Ip + ' ' + $brief.Substring(0, [Math]::Min(110, $brief.Length))) }
        else { Log ('egress FAILED after start ' + $brief.Substring(0, [Math]::Min(160, $brief.Length))) }
    }
}

if ($check.Ok -and $missing.Count -eq 0) { Log 'warmup OK (browsers + egress)' } else { Log 'warmup INCOMPLETE' }
