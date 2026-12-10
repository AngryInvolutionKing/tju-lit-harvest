# Turn the campus egress on, on demand.
#   1) join the campus SSID with the saved profile when the adapter is not on it yet
#   2) bind the egress proxy to the current campus address
#   3) record whether joining also stole the default route
#        coexist           -> the tether/hotspot still owns the default route
#        connected-by-run  -> campus became the default route; off.ps1 must undo it
# ASCII only (Windows PowerShell 5.1 friendly).

. "$PSScriptRoot\config.ps1"

$wlan = Get-CampusAddress
$joined = $false
if (-not $wlan) {
    Write-Output ('joining ' + $CampusSsid + ' on ' + $CampusAdapter + ' ...')
    netsh wlan connect name="$CampusSsid" interface="$CampusAdapter" | Out-Null
    $joined = $true
    for ($i = 0; $i -lt 25; $i++) {
        Start-Sleep -Seconds 1
        $wlan = Get-CampusAddress
        if ($wlan) { break }
    }
}

if (-not $wlan) {
    Write-Output 'FAILED_NO_CAMPUS_ADDRESS'
    exit 2
}

Write-Output ('campus=' + $wlan.IPAddress)
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'start-campus-egress.ps1')

$pick = Find-NetRoute -RemoteIPAddress 1.1.1.1 -ErrorAction SilentlyContinue | Select-Object -First 1
$owner = if ($pick) { (Get-NetAdapter -InterfaceIndex $pick.InterfaceIndex -ErrorAction SilentlyContinue).Name } else { 'unknown' }
$state = if ($owner -eq $CampusAdapter) { 'connected-by-run' } else { 'coexist' }
Set-Content -Path $StateFile -Value $state -Encoding ASCII
Write-Output ('default_via=' + $owner + ' state=' + $state)

$check = Test-CampusEgress
Write-Output ('egress=' + ($check.Text -replace '\s+', ' '))
if (-not $check.Ok) { exit 3 }
