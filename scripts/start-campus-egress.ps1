# Bind the campus egress proxy to the current campus WLAN address.
# Bind-only by design: it never touches the Wi-Fi radio, so it is safe to run from a
# background task every few minutes. Joining the campus SSID is an explicit action
# handled by campus-egress-on.ps1.
# ASCII only (Windows PowerShell 5.1 friendly).

param([switch]$BindSource)
. "$PSScriptRoot\config.ps1"

$wlan = Get-CampusAddress
if (-not $wlan) {
    Write-Output 'NO_CAMPUS_ADDRESS'
    exit 2
}

$already = Get-NetTCPConnection -LocalPort $EgressPort -State Listen -ErrorAction SilentlyContinue
if ($already) {
    $proc = Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.CommandLine -match 'campus_egress' } |
        Select-Object -First 1
    Write-Output ('ALREADY_LISTENING pid=' + $already[0].OwningProcess + ' wlan=' + $wlan.IPAddress)
    exit 0
}

$ifIndex = (Get-NetAdapter -Name $CampusAdapter -ErrorAction SilentlyContinue | Select-Object -First 1).ifIndex
if (-not $ifIndex) {
    $ifIndex = (Get-NetIPAddress -AddressFamily IPv4 -InterfaceAlias $CampusAdapter -ErrorAction SilentlyContinue).InterfaceIndex
}
if (-not $ifIndex) {
    Write-Output 'NO_ADAPTER_INDEX'
    exit 2
}

$python = (Get-Command $EnvPython -ErrorAction SilentlyContinue).Source
if (-not $python) { $python = $EnvPython }

$out = Join-Path $LogDir 'campus-egress.out.log'
$err = Join-Path $LogDir 'campus-egress.err.log'
# Iface-only by default: IP_UNICAST_IF pins the outbound interface without touching the
# system default route, so the hotspot stays default while :8898 exits through campus.
# Pass -BindSource when the iface-only path is not available on the machine.
$argv = @('-u', $EgressScript, '--interface', "$ifIndex", '--port', "$EgressPort")
if ($BindSource) { $argv += @('--source', $wlan.IPAddress) }
Start-Process -FilePath $python -ArgumentList $argv `
    -RedirectStandardOutput $out -RedirectStandardError $err -WindowStyle Hidden

for ($i = 0; $i -lt 20; $i++) {
    Start-Sleep -Milliseconds 500
    if (Get-NetTCPConnection -LocalPort $EgressPort -State Listen -ErrorAction SilentlyContinue) {
        Write-Output ('started egress if=' + $ifIndex + ' source=' + $wlan.IPAddress + ' port=' + $EgressPort)
        exit 0
    }
}
Write-Output 'EGRESS_NOT_LISTENING'
exit 1

