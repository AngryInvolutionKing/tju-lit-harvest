# Shared configuration for the TJU literature toolkit.
# Dot-source it:  . "$PSScriptRoot\config.ps1"
# Every value can be overridden with an environment variable, so the repo works on
# machines other than the one it was written on.

$LitRoot = Split-Path -Parent $PSScriptRoot          # repo root

$CampusAdapter  = if ($env:LIT_CAMPUS_ADAPTER) { $env:LIT_CAMPUS_ADAPTER } else { 'WLAN' }
$CampusSsid     = if ($env:LIT_CAMPUS_SSID)    { $env:LIT_CAMPUS_SSID }    else { 'tjuwlan' }
$CampusSubnet   = if ($env:LIT_CAMPUS_SUBNET)  { $env:LIT_CAMPUS_SUBNET }  else { '172.18.*' }
$CampusIpPrefix = if ($env:LIT_CAMPUS_IP)      { $env:LIT_CAMPUS_IP }      else { '202.113.' }
$CampusAsn      = if ($env:LIT_CAMPUS_ASN)     { $env:LIT_CAMPUS_ASN }     else { 'AS4538' }

$EnvPython      = if ($env:LIT_PYTHON) { $env:LIT_PYTHON } else { 'python' }
$EgressPort     = if ($env:LIT_EGRESS_PORT) { [int]$env:LIT_EGRESS_PORT } else { 8898 }

# Managed Edge instances used for PDF fetching, and the scheduled task that starts
# them (see docs/RUNBOOK.md). The warm-up run brings these up before the daily run.
$BrowserPorts   = if ($env:LIT_BROWSER_PORTS) {
    @($env:LIT_BROWSER_PORTS.Split(',') | ForEach-Object { [int]$_.Trim() } | Where-Object { $_ -gt 0 })
} else { @(9326, 9327, 9328) }
$BrowserTask    = if ($env:LIT_BROWSER_TASK) { $env:LIT_BROWSER_TASK } else { 'LiteratureBrowsers' }
$BrowserWaitSeconds = if ($env:LIT_BROWSER_WAIT) { [int]$env:LIT_BROWSER_WAIT } else { 30 }

$LogDir         = Join-Path $LitRoot 'tmp'
$StateFile      = Join-Path $LogDir 'campus-egress.state'
$EgressScript   = Join-Path $LitRoot 'tools\campus_egress.py'
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

function Get-CampusAddress {
    Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object {
            $_.InterfaceAlias -eq $CampusAdapter -and
            $_.IPAddress -like $CampusSubnet -and
            $_.AddressState -eq 'Preferred'
        } |
        Select-Object -First 1
}

function Test-CampusEgress {
    $probe = curl.exe -sS -m 10 --noproxy '' -x "http://127.0.0.1:$EgressPort" https://ipinfo.io/json 2>&1
    $text = ($probe -join ' ')
    [pscustomobject]@{
        Ok   = ($text -match [regex]::Escape($CampusIpPrefix)) -and ($text -match [regex]::Escape($CampusAsn))
        Text = $text
    }
}
