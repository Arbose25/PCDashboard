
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

function Make-Graph($history, $color, $displayText = $null, $caption = "CURRENT") {

    if ($history.Count -eq 0) { $history = @(0) }
    $latest = [math]::Max(0, [math]::Min(100, [double]$history[-1]))
    $circumference = 2 * [math]::PI * 38
    $dash = [math]::Round($circumference * $latest / 100, 2)
    $gap = [math]::Round($circumference - $dash, 2)
    if ([string]::IsNullOrWhiteSpace($displayText)) { $displayText = ([math]::Round($latest, 0).ToString() + "%") }

    $svg = @"
<svg class="gauge" viewBox="0 0 120 120" width="76" height="76"
     xmlns="http://www.w3.org/2000/svg" role="img">
  <circle cx="60" cy="60" r="38" fill="none" stroke="#292929" stroke-width="7"/>
  <circle cx="60" cy="60" r="38" fill="none" stroke="$color" stroke-width="7"
          stroke-linecap="round" stroke-dasharray="$dash $gap"
          transform="rotate(-90 60 60)"/>
  <text x="60" y="57" text-anchor="middle" fill="#FFFFFF" font-size="19"
        font-family="Arial" font-weight="bold">$displayText</text>
  <text x="60" y="73" text-anchor="middle" fill="#A0A0A0"
        font-size="9" font-family="Arial">$caption</text>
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
    $cpuTempNumber = 0
    $gpuTempNumber = 0
    if ("$cpuTemp" -match '^\d+(\.\d+)?
    # --------------------------------------
    # CREATE MONOCHROME DASHBOARD
    # --------------------------------------

    $html = @"
<!DOCTYPE html>
<html><head>
<meta charset="UTF-8">
<meta name="viewport" content="width=1024, height=600, initial-scale=1, maximum-scale=1, user-scalable=no">
<title>PC Dashboard</title>
<style>
html,body{margin:0;padding:0;width:100%;height:100%;background:#000;color:#f5f5f5;font-family:Arial,sans-serif;overflow:hidden}
body{padding:6px 9px}
table{border-collapse:separate;border-spacing:5px 4px;table-layout:fixed;width:100%;height:100%}
td{padding:6px 8px;background:#090909;border:1px solid #303030;border-radius:6px;vertical-align:middle;overflow:hidden}
.header{height:30px;background:#000;border:0;padding:0 2px}
.brand{font-size:18px;font-weight:bold;letter-spacing:1px}.meta{font-size:10px;color:#aaa;text-align:right}
.gauge{width:78px;height:78px;vertical-align:middle}
.metric{display:inline-block;vertical-align:middle;width:calc(100% - 86px);overflow:hidden}
.heading{font-size:15px;font-weight:bold;margin-bottom:4px}
.sub{font-size:11px;color:#aaa;white-space:nowrap;overflow:hidden}
.value{font-size:17px;font-weight:bold;margin:4px 0}
.small{font-size:11px;color:#bbb;line-height:1.5}
.music{height:58px;padding:4px 7px}
.album{width:48px;height:48px;vertical-align:middle;object-fit:cover}
.songinfo{display:inline-block;vertical-align:middle;width:27%;padding-left:8px;overflow:hidden}
.musicstatus{font-size:9px;color:#888}.song{font-size:12px;font-weight:bold;white-space:nowrap;overflow:hidden}.artist{font-size:10px;color:#aaa}
.controls{display:inline-block;vertical-align:middle;width:31%;text-align:center;white-space:nowrap}
.control{display:inline-block;width:30px;height:30px;margin:0 3px;vertical-align:middle}
.control svg{width:24px;height:24px;fill:none;stroke:#fff;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.control.play svg{fill:#fff;stroke:#fff}
.progress{display:inline-block;vertical-align:middle;width:24%;height:4px;background:#292929}
.progress span{display:block;width:0;height:4px;background:#fff}
.footer{height:20px;background:#000;border:0;color:#999;font-size:10px;padding:0 3px}
</style></head><body>
<table>
<tr style="height:7%"><td colspan="6" class="header"><table style="height:auto;border:0;border-spacing:0"><tr><td style="background:#000;border:0;padding:0" class="brand">PC DASHBOARD</td><td style="background:#000;border:0;padding:0" class="meta">USB CONNECTED &nbsp; | &nbsp; $date &nbsp; $time</td></tr></table></td></tr>
<tr style="height:25%">
<td colspan="3">$cpuGraph<div class="metric"><div class="heading">CPU</div><div class="sub">$processorNameHTML</div><div class="value">$cpu% &nbsp; | &nbsp; $cpuTemp&#176;C</div><div class="small">Processor utilization</div></div></td>
<td colspan="3">$gpuGraph<div class="metric"><div class="heading">GPU</div><div class="sub">$gpuNameHTML</div><div class="value">$gpu% &nbsp; | &nbsp; $gpuTemp&#176;C</div><div class="small">Graphics utilization</div></div></td>
</tr>
<tr style="height:22%">
<td colspan="2">$ramGraph<div class="metric"><div class="heading">RAM</div><div class="sub">Memory</div><div class="value">$ramPercent%</div><div class="small">$usedRAM / $([math]::Round($totalRAM,1)) GB</div></div></td>
<td colspan="2">$diskGraph<div class="metric"><div class="heading">DISK ACTIVITY</div><div class="sub">Physical disk</div><div class="value">$disk%</div><div class="small">System storage activity</div></div></td>
<td colspan="2"><div class="heading">NETWORK</div><div class="small">Download: $download MB/s<br>Upload: $upload MB/s<br>Uptime: $uptimeText</div></td>
</tr>
<tr style="height:22%">
<td colspan="3">$cpuTempGraph<div class="metric"><div class="heading">CPU TEMPERATURE</div><div class="value">$cpuTemp&#176;C</div><div class="small">Processor sensor</div></div></td>
<td colspan="3">$gpuTempGraph<div class="metric"><div class="heading">GPU TEMPERATURE</div><div class="value">$gpuTemp&#176;C</div><div class="small">Graphics sensor</div></div></td>
</tr>
<tr style="height:12%"><td colspan="6" class="music"><img class="album" src="album_art.jpg" alt="Album artwork"><div class="songinfo"><div class="musicstatus">NOW PLAYING · $spotifyStatusHTML</div><div class="song">$spotifyTitleHTML</div><div class="artist">$spotifyArtistHTML</div></div><div class="controls"><span class="control">$shuffleIcon</span><span class="control">$previousIcon</span><span class="control play">$playIcon</span><span class="control">$nextIcon</span><span class="control">$repeatIcon</span></div><div class="progress"><span></span></div></td></tr>
<tr style="height:5%"><td colspan="6" class="footer">SYSTEM UPTIME: $uptimeText &nbsp; | &nbsp; $date &nbsp; $time</td></tr>
</table></body></html>
"@

    # --------------------------------------
    # SAVE AND TRANSFER THROUGH USB
    # --------------------------------------

    Set-Content -Path $tempFile -Value $html -Encoding UTF8

    Move-Item -Path $tempFile -Destination $htmlFile -Force

    & $adb -s $device push $htmlFile /sdcard/PCDashboard/index.html | Out-Null

    if ($spotifyData.artwork_updated -and (Test-Path "$folder\album_art.jpg")) {
        & $adb -s $device push "$folder\album_art.jpg" /sdcard/PCDashboard/album_art.jpg | Out-Null
    }

    Write-Host "Updated: $time | CPU: $cpu% | GPU: $gpu% | RAM: $ramPercent% | Disk: $disk%"

    Start-Sleep -Seconds 10

}
) { $cpuTempNumber = [double]$cpuTemp }
    if ("$gpuTemp" -match '^\d+(\.\d+)?
    # --------------------------------------
    # CREATE MONOCHROME DASHBOARD
    # --------------------------------------

    $html = @"
<!DOCTYPE html>
<html><head>
<meta charset="UTF-8">
<meta name="viewport" content="width=1024, height=600, initial-scale=1, maximum-scale=1, user-scalable=no">
<meta http-equiv="refresh" content="10">
<title>PC Dashboard</title>
<style>
html,body{margin:0;padding:0;width:100%;height:100%;background:#000;color:#f5f5f5;font-family:Arial,sans-serif;overflow:hidden}
body{padding:7px 9px}
table{border-collapse:separate;border-spacing:5px 5px;table-layout:fixed;width:100%;height:100%}
td{padding:5px 7px;background:#090909;border:1px solid #303030;border-radius:6px;vertical-align:middle;overflow:hidden}
.two{width:50%}.three{width:33.333%}
.header{height:25px;background:#000;border:0;padding:0 2px}
.brand{font-size:15px;font-weight:bold;letter-spacing:1px}.meta{font-size:8px;color:#aaa;text-align:right}
.gauge{width:66px;height:66px;vertical-align:middle}
.metric{display:inline-block;vertical-align:middle;width:calc(100% - 76px);overflow:hidden}
.heading{font-size:11px;font-weight:bold;margin-bottom:3px}
.sub{font-size:8px;color:#aaa;white-space:nowrap;overflow:hidden}
.value{font-size:13px;font-weight:bold;margin:3px 0}
.small{font-size:8px;color:#bbb;line-height:1.5}
.music{height:54px;padding:4px 7px}
.album{width:44px;height:44px;vertical-align:middle;object-fit:cover}
.songinfo{display:inline-block;vertical-align:middle;width:25%;padding-left:7px;overflow:hidden}
.musicstatus{font-size:7px;color:#888}.song{font-size:10px;font-weight:bold;white-space:nowrap;overflow:hidden}.artist{font-size:8px;color:#aaa}
.controls{font-size:8px;letter-spacing:1px;text-align:center;white-space:nowrap}
.progress{height:4px;background:#292929}.progress span{display:block;width:0;height:4px;background:#fff}
</style></head><body>
<table>
<tr style="height:30px"><td colspan="6" class="header"><table style="height:auto;border:0;border-spacing:0"><tr><td style="background:#000;border:0;padding:0" class="brand">PC DASHBOARD</td><td style="background:#000;border:0;padding:0" class="meta">USB CONNECTED &nbsp; | &nbsp; $date &nbsp; $time</td></tr></table></td></tr>
<tr style="height:26%">
<td colspan="3" class="two">$cpuGraph<div class="metric"><div class="heading">CPU</div><div class="sub">$processorNameHTML</div><div class="value">$cpu% &nbsp; · &nbsp; $cpuTemp&deg;C</div><div class="small">Processor utilization</div></div></td>
<td colspan="3" class="two">$gpuGraph<div class="metric"><div class="heading">GPU</div><div class="sub">$gpuNameHTML</div><div class="value">$gpu% &nbsp; · &nbsp; $gpuTemp&deg;C</div><div class="small">Graphics utilization</div></div></td>
</tr>
<tr style="height:22%">
<td colspan="2" class="three">$ramGraph<div class="metric"><div class="heading">RAM</div><div class="sub">Memory</div><div class="value">$ramPercent%</div><div class="small">$usedRAM / $([math]::Round($totalRAM,1)) GB</div></div></td>
<td colspan="2" class="three">$diskGraph<div class="metric"><div class="heading">DISK ACTIVITY</div><div class="sub">Physical disk</div><div class="value">$disk%</div><div class="small">System storage activity</div></div></td>
<td colspan="2" class="three"><div class="heading">INTERFACES</div><div class="small">Download: $download MB/s<br>Upload: $upload MB/s<br>Uptime: $uptimeText</div></td>
</tr>
<tr style="height:22%">
<td colspan="2" class="three"><div class="heading">CPU TEMPERATURE</div><div class="value">$cpuTemp&deg;C</div><div class="small">Processor sensor</div></td>
<td colspan="2" class="three"><div class="heading">GPU TEMPERATURE</div><div class="value">$gpuTemp&deg;C</div><div class="small">Graphics sensor</div></td>
<td colspan="2" class="three"><div class="heading">SYSTEM</div><div class="value">$time</div><div class="small">$date</div></td>
</tr>
<tr style="height:56px"><td colspan="6" class="music"><img class="album" src="album_art.jpg" alt="Album artwork"><div class="songinfo"><div class="musicstatus">NOW PLAYING · $spotifyStatusHTML</div><div class="song">$spotifyTitleHTML</div><div class="artist">$spotifyArtistHTML</div></div><span class="controls">SHUFFLE &nbsp; PREV &nbsp; PLAY &nbsp; NEXT &nbsp; REPEAT</span><div class="progress"><span></span></div></td></tr>
</table></body></html>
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
) { $gpuTempNumber = [double]$gpuTemp }
    $cpuTempGraph = Make-Graph @([math]::Min(100, $cpuTempNumber)) "#FFFFFF" ($cpuTemp.ToString() + "&#176;") "TEMP"
    $gpuTempGraph = Make-Graph @([math]::Min(100, $gpuTempNumber)) "#FFFFFF" ($gpuTemp.ToString() + "&#176;") "TEMP"

    $shuffleIcon = '<svg viewBox="0 0 24 24"><path d="M16 3h5v5M4 20L21 3M21 16v5h-5M4 4l5 5m4 4 3 3" /></svg>'
    $previousIcon = '<svg viewBox="0 0 24 24"><path d="M6 5v14M19 5L8 12l11 7z" /></svg>'
    $nextIcon = '<svg viewBox="0 0 24 24"><path d="M18 5v14M5 5l11 7-11 7z" /></svg>'
    $repeatIcon = '<svg viewBox="0 0 24 24"><path d="M17 2l4 4-4 4M3 11V9a3 3 0 0 1 3-3h15M7 22l-4-4 4-4m14-1v2a3 3 0 0 1-3 3H3" /></svg>'
    if ($spotifyStatus -match 'PLAYING') {
        $playIcon = '<svg viewBox="0 0 24 24"><path d="M8 5v14M16 5v14" /></svg>'
    } else {
        $playIcon = '<svg viewBox="0 0 24 24"><path d="M7 4l13 8-13 8z" /></svg>'
    }

    # --------------------------------------
    # CREATE MONOCHROME DASHBOARD
    # --------------------------------------

    $html = @"
<!DOCTYPE html>
<html><head>
<meta charset="UTF-8">
<meta name="viewport" content="width=1024, height=600, initial-scale=1, maximum-scale=1, user-scalable=no">
<meta http-equiv="refresh" content="10">
<title>PC Dashboard</title>
<style>
html,body{margin:0;padding:0;width:100%;height:100%;background:#000;color:#f5f5f5;font-family:Arial,sans-serif;overflow:hidden}
body{padding:7px 9px}
table{border-collapse:separate;border-spacing:5px 5px;table-layout:fixed;width:100%;height:100%}
td{padding:5px 7px;background:#090909;border:1px solid #303030;border-radius:6px;vertical-align:middle;overflow:hidden}
.two{width:50%}.three{width:33.333%}
.header{height:25px;background:#000;border:0;padding:0 2px}
.brand{font-size:15px;font-weight:bold;letter-spacing:1px}.meta{font-size:8px;color:#aaa;text-align:right}
.gauge{width:66px;height:66px;vertical-align:middle}
.metric{display:inline-block;vertical-align:middle;width:calc(100% - 76px);overflow:hidden}
.heading{font-size:11px;font-weight:bold;margin-bottom:3px}
.sub{font-size:8px;color:#aaa;white-space:nowrap;overflow:hidden}
.value{font-size:13px;font-weight:bold;margin:3px 0}
.small{font-size:8px;color:#bbb;line-height:1.5}
.music{height:54px;padding:4px 7px}
.album{width:44px;height:44px;vertical-align:middle;object-fit:cover}
.songinfo{display:inline-block;vertical-align:middle;width:25%;padding-left:7px;overflow:hidden}
.musicstatus{font-size:7px;color:#888}.song{font-size:10px;font-weight:bold;white-space:nowrap;overflow:hidden}.artist{font-size:8px;color:#aaa}
.controls{font-size:8px;letter-spacing:1px;text-align:center;white-space:nowrap}
.progress{height:4px;background:#292929}.progress span{display:block;width:0;height:4px;background:#fff}
</style></head><body>
<table>
<tr style="height:30px"><td colspan="6" class="header"><table style="height:auto;border:0;border-spacing:0"><tr><td style="background:#000;border:0;padding:0" class="brand">PC DASHBOARD</td><td style="background:#000;border:0;padding:0" class="meta">USB CONNECTED &nbsp; | &nbsp; $date &nbsp; $time</td></tr></table></td></tr>
<tr style="height:26%">
<td colspan="3" class="two">$cpuGraph<div class="metric"><div class="heading">CPU</div><div class="sub">$processorNameHTML</div><div class="value">$cpu% &nbsp; · &nbsp; $cpuTemp&deg;C</div><div class="small">Processor utilization</div></div></td>
<td colspan="3" class="two">$gpuGraph<div class="metric"><div class="heading">GPU</div><div class="sub">$gpuNameHTML</div><div class="value">$gpu% &nbsp; · &nbsp; $gpuTemp&deg;C</div><div class="small">Graphics utilization</div></div></td>
</tr>
<tr style="height:22%">
<td colspan="2" class="three">$ramGraph<div class="metric"><div class="heading">RAM</div><div class="sub">Memory</div><div class="value">$ramPercent%</div><div class="small">$usedRAM / $([math]::Round($totalRAM,1)) GB</div></div></td>
<td colspan="2" class="three">$diskGraph<div class="metric"><div class="heading">DISK ACTIVITY</div><div class="sub">Physical disk</div><div class="value">$disk%</div><div class="small">System storage activity</div></div></td>
<td colspan="2" class="three"><div class="heading">INTERFACES</div><div class="small">Download: $download MB/s<br>Upload: $upload MB/s<br>Uptime: $uptimeText</div></td>
</tr>
<tr style="height:22%">
<td colspan="2" class="three"><div class="heading">CPU TEMPERATURE</div><div class="value">$cpuTemp&deg;C</div><div class="small">Processor sensor</div></td>
<td colspan="2" class="three"><div class="heading">GPU TEMPERATURE</div><div class="value">$gpuTemp&deg;C</div><div class="small">Graphics sensor</div></td>
<td colspan="2" class="three"><div class="heading">SYSTEM</div><div class="value">$time</div><div class="small">$date</div></td>
</tr>
<tr style="height:56px"><td colspan="6" class="music"><img class="album" src="album_art.jpg" alt="Album artwork"><div class="songinfo"><div class="musicstatus">NOW PLAYING · $spotifyStatusHTML</div><div class="song">$spotifyTitleHTML</div><div class="artist">$spotifyArtistHTML</div></div><span class="controls">SHUFFLE &nbsp; PREV &nbsp; PLAY &nbsp; NEXT &nbsp; REPEAT</span><div class="progress"><span></span></div></td></tr>
</table></body></html>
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
