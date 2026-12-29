
# ==========================================
# PC DASHBOARD V4 - MONOCHROME
# Huawei T1-701us | Android 4.4.2
# Windows 11 | USB ADB
# ==========================================

$adb = if ($env:PCDASHBOARD_ADB) { $env:PCDASHBOARD_ADB } else { Join-Path $PSScriptRoot "platform-tools\adb.exe" }
$folder = if ($env:PCDASHBOARD_ROOT) { $env:PCDASHBOARD_ROOT } else { $PSScriptRoot }
$htmlFile = Join-Path $folder "index.html"
$tempFile = Join-Path $folder ("index." + $PID + ".tmp.html")

$device = $env:PCDASHBOARD_DEVICE

#Spotify Integration
$spotifyScript = Join-Path $folder "spotify_nowplaying.py"

$spotifyTitle = "Nothing playing"
$spotifyArtist = "Open Spotify to start"
$spotifyAlbum = ""
$spotifyStatus = "NO MUSIC"

# 60 samples of historical data
$cpuHistory = @()
$gpuHistory = @()

# ------------------------------------------
# CHECK ADB
# ------------------------------------------

Write-Host "=================================="
Write-Host "     PC DASHBOARD V4"
Write-Host "        MONOCHROME"
Write-Host "=================================="

if (!(Test-Path $adb)) {
    Write-Host "ADB executable not found: $adb"
    exit 1
}

& $adb start-server | Out-Null

if ([string]::IsNullOrWhiteSpace($device)) {
    $deviceLine = & $adb devices | Select-Object -Skip 1 | Where-Object { $_ -match '^\S+\s+device$' } | Select-Object -First 1
    if ($deviceLine) { $device = ($deviceLine -split '\s+')[0] }
}

if ([string]::IsNullOrWhiteSpace($device)) {
    Write-Host "No authorized Android device found. Connect the device and enable USB debugging."
    exit 1
}

$state = & $adb -s $device get-state 2>&1
$result = $LASTEXITCODE

if ($result -ne 0 -or "$state".Trim() -ne "device") {
    Write-Host "Android device not ready or authorization is pending."
    Write-Host $state
    exit 1
}

& $adb -s $device shell mkdir -p /sdcard/PCDashboard | Out-Null

Write-Host "Huawei tablet connected!"
Write-Host "Starting V4 monitoring..."
Write-Host "Press CTRL+C to stop."

# ------------------------------------------
# COUNTER FUNCTION
# ------------------------------------------

function Get-CounterValue($path) {

    try {
        $result = Get-Counter -Counter $path -ErrorAction Stop

        $value = $result.CounterSamples[0].CookedValue

        return [math]::Round(
            [math]::Max(0, [math]::Min(100, $value)), 1
        )
    }
    catch {
        return 0
    }
}

# ------------------------------------------
# GRAPH GENERATOR
# ------------------------------------------

function Make-Graph($history, $color) {

    if ($history.Count -eq 0) { $history = @(0) }
    $latest = [math]::Max(0, [math]::Min(100, [double]$history[-1]))
    $circumference = 2 * [math]::PI * 38
    $dash = [math]::Round($circumference * $latest / 100, 2)
    $gap = [math]::Round($circumference - $dash, 2)
    $display = [math]::Round($latest, 0)

    $svg = @"
<svg class="gauge" viewBox="0 0 120 120" width="72" height="72"
     xmlns="http://www.w3.org/2000/svg" role="img">
  <circle cx="60" cy="60" r="38" fill="none"
          stroke="#292929" stroke-width="7"/>
  <circle cx="60" cy="60" r="38" fill="none"
          stroke="$color" stroke-width="7"
          stroke-linecap="round"
          stroke-dasharray="$dash $gap"
          transform="rotate(-90 60 60)"/>
  <text x="60" y="57" text-anchor="middle"
        fill="#FFFFFF" font-size="21" font-family="Arial"
        font-weight="bold">$display%</text>
  <text x="60" y="73" text-anchor="middle"
        fill="#A0A0A0" font-size="8" font-family="Arial">CURRENT</text>
</svg>
"@
    return $svg
}

