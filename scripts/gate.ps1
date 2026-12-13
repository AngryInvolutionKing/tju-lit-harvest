#requires -Version 5.1
<#
.SYNOPSIS
  Two-layer campus egress gate. Run this before ANY publisher request.

.DESCRIPTION
  Layer 1  curl.exe through 127.0.0.1:8898 -> https://ipinfo.io/json
           needs HTTP 200, ip 202.113.*, org contains AS4538.
  Layer 2  every managed Edge lane fetches https://ipinfo.io/json in-page
           (tools/lane_egress.mjs).  Catches the classic case where curl is
           fine but the browser still leaves through the phone hotspot.

  Exit codes: 0 ok, 2 egress-not-campus.

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\gate.ps1

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\gate.ps1 -Ports 9326 -NoBrowser
#>
param(
    [int]$EgressPort = 8898,
    [string]$Ports = "9326,9327,9328",
    [switch]$NoBrowser,
    [int]$TimeoutSec = 12
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

function Write-Verdict($name, $ok, $detail) {
    $tag = if ($ok) { 'PASS' } else { 'FAIL' }
    Write-Output ("[{0}] {1} {2}" -f $tag, $name, $detail)
}

# ---------------------------------------------------------------- layer 1
$proxy = "http://127.0.0.1:$EgressPort"
$raw = & curl.exe -s -m $TimeoutSec -x $proxy https://ipinfo.io/json 2>&1
$ok1 = $false
$ip1 = ''
$org1 = ''
try {
    $j = $raw | ConvertFrom-Json
    $ip1 = [string]$j.ip
    $org1 = [string]$j.org
    $ok1 = ($ip1 -like '202.113.*') -and ($org1 -match 'AS4538')
} catch {
    $org1 = ($raw -join ' ').Trim()
}
Write-Verdict 'egress:curl' $ok1 ("ip={0} org={1}" -f $ip1, $org1)
if (-not $ok1) {
    Write-Output 'egress-not-campus'
    Write-Output ("hint: powershell -NoProfile -ExecutionPolicy Bypass -File {0}" -f (Join-Path $PSScriptRoot 'campus-egress-on.ps1'))
    exit 2
}

# ---------------------------------------------------------------- layer 2
if (-not $NoBrowser) {
    $node = (Get-Command node -ErrorAction SilentlyContinue).Source
    if (-not $node) {
        Write-Verdict 'egress:browser' $false 'node.exe not found'
        exit 2
    }
    $script = Join-Path $root 'tools\lane_egress.mjs'
    & $node $script --ports $Ports 2>&1 | ForEach-Object { Write-Output ("      " + $_) }
    $ok2 = ($LASTEXITCODE -eq 0)
    Write-Verdict 'egress:browser' $ok2 ''
    if (-not $ok2) {
        Write-Output 'egress-not-campus (browser lane)'
        Write-Output 'hint: schtasks /run /tn LiteratureBrowsers  then retry'
        exit 2
    }
}

Write-Output 'egress-ok (202.113.* / AS4538)'
exit 0
