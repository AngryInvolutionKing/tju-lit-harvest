# Turn the campus egress off.
# Always stops the proxy that listens on 127.0.0.1:$EgressPort.
# Leaves the campus Wi-Fi alone unless the last campus-egress-on.ps1 reported
#   state=connected-by-run
# i.e. unless joining the campus network took the default route away from the
# phone tether / hotspot.
# ASCII only (Windows PowerShell 5.1 friendly).

. "$PSScriptRoot\config.ps1"

foreach ($conn in (Get-NetTCPConnection -LocalPort $EgressPort -State Listen -ErrorAction SilentlyContinue)) {
    Stop-Process -Id $conn.OwningProcess -Force -ErrorAction SilentlyContinue
}

$state = if (Test-Path $StateFile) { (Get-Content $StateFile -Raw).Trim() } else { 'connected-by-run' }
$disconnected = $false
if ($state -eq 'connected-by-run') {
    netsh wlan disconnect interface="$CampusAdapter" | Out-Null
    Start-Sleep -Seconds 3
    $disconnected = $true
}

$pick = Find-NetRoute -RemoteIPAddress 1.1.1.1 -ErrorAction SilentlyContinue | Select-Object -First 1
$owner = if ($pick) { (Get-NetAdapter -InterfaceIndex $pick.InterfaceIndex -ErrorAction SilentlyContinue).Name } else { 'unknown' }
Write-Output ('state=' + $state + ' campus_kept=' + (-not $disconnected) + ' default_via=' + $owner)