# ------------------------------------------
# LIBREHARDWAREMONITOR TEMPERATURES
# ------------------------------------------

function Find-LHMSensor($nodes, $sensorId) {
    foreach ($node in $nodes) {
        if ($sensorId -and $node.SensorId -eq $sensorId) { return $node }
        if ($node.Children) {
            $found = Find-LHMSensor $node.Children $sensorId
            if ($null -ne $found) { return $found }
        }
    }
    return $null
}

function Find-LHMHardwareTemperature($nodes, $hardwarePattern, $sensorPattern, $insideHardware = $false) {
    foreach ($node in $nodes) {
        $hardwareFound = $insideHardware
        if ([string]$node.Text -match $hardwarePattern) {
            $hardwareFound = $true
        }

        if ($hardwareFound -and $node.Type -eq "Temperature" -and
            [string]$node.Value -and [string]$node.Text -match $sensorPattern) {
            return $node
        }

        if ($node.Children) {
            $found = Find-LHMHardwareTemperature $node.Children $hardwarePattern $sensorPattern $hardwareFound
            if ($null -ne $found) { return $found }
        }
    }
    return $null
}

function Get-Temperature($kind) {
    try {
        $data = Invoke-RestMethod -Uri "http://127.0.0.1:8085/data.json" -TimeoutSec 2 -ErrorAction Stop
        $sensor = $null

        if ($kind -eq "GPU") {
            # Search only inside a graphics-adapter hardware node.
            $sensor = Find-LHMHardwareTemperature $data "NVIDIA|GeForce|RTX|GTX|Radeon|Intel Arc|GPU" "GPU Core|GPU Temperature|Core"
        }
        elseif ($kind -eq "CPU") {
            # Search only inside a CPU hardware node, preferring package temperatures.
            $sensor = Find-LHMHardwareTemperature $data "AMD Ryzen|AMD CPU|Intel Core|Intel CPU|CPU" "Package|Tctl/Tdie|Die|Core"
        }

        if ($null -ne $sensor) {
            $number = [regex]::Match([string]$sensor.Value, '-?\d+(\.\d+)?')
            if ($number.Success) {
                return [math]::Round([double]::Parse($number.Value, [Globalization.CultureInfo]::InvariantCulture), 0)
            }
        }
    }
    catch {
        return "N/A"
    }
    return "N/A"
}

# ------------------------------------------
# MAIN MONITORING LOOP
# ------------------------------------------

# DETECT HARDWARE NAMES FOR THIS PC
$processorName = "Processor information unavailable"
$gpuName = "Graphics adapter unavailable"

try {
    $processor = Get-CimInstance Win32_Processor -ErrorAction Stop |
        Select-Object -First 1
    if ($processor.Name) {
        $processorName = ([string]$processor.Name).Trim() -replace '\s+Processor\s*$', ''
    }
}
catch {}

try {
    $videoAdapters = @(Get-CimInstance Win32_VideoController -ErrorAction Stop |
        Where-Object {
            $_.Name -and
            $_.Name -notmatch 'Microsoft Basic|Remote Display|Virtual Display|Parsec|Indirect Display'
        })

    $preferredGpu = $videoAdapters |
        Where-Object { $_.Name -match 'NVIDIA|GeForce|RTX|GTX|Radeon RX|Intel Arc' } |
        Select-Object -First 1

    if ($preferredGpu) {
        $gpuName = ([string]$preferredGpu.Name).Trim() -replace '\s+Graphics\s*$', ''
    }
    elseif ($videoAdapters.Count -gt 0) {
        $gpuName = ([string]$videoAdapters[0].Name).Trim() -replace '\s+Graphics\s*$', ''
    }
}
catch {}

$processorNameHTML = [System.Net.WebUtility]::HtmlEncode($processorName)
$gpuNameHTML = [System.Net.WebUtility]::HtmlEncode($gpuName)

$previousNetwork = $null
$previousTime = Get-Date

while ($true) {

    # CPU USAGE
    $cpu = Get-CounterValue '\Processor(_Total)\% Processor Time'

    # RAM USAGE
    $os = Get-CimInstance Win32_OperatingSystem

    $totalRAM = $os.TotalVisibleMemorySize / 1MB
    $freeRAM = $os.FreePhysicalMemory / 1MB

    $usedRAM = [math]::Round(
        $totalRAM - $freeRAM, 1
    )

    $ramPercent = [math]::Round(
        ($usedRAM / $totalRAM) * 100, 1
    )

    # GPU USAGE
    $gpu = 0

    try {

        $gpuResult = Get-Counter `
            '\GPU Engine(*)\Utilization Percentage' `
            -ErrorAction Stop

        if ($gpuResult.CounterSamples.Count -gt 0) {

            $gpuValue = (
                $gpuResult.CounterSamples |
                Measure-Object -Property CookedValue -Maximum
            ).Maximum

            $gpu = [math]::Round(
                [math]::Max(0, [math]::Min(100, $gpuValue)), 1
            )
        }
    }
    catch {
        $gpu = 0
    }

    # DISK ACTIVITY
    $disk = Get-CounterValue '\PhysicalDisk(_Total)\% Disk Time'

    # CPU AND GPU TEMPERATURE
    $cpuTemp = Get-Temperature "CPU"
    $gpuTemp = Get-Temperature "GPU"
    Write-Host "CPU Temperature: $cpuTemp"
    Write-Host "GPU Temperature: $gpuTemp"

    # NETWORK SPEED
    $download = 0
    $upload = 0

    try {

        $network = Get-NetAdapterStatistics `
            -ErrorAction Stop |
            Where-Object {
                $_.Name -and $_.ReceivedBytes -ge 0
            }

        $received = ($network |
            Measure-Object ReceivedBytes -Sum).Sum

        $sent = ($network |
            Measure-Object SentBytes -Sum).Sum

        $currentTime = Get-Date

        if ($null -ne $previousNetwork) {

            $seconds = (
                $currentTime - $previousTime
            ).TotalSeconds

            if ($seconds -gt 0) {

                $download = [math]::Round(
                    [math]::Max(
                        0,
                        ($received - $previousNetwork.Received) /
                        $seconds / 1048576
                    ), 2
                )

                $upload = [math]::Round(
                    [math]::Max(
                        0,
                        ($sent - $previousNetwork.Sent) /
                        $seconds / 1048576
                    ), 2
                )
            }
        }

        $previousNetwork = @{
            Received = $received
            Sent = $sent
        }

        $previousTime = $currentTime
    }
    catch {
        $download = 0
        $upload = 0
    }

    # SYSTEM UPTIME
    $bootTime = $os.LastBootUpTime
    $uptime = (Get-Date) - $bootTime

    $uptimeText = "{0}D {1}H {2}M" -f `
        $uptime.Days, $uptime.Hours, $uptime.Minutes

    # DATE AND TIME
    $time = Get-Date -Format "hh:mm:ss tt"
    $date = Get-Date -Format "ddd, dd MMM yyyy"


    # SPOTIFY NOW PLAYING

try {

    if ($env:PCDASHBOARD_SPOTIFY_EXE -and (Test-Path $env:PCDASHBOARD_SPOTIFY_EXE)) {
        $spotifyRaw = & $env:PCDASHBOARD_SPOTIFY_EXE 2>$null
    }
    elseif (Get-Command py -ErrorAction SilentlyContinue) {
        $spotifyRaw = & py -3 $spotifyScript 2>$null
    }
    else {
        throw "Spotify helper is unavailable"
    }

    $spotifyData = ($spotifyRaw -join "`n") |
        ConvertFrom-Json -ErrorAction Stop

    if ($spotifyData.available) {

        $spotifyTitle = [string]$spotifyData.title
        $spotifyArtist = [string]$spotifyData.artist
        $spotifyAlbum = [string]$spotifyData.album
        $spotifyStatus = [string]$spotifyData.status

    }
    else {

        $spotifyTitle = "Nothing playing"
        $spotifyArtist = "Spotify not active"
        $spotifyAlbum = ""
        $spotifyStatus = "NO MUSIC"

    }

}
catch {

    $spotifyTitle = "Spotify unavailable"
    $spotifyArtist = "Check Python setup"
    $spotifyAlbum = ""
    $spotifyStatus = "OFFLINE"

}

# Protect HTML from special characters
$spotifyTitleHTML = [System.Net.WebUtility]::HtmlEncode($spotifyTitle)
$spotifyArtistHTML = [System.Net.WebUtility]::HtmlEncode($spotifyArtist)
$spotifyAlbumHTML = [System.Net.WebUtility]::HtmlEncode($spotifyAlbum)
$spotifyStatusHTML = [System.Net.WebUtility]::HtmlEncode($spotifyStatus)

    # --------------------------------------
    # UPDATE GRAPH HISTORY
    # --------------------------------------

    $cpuHistory += $cpu
    $gpuHistory += $gpu

    if ($cpuHistory.Count -gt 60) {
        $cpuHistory = @(
            $cpuHistory | Select-Object -Last 60
        )
    }

    if ($gpuHistory.Count -gt 60) {
        $gpuHistory = @(
            $gpuHistory | Select-Object -Last 60
        )
    }

    $cpuGraph = Make-Graph $cpuHistory "#FFFFFF"
    $gpuGraph = Make-Graph $gpuHistory "#FFFFFF"
    $ramGraph = Make-Graph @($ramPercent) "#FFFFFF"
    $diskGraph = Make-Graph @($disk) "#FFFFFF"

    # --------------------------------------
    # CREATE MONOCHROME DASHBOARD
    # --------------------------------------

    $html = @"
<!DOCTYPE html>
<html><head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
<meta http-equiv="refresh" content="10">
<title>PC Dashboard</title>
<style>
*{box-sizing:border-box}
html,body{margin:0;width:100%;height:100%;background:#000;color:#f5f5f5;font-family:Arial,sans-serif;overflow:hidden}
body{width:100vw;height:100vh;min-height:0;padding:8px 10px;display:flex;flex-direction:column;gap:6px;overflow:hidden}
.header{height:28px;display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid #252525;padding:0 2px 5px;flex-shrink:0}
.brand{font-size:15px;font-weight:700;letter-spacing:1.2px}.meta{font-size:9px;color:#bbb}
.grid{display:grid;gap:6px;min-height:0;min-width:0;flex:1 1 0;align-items:stretch}
.top-grid{grid-template-columns:repeat(2,minmax(0,1fr));grid-template-rows:minmax(0,1fr);flex:1.15 1 0}
.three-grid{grid-template-columns:repeat(3,minmax(0,1fr));grid-template-rows:minmax(0,1fr);flex:1 1 0}
.card{width:100%;height:100%;min-width:0;min-height:0;padding:6px 8px;background:#090909;border:1px solid #303030;border-radius:7px;display:flex;flex-direction:row;align-items:center;justify-content:flex-start;gap:7px;overflow:hidden}
.card>svg.gauge{display:block;width:72px!important;height:72px!important;min-width:72px;max-width:72px;flex:0 0 72px}
.card>.info{min-width:0;flex:1 1 0;overflow:hidden}
.info{min-width:0;flex:1;overflow:hidden}
.heading{font-size:11px;font-weight:700;margin-bottom:3px}
.sub{font-size:8px;color:#aaa;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;margin-bottom:4px}
.value{font-size:13px;font-weight:700;margin:3px 0}
.small{font-size:8px;color:#bbb;line-height:1.6;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.music{height:58px;flex-shrink:0;display:flex;align-items:center;gap:9px;padding:5px 8px;background:#090909;border:1px solid #303030;border-radius:7px}
.album{width:44px;height:44px;object-fit:cover;border-radius:4px;flex-shrink:0}
.music-info{min-width:0;flex:1}.music-status{font-size:7px;color:#888}
.music-title{font-size:10px;font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.music-artist{font-size:8px;color:#aaa;margin-top:2px}
.controls{font-size:12px;white-space:nowrap;letter-spacing:2px;font-family:Arial,sans-serif}
.progress{width:25%;min-width:65px}.track{height:4px;background:#292929;border-radius:4px}
.track i{display:block;width:0;height:100%;background:#fff}
.times{display:flex;justify-content:space-between;font-size:7px;color:#888;margin-top:3px}
@media(max-height:540px){body{padding:5px 7px;gap:4px}.grid{gap:4px}.card{padding:4px 6px}.gauge{width:60px;height:60px}.music{height:52px}.album{width:38px;height:38px}}
</style></head><body>
<div class="header"><div class="brand">PC DASHBOARD</div><div class="meta">USB CONNECTED &nbsp; | &nbsp; $date &nbsp; $time</div></div>
<div class="grid top-grid">
 <section class="card">$cpuGraph<div class="info"><div class="heading">CPU</div><div class="sub">$processorNameHTML</div><div class="value">$cpu% &nbsp; · &nbsp; $cpuTemp&deg;C</div><div class="small">Processor utilization</div></div></section>
 <section class="card">$gpuGraph<div class="info"><div class="heading">GPU</div><div class="sub">$gpuNameHTML</div><div class="value">$gpu% &nbsp; · &nbsp; $gpuTemp&deg;C</div><div class="small">Graphics utilization</div></div></section>
</div>
<div class="grid three-grid">
 <section class="card">$ramGraph<div class="info"><div class="heading">RAM</div><div class="sub">Memory</div><div class="value">$ramPercent%</div><div class="small">$usedRAM / $([math]::Round($totalRAM,1)) GB</div></div></section>
 <section class="card">$diskGraph<div class="info"><div class="heading">DISK ACTIVITY</div><div class="sub">Physical disk</div><div class="value">$disk%</div><div class="small">System storage activity</div></div></section>
 <section class="card"><div class="info"><div class="heading">INTERFACES</div><div class="small">Download: $download MB/s</div><div class="small">Upload: $upload MB/s</div><div class="small">Uptime: $uptimeText</div></div></section>
</div>
<div class="grid three-grid">
 <section class="card"><div class="info"><div class="heading">CPU TEMPERATURE</div><div class="value">$cpuTemp&deg;C</div><div class="small">Processor sensor</div></div></section>
 <section class="card"><div class="info"><div class="heading">GPU TEMPERATURE</div><div class="value">$gpuTemp&deg;C</div><div class="small">Graphics sensor</div></div></section>
 <section class="card"><div class="info"><div class="heading">SYSTEM</div><div class="value">$time</div><div class="small">$date</div></div></section>
</div>
<div class="music"><img class="album" src="album_art.jpg" alt="Album artwork"><div class="music-info"><div class="music-status">NOW PLAYING · $spotifyStatusHTML</div><div class="music-title">$spotifyTitleHTML</div><div class="music-artist">$spotifyArtistHTML</div></div><div class="controls">SHUFFLE &nbsp; PREV &nbsp; PLAY &nbsp; NEXT &nbsp; REPEAT</div><div class="progress"><div class="track"><i></i></div><div class="times"><span>--:--</span><span>--:--</span></div></div></div>
</body></html>
"@

    # --------------------------------------
    # SAVE AND TRANSFER THROUGH USB
    # --------------------------------------

    Set-Content -Path $tempFile -Value $html -Encoding UTF8

    Move-Item -Path $tempFile -Destination $htmlFile -Force

    & $adb -s $device push $htmlFile `
        /sdcard/PCDashboard/index.html | Out-Null

      $artFile = "$folder\album_art.jpg"

if (Test-Path $artFile) {
    & $adb -s $device push $artFile /sdcard/PCDashboard/album_art.jpg | Out-Null
}

    Write-Host "Updated: $time | CPU: $cpu% | GPU: $gpu% | RAM: $ramPercent% | Disk: $disk%"

    Start-Sleep -Seconds 5

}
