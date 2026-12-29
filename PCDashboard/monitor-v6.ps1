
# ==========================================
# PC DASHBOARD V2 - MONOCHROME
# Huawei T1-701us | Android 4.4.2+
# Windows 11 | USB ADB ONLY
# ==========================================

$adb = if ($env:PCDASHBOARD_ADB) { $env:PCDASHBOARD_ADB } else { Join-Path $PSScriptRoot "platform-tools\adb.exe" }
$folder = if ($env:PCDASHBOARD_ROOT) { $env:PCDASHBOARD_ROOT } else { $PSScriptRoot }
$htmlFile = Join-Path $folder "index.html"
$tempFile = Join-Path $folder ("index." + $PID + ".tmp.html")
$artworkFile = Join-Path $folder "album_art.jpg"
$tempArtworkFile = Join-Path $folder ("album_art." + $PID + ".tmp")
$artworkMetaFile = Join-Path $folder "album_art.meta"
$tempMetaFile = Join-Path $folder ("album_art.meta." + $PID + ".tmp")
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$invCulture = [System.Globalization.CultureInfo]::InvariantCulture
$pollIntervalMs = 5000

$device = $env:PCDASHBOARD_DEVICE

$spotifyTitle = "Nothing playing"
$spotifyArtist = "Open Spotify to start"
$spotifyAlbum = ""
$spotifyStatus = "NO MUSIC"

# ------------------------------------------
# SINGLE-INSTANCE GUARD
# ------------------------------------------

$createdNewMutex = $false
$monitorMutex = New-Object System.Threading.Mutex($true, "Local\PCDashboardMonitor", [ref]$createdNewMutex)
if (-not $createdNewMutex) {
    Write-Host "PC Dashboard monitor is already running."
    exit 0
}

# ------------------------------------------
# CHECK ADB
# ------------------------------------------

Write-Host "=================================="
Write-Host "     PC DASHBOARD V2"
Write-Host "        MONOCHROME"
Write-Host "=================================="

if (!(Test-Path $adb)) {
    Write-Host "ADB executable not found: $adb"
    $monitorMutex.ReleaseMutex()
    $monitorMutex.Dispose()
    exit 1
}

& $adb start-server | Out-Null

if ([string]::IsNullOrWhiteSpace($device)) {
    $deviceLine = & $adb devices | Select-Object -Skip 1 | Where-Object { $_ -match '^\S+\s+device$' } | Select-Object -First 1
    if ($deviceLine) { $device = ($deviceLine -split '\s+')[0] }
}

if ([string]::IsNullOrWhiteSpace($device)) {
    Write-Host "No authorized Android device found. Connect the device and enable USB debugging."
    $monitorMutex.ReleaseMutex()
    $monitorMutex.Dispose()
    exit 1
}

$state = & $adb -s $device get-state 2>&1
if ($LASTEXITCODE -ne 0 -or "$state".Trim() -ne "device") {
    Write-Host "Android device not ready or authorization is pending."
    Write-Host $state
    $monitorMutex.ReleaseMutex()
    $monitorMutex.Dispose()
    exit 1
}

& $adb -s $device shell mkdir -p /sdcard/PCDashboard | Out-Null

Write-Host "Android device connected: $device"
Write-Host "Starting low-overhead monitoring (5s interval, native WinRT Spotify)..."
Write-Host "Press CTRL+C to stop."

# ------------------------------------------
# LOW-OVERHEAD MEMORY READER (NO WMI)
# ------------------------------------------

$nativeMemReady = $false
try {
    if (-not ("PCDashboard.NativeMemory" -as [type])) {
        Add-Type -Namespace "PCDashboard" -Name "NativeMemory" -MemberDefinition @"
[System.Runtime.InteropServices.StructLayout(System.Runtime.InteropServices.LayoutKind.Sequential, CharSet = System.Runtime.InteropServices.CharSet.Auto)]
public class MEMORYSTATUSEX {
    public uint dwLength;
    public uint dwMemoryLoad;
    public ulong ullTotalPhys;
    public ulong ullAvailPhys;
    public ulong ullTotalPageFile;
    public ulong ullAvailPageFile;
    public ulong ullTotalVirtual;
    public ulong ullAvailVirtual;
    public ulong ullAvailExtendedVirtual;
    public MEMORYSTATUSEX() { this.dwLength = (uint)System.Runtime.InteropServices.Marshal.SizeOf(typeof(MEMORYSTATUSEX)); }
}
[System.Runtime.InteropServices.DllImport("kernel32.dll", CharSet = System.Runtime.InteropServices.CharSet.Auto, SetLastError = true)]
[return: System.Runtime.InteropServices.MarshalAs(System.Runtime.InteropServices.UnmanagedType.Bool)]
public static extern bool GlobalMemoryStatusEx([System.Runtime.InteropServices.In, System.Runtime.InteropServices.Out] MEMORYSTATUSEX lpBuffer);
"@ -ErrorAction Stop
    }
    $nativeMemReady = $true
}
catch {
    $nativeMemReady = $false
}

function Get-MemoryStats {
    if ($nativeMemReady) {
        try {
            $status = New-Object PCDashboard.NativeMemory+MEMORYSTATUSEX
            if ([PCDashboard.NativeMemory]::GlobalMemoryStatusEx($status) -and $status.ullTotalPhys -gt 0) {
                $totalGB = $status.ullTotalPhys / 1GB
                $availGB = $status.ullAvailPhys / 1GB
                $usedGB = [math]::Round([math]::Max(0, $totalGB - $availGB), 1)
                $totalRounded = [math]::Round($totalGB, 1)
                $pct = [math]::Round([math]::Max(0, [math]::Min(100, (($totalGB - $availGB) / $totalGB) * 100)), 1)
                return @{ TotalGB = $totalRounded; UsedGB = $usedGB; Percent = $pct }
            }
        }
        catch {}
    }
    try {
        $os = Get-CimInstance Win32_OperatingSystem -ErrorAction Stop
        $totalGB = $os.TotalVisibleMemorySize / 1MB
        $freeGB = $os.FreePhysicalMemory / 1MB
        $usedGB = [math]::Round([math]::Max(0, $totalGB - $freeGB), 1)
        $pct = [math]::Round(($usedGB / $totalGB) * 100, 1)
        return @{ TotalGB = [math]::Round($totalGB, 1); UsedGB = $usedGB; Percent = $pct }
    }
    catch {
        return @{ TotalGB = 0; UsedGB = 0; Percent = 0 }
    }
}

# ------------------------------------------
# PERSISTENT PERFORMANCE COUNTERS (CPU/DISK)
# ------------------------------------------

$cpuCounter = $null
$diskCounter = $null
try {
    $cpuCounter = New-Object System.Diagnostics.PerformanceCounter("Processor", "% Processor Time", "_Total", $true)
    $null = $cpuCounter.NextValue()
}
catch { $cpuCounter = $null }

try {
    $diskCounter = New-Object System.Diagnostics.PerformanceCounter("PhysicalDisk", "% Disk Time", "_Total", $true)
    $null = $diskCounter.NextValue()
}
catch { $diskCounter = $null }

function Clamp-Percent($value) {
    return [math]::Round([math]::Max(0, [math]::Min(100, [double]$value)), 1)
}

function Read-Counter($counter, $fallbackPath) {
    if ($null -ne $counter) {
        try {
            return Clamp-Percent $counter.NextValue()
        }
        catch {}
    }
    try {
        $sample = Get-Counter -Counter $fallbackPath -ErrorAction Stop
        return Clamp-Percent $sample.CounterSamples[0].CookedValue
    }
    catch {
        return 0
    }
}

function Get-NetworkTotals {
    try {
        [int64]$rx = 0
        [int64]$tx = 0
        $interfaces = [System.Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()
        foreach ($nic in $interfaces) {
            if ($nic.OperationalStatus -ne [System.Net.NetworkInformation.OperationalStatus]::Up) { continue }
            $type = $nic.NetworkInterfaceType
            if ($type -eq [System.Net.NetworkInformation.NetworkInterfaceType]::Loopback -or
                $type -eq [System.Net.NetworkInformation.NetworkInterfaceType]::Tunnel) { continue }
            $stats = $nic.GetIPStatistics()
            if ($stats.BytesReceived -ge 0) { $rx += [int64]$stats.BytesReceived }
            if ($stats.BytesSent -ge 0) { $tx += [int64]$stats.BytesSent }
        }
        return @{ Received = $rx; Sent = $tx }
    }
    catch {
        return $null
    }
}

# ------------------------------------------
# NATIVE IN-PROCESS SPOTIFY (WINRT GSMTC)
# ZERO EXTERNAL EXE, ZERO PYINSTALLER, ZERO TEMP WRITES
# ------------------------------------------

$winrtReady = $false
$asTaskGeneric = $null
$asStreamMethod = $null
$gsmtcManager = $null
$gsmtcRetryAt = [DateTime]::MinValue
$lastTrackKey = $null
$lastArtHash = $null
$lastArtExists = $false

# Seed artwork cache from disk once at startup
try {
    if (Test-Path $artworkMetaFile) {
        $lastTrackKey = [System.IO.File]::ReadAllText($artworkMetaFile, $utf8NoBom)
    }
}
catch { $lastTrackKey = $null }

try {
    if (Test-Path $artworkFile) {
        $sha = [System.Security.Cryptography.SHA256]::Create()
        try {
            $fs = [System.IO.File]::OpenRead($artworkFile)
            try {
                $lastArtHash = [System.BitConverter]::ToString($sha.ComputeHash($fs)) -replace '-', ''
                $lastArtExists = $true
            }
            finally { $fs.Dispose() }
        }
        finally { $sha.Dispose() }
    }
}
catch {
    $lastArtHash = $null
    $lastArtExists = $false
}

try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime -ErrorAction Stop
    $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    })[0]
    $asStreamMethod = [System.IO.WindowsRuntimeStreamExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsStreamForRead' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IInputStream'
    } | Select-Object -First 1

    [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager, Windows.Media.Control, ContentType=WindowsRuntime] | Out-Null
    [Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties, Windows.Media.Control, ContentType=WindowsRuntime] | Out-Null
    [Windows.Storage.Streams.IRandomAccessStreamWithContentType, Windows.Storage.Streams, ContentType=WindowsRuntime] | Out-Null
    [Windows.Storage.Streams.IInputStream, Windows.Storage.Streams, ContentType=WindowsRuntime] | Out-Null

    if ($null -ne $asTaskGeneric -and $null -ne $asStreamMethod) {
        $winrtReady = $true
    }
}
catch {
    $winrtReady = $false
    Write-Host "Native WinRT media API unavailable: $($_.Exception.Message)"
}

function Await-WinRT($winRtTask, $resultType) {
    $asTask = $script:asTaskGeneric.MakeGenericMethod($resultType)
    $netTask = $asTask.Invoke($null, @($winRtTask))
    if (-not $netTask.Wait(3000)) {
        throw "WinRT async operation timed out"
    }
    return $netTask.Result
}

function Get-BytesSha256([byte[]]$bytes) {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        return ([System.BitConverter]::ToString($sha.ComputeHash($bytes)) -replace '-', '')
    }
    finally { $sha.Dispose() }
}

function Get-SpotifyStatus {
    $result = @{
        available = $false
        title = "Nothing playing"
        artist = "Spotify not active"
        album = ""
        status = "NO MUSIC"
        artwork_updated = $false
    }

    if (-not $script:winrtReady) {
        $result.title = "Spotify unavailable"
        $result.artist = "Windows media API unavailable"
        $result.status = "OFFLINE"
        return $result
    }

    try {
        if ($null -eq $script:gsmtcManager) {
            if ((Get-Date) -lt $script:gsmtcRetryAt) { return $result }
            $script:gsmtcManager = Await-WinRT ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
        }

        $sessions = $script:gsmtcManager.GetSessions()
        $spotifySession = $null
        foreach ($s in $sessions) {
            if ($s.SourceAppUserModelId -and $s.SourceAppUserModelId -match 'spotify') {
                $spotifySession = $s
                break
            }
        }

        if ($null -eq $spotifySession) {
            return $result
        }

        $props = Await-WinRT ($spotifySession.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
        if ($null -eq $props) {
            return $result
        }

        $playback = $spotifySession.GetPlaybackInfo()
        $result.available = $true
        $result.title = if ([string]::IsNullOrWhiteSpace($props.Title)) { "Unknown title" } else { [string]$props.Title }
        $result.artist = if ([string]::IsNullOrWhiteSpace($props.Artist)) { "Unknown artist" } else { [string]$props.Artist }
        $result.album = if ([string]::IsNullOrWhiteSpace($props.AlbumTitle)) { "" } else { [string]$props.AlbumTitle }
        $result.status = if ($null -ne $playback) { $playback.PlaybackStatus.ToString().ToUpperInvariant() } else { "UNKNOWN" }

        $trackKey = $result.title + "|" + $result.artist + "|" + $result.album
        $artFilePresent = Test-Path $artworkFile

        # Fast path: track unchanged, zero disk reads/writes
        if ($trackKey -eq $script:lastTrackKey -and ($artFilePresent -or -not $script:lastArtExists)) {
            return $result
        }

        $thumbnail = $props.Thumbnail
        if ($null -eq $thumbnail) {
            $script:lastTrackKey = $trackKey
            return $result
        }

        $stream = Await-WinRT ($thumbnail.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType])
        $netStream = $null
        $ms = $null
        $artBytes = $null
        try {
            $netStream = $script:asStreamMethod.Invoke($null, @($stream))
            $ms = New-Object System.IO.MemoryStream
            $netStream.CopyTo($ms)
            $artBytes = $ms.ToArray()
        }
        finally {
            if ($null -ne $ms) { $ms.Dispose() }
            if ($null -ne $netStream) { $netStream.Dispose() }
            if ($null -ne $stream) {
                try { [void][System.Runtime.InteropServices.Marshal]::ReleaseComObject($stream) } catch {}
            }
        }

        if ($null -ne $artBytes -and $artBytes.Length -gt 0) {
            $newHash = Get-BytesSha256 $artBytes
            if ((-not $artFilePresent) -or ($newHash -ne $script:lastArtHash)) {
                [System.IO.File]::WriteAllBytes($tempArtworkFile, $artBytes)
                Move-Item -Path $tempArtworkFile -Destination $artworkFile -Force
                $script:lastArtHash = $newHash
                $script:lastArtExists = $true
                $result.artwork_updated = $true
            }
            if ($trackKey -ne $script:lastTrackKey) {
                [System.IO.File]::WriteAllText($tempMetaFile, $trackKey, $utf8NoBom)
                Move-Item -Path $tempMetaFile -Destination $artworkMetaFile -Force
                $script:lastTrackKey = $trackKey
            }
        }
        else {
            $script:lastTrackKey = $trackKey
        }
    }
    catch {
        $script:gsmtcManager = $null
        $script:gsmtcRetryAt = (Get-Date).AddSeconds(15)
        $result.title = "Spotify unavailable"
        $result.artist = "Reconnecting media session"
        $result.status = "OFFLINE"
    }

    return $result
}

# ------------------------------------------
# CIRCULAR GAUGE GENERATOR (ANDROID 4.4 PROOF)
# SVG renders ONLY the ring; HTML/CSS table-cell centers the text identically
# on Android 4.4.2 (Chromium 30), Android 6+, and desktop browsers.
# ------------------------------------------

function Make-Graph($value, $color = "#FFFFFF", $displayText = $null) {
    $latest = [math]::Max(0, [math]::Min(100, [double]$value))
    $radius = 48
    $circumference = 2 * [math]::PI * $radius
    $dash = [math]::Round($circumference * $latest / 100, 2)
    $gap = [math]::Round([math]::Max(0, $circumference - $dash), 2)
    $dashStr = $dash.ToString($invCulture)
    $gapStr = $gap.ToString($invCulture)

    if ([string]::IsNullOrWhiteSpace($displayText)) {
        $displayText = ([math]::Round($latest, 0).ToString($invCulture) + "%")
    }

    $visibleText = $displayText -replace '&#\d+;', 'X'
    $labelClass = if ($visibleText.Length -ge 4) { "gauge-text compact" } else { "gauge-text" }

    $progressArc = ""
    if ($dash -gt 0.25) {
        $progressArc = "<circle cx=`"60`" cy=`"60`" r=`"$radius`" fill=`"none`" stroke=`"$color`" stroke-width=`"9`" stroke-linecap=`"round`" stroke-dasharray=`"$dashStr $gapStr`" transform=`"rotate(-90 60 60)`"/>"
    }

    return "<div class=`"gauge-box`"><svg class=`"gauge-svg`" viewBox=`"0 0 120 120`" width=`"82`" height=`"82`" xmlns=`"http://www.w3.org/2000/svg`"><circle cx=`"60`" cy=`"60`" r=`"$radius`" fill=`"none`" stroke=`"#292929`" stroke-width=`"9`"/>$progressArc</svg><div class=`"gauge-label`"><span class=`"$labelClass`">$displayText</span></div></div>"
}

# ------------------------------------------
# LIBREHARDWAREMONITOR SENSOR LOOKUPS
# Single HTTP JSON snapshot supplies CPU/GPU temps AND loads (0ms extra!)
# ------------------------------------------

function Find-LHMSensorNode($nodes, $hardwarePattern, $sensorType, $sensorPattern, $insideHardware = $false) {
    if ($null -eq $nodes) { return $null }
    foreach ($node in $nodes) {
        $hardwareFound = $insideHardware
        if ([string]$node.Text -match $hardwarePattern) {
            $hardwareFound = $true
        }

        if ($hardwareFound -and $node.Type -eq $sensorType -and
            [string]$node.Value -and [string]$node.Text -match $sensorPattern) {
            return $node
        }

        if ($node.Children) {
            $found = Find-LHMSensorNode $node.Children $hardwarePattern $sensorType $sensorPattern $hardwareFound
            if ($null -ne $found) { return $found }
        }
    }
    return $null
}

function Parse-SensorNumber($node) {
    if ($null -eq $node) { return $null }
    $number = [regex]::Match([string]$node.Value, '-?\d+(\.\d+)?')
    if (-not $number.Success) { return $null }
    return [double]::Parse($number.Value, $invCulture)
}

function Get-Temperature($kind, $data) {
    if ($null -eq $data) { return "N/A" }
    try {
        if ($kind -eq "GPU") {
            $hwPatterns = @("NVIDIA|GeForce|RTX|GTX|Radeon RX|Intel.*Arc", "Radeon|Intel.*Graphics|GPU")
            $patterns = @("GPU Core", "GPU Temperature|Core")
        }
        elseif ($kind -eq "CPU") {
            $hwPatterns = @("AMD Ryzen|AMD CPU|Intel Core|Intel CPU|CPU")
            $patterns = @("Tctl/Tdie|CPU Package|Package", "CCD|Die", "Core")
        }
        else { return "N/A" }

        foreach ($hw in $hwPatterns) {
            foreach ($pattern in $patterns) {
                $sensor = Find-LHMSensorNode $data $hw "Temperature" $pattern
                $val = Parse-SensorNumber $sensor
                if ($null -ne $val) { return [math]::Round($val, 0) }
            }
        }
    }
    catch {}
    return "N/A"
}

function Get-LHMLoad($kind, $data) {
    if ($null -eq $data) { return $null }
    try {
        if ($kind -eq "GPU") {
            $hwPatterns = @("NVIDIA|GeForce|RTX|GTX|Radeon RX|Intel.*Arc", "Radeon|Intel.*Graphics|GPU")
            $patterns = @("^GPU Core$", "^D3D 3D$", "GPU Core|3D|Utilization")
        }
        elseif ($kind -eq "CPU") {
            $hwPatterns = @("AMD Ryzen|AMD CPU|Intel Core|Intel CPU|CPU")
            $patterns = @("^CPU Total$", "Total")
        }
        else { return $null }

        foreach ($hw in $hwPatterns) {
            foreach ($pattern in $patterns) {
                $sensor = Find-LHMSensorNode $data $hw "Load" $pattern
                $val = Parse-SensorNumber $sensor
                if ($null -ne $val) { return Clamp-Percent $val }
            }
        }
    }
    catch {}
    return $null
}

# ------------------------------------------
# DETECT HARDWARE NAMES & BOOT TIME ONCE
# ------------------------------------------

$processorName = "Processor information unavailable"
$gpuName = "Graphics adapter unavailable"
$bootTime = Get-Date

try {
    $osBoot = Get-CimInstance Win32_OperatingSystem -ErrorAction Stop
    if ($osBoot.LastBootUpTime) { $bootTime = $osBoot.LastBootUpTime }
}
catch {}

try {
    $processor = Get-CimInstance Win32_Processor -ErrorAction Stop | Select-Object -First 1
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

$shuffleIcon = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M16 3h5v5M4 20L21 3M21 16v5h-5M4 4l5 5m4 4 3 3"/></svg>'
$previousIcon = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M6 5v14M19 5L8 12l11 7z"/></svg>'
$nextIcon = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M18 5v14M5 5l11 7-11 7z"/></svg>'
$repeatIcon = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M17 2l4 4-4 4M3 11V9a3 3 0 0 1 3-3h15M7 22l-4-4 4-4m14-1v2a3 3 0 0 1-3 3H3"/></svg>'
$pauseIcon = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M8 5v14M16 5v14"/></svg>'
$playArrowIcon = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M7 4l13 8-13 8z"/></svg>'

# ------------------------------------------
# MAIN MONITORING LOOP
# ------------------------------------------

$previousNetwork = $null
$netStopwatch = [System.Diagnostics.Stopwatch]::StartNew()
$cycleStopwatch = New-Object System.Diagnostics.Stopwatch
$cycleCount = 0
$lastGpuValue = 0

try {
    while ($true) {
        $cycleStopwatch.Restart()
        $cycleCount++

        # Single LHM JSON snapshot supplies CPU/GPU temps AND CPU/GPU loads (fast, ~50ms)
        $lhmSnapshot = $null
        try {
            $lhmSnapshot = Invoke-RestMethod -Uri "http://127.0.0.1:8085/data.json" -TimeoutSec 2 -ErrorAction Stop
        }
        catch {}

        $cpuTemp = Get-Temperature "CPU" $lhmSnapshot
        $gpuTemp = Get-Temperature "GPU" $lhmSnapshot

        # CPU USAGE: prefer LHM snapshot, fall back to persistent PerformanceCounter
        $cpuFromLhm = Get-LHMLoad "CPU" $lhmSnapshot
        $cpu = if ($null -ne $cpuFromLhm) { $cpuFromLhm } else { Read-Counter $cpuCounter '\Processor(_Total)\% Processor Time' }

        # GPU USAGE: prefer LHM snapshot (avoids 2.6s Get-Counter CPU spike across 694 engines!)
        $gpuFromLhm = Get-LHMLoad "GPU" $lhmSnapshot
        if ($null -ne $gpuFromLhm) {
            $gpu = $gpuFromLhm
            $lastGpuValue = $gpu
        }
        else {
            # Rate-limit fallback to every 3rd cycle (~15s) to prevent CPU spikes if LHM lacks GPU load.
            if ($cycleCount -eq 1 -or ($cycleCount % 3) -eq 0) {
                try {
                    $gpuResult = Get-Counter '\GPU Engine(*engtype_3D*)\Utilization Percentage' -ErrorAction Stop
                    $gpuMax = 0.0
                    foreach ($sample in $gpuResult.CounterSamples) {
                        if ($sample.CookedValue -gt $gpuMax) { $gpuMax = $sample.CookedValue }
                    }
                    $lastGpuValue = Clamp-Percent $gpuMax
                }
                catch {}
            }
            $gpu = $lastGpuValue
        }

        # DISK & RAM (fast persistent counter + kernel32 GlobalMemoryStatusEx, zero WMI)
        $disk = Read-Counter $diskCounter '\PhysicalDisk(_Total)\% Disk Time'
        $mem = Get-MemoryStats
        $ramPercent = $mem.Percent
        $usedRAM = $mem.UsedGB
        $totalRAM = $mem.TotalGB

        # NETWORK SPEED (zero WMI via NetworkInterface)
        $download = 0
        $upload = 0
        $netTotals = Get-NetworkTotals
        $elapsedNetSec = $netStopwatch.Elapsed.TotalSeconds
        $netStopwatch.Restart()
        if ($null -ne $netTotals) {
            if ($null -ne $previousNetwork -and $elapsedNetSec -gt 0.1) {
                $download = [math]::Round([math]::Max(0, ($netTotals.Received - $previousNetwork.Received) / $elapsedNetSec / 1048576), 2)
                $upload = [math]::Round([math]::Max(0, ($netTotals.Sent - $previousNetwork.Sent) / $elapsedNetSec / 1048576), 2)
            }
            $previousNetwork = $netTotals
        }

        # UPTIME & CLOCK
        $now = Get-Date
        $uptime = $now - $bootTime
        $uptimeText = "{0}D {1}H {2}M" -f $uptime.Days, $uptime.Hours, $uptime.Minutes
        $time = $now.ToString("hh:mm:ss tt")
        $date = $now.ToString("ddd, dd MMM yyyy")

        # SPOTIFY NOW PLAYING (in-process native WinRT, ~1ms warm poll)
        $spotifyData = Get-SpotifyStatus
        $spotifyTitle = [string]$spotifyData.title
        $spotifyArtist = [string]$spotifyData.artist
        $spotifyStatus = [string]$spotifyData.status

        $spotifyTitleHTML = [System.Net.WebUtility]::HtmlEncode($spotifyTitle)
        $spotifyArtistHTML = [System.Net.WebUtility]::HtmlEncode($spotifyArtist)
        $spotifyStatusHTML = [System.Net.WebUtility]::HtmlEncode($spotifyStatus)

        # GAUGES
        $cpuGraph = Make-Graph $cpu "#FFFFFF"
        $gpuGraph = Make-Graph $gpu "#FFFFFF"
        $ramGraph = Make-Graph $ramPercent "#FFFFFF"
        $diskGraph = Make-Graph $disk "#FFFFFF"

        $cpuTempNumber = 0.0
        $gpuTempNumber = 0.0
        $cpuTempValid = [double]::TryParse([string]$cpuTemp, [System.Globalization.NumberStyles]::Float, $invCulture, [ref]$cpuTempNumber)
        $gpuTempValid = [double]::TryParse([string]$gpuTemp, [System.Globalization.NumberStyles]::Float, $invCulture, [ref]$gpuTempNumber)

        if ($cpuTempValid) {
            $cpuTempGaugeText = $cpuTempNumber.ToString($invCulture) + "&#176;"
            $cpuTempDisplay = $cpuTempGaugeText + "C"
            $cpuTempGraph = Make-Graph $cpuTempNumber "#FFFFFF" $cpuTempGaugeText
        }
        else {
            $cpuTempDisplay = "N/A"
            $cpuTempGraph = Make-Graph 0 "#FFFFFF" "N/A"
        }

        if ($gpuTempValid) {
            $gpuTempGaugeText = $gpuTempNumber.ToString($invCulture) + "&#176;"
            $gpuTempDisplay = $gpuTempGaugeText + "C"
            $gpuTempGraph = Make-Graph $gpuTempNumber "#FFFFFF" $gpuTempGaugeText
        }
        else {
            $gpuTempDisplay = "N/A"
            $gpuTempGraph = Make-Graph 0 "#FFFFFF" "N/A"
        }

        if ($spotifyStatus -match 'PLAYING') {
            $playIcon = $pauseIcon
        }
        else {
            $playIcon = $playArrowIcon
        }

        $dlText = $download.ToString("0.00", $invCulture)
        $ulText = $upload.ToString("0.00", $invCulture)
        $cpuText = $cpu.ToString("0.0", $invCulture)
        $gpuText = $gpu.ToString("0.0", $invCulture)
        $ramText = $ramPercent.ToString("0.0", $invCulture)
        $diskText = $disk.ToString("0.0", $invCulture)
        $usedRamText = $usedRAM.ToString("0.0", $invCulture)
        $totalRamText = $totalRAM.ToString("0.0", $invCulture)

        # --------------------------------------
        # BUILD ANDROID 4.4-COMPATIBLE HTML
        # --------------------------------------

        $html = @"
<!DOCTYPE html>
<html><head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, height=device-height, initial-scale=1, maximum-scale=1, user-scalable=no">
<title>PC Dashboard</title>
<style>
html,body,div,table,tr,td,span,img{-webkit-box-sizing:border-box;box-sizing:border-box}
html,body{margin:0;padding:0;width:100%;height:100%;background:#000000;color:#F5F5F5;font-family:Arial,sans-serif;overflow:hidden}
.shell{width:100%;height:100%;padding:0 2px}
table.dashboard{border-collapse:separate;border-spacing:6px 5px;table-layout:fixed;width:100%;height:100%}
td.card{padding:6px 10px;background:#090909;border:1px solid #303030;border-radius:6px;vertical-align:middle;overflow:hidden}
td.header{height:7%;background:#000000;border:0;padding:0 2px;vertical-align:middle}
td.footer{height:6%;background:#000000;border:0;color:#999999;font-size:11px;padding:0 2px;vertical-align:middle}
td.music{padding:4px 10px}
table.inner{border-collapse:collapse;border-spacing:0;table-layout:fixed;width:100%;height:100%;background:transparent}
table.inner td{padding:0;border:0;border-radius:0;background:transparent;vertical-align:middle;overflow:hidden}
.brand{font-size:18px;font-weight:bold;letter-spacing:1.2px;color:#F5F5F5;text-align:left}
.meta{font-size:11px;color:#AAAAAA;text-align:right;white-space:nowrap}
td.gauge-cell{width:92px;text-align:left}
td.metric-cell{padding-left:6px;vertical-align:middle}
.gauge-box{position:relative;width:82px;height:82px}
.gauge-svg{display:block;width:82px;height:82px}
.gauge-label{position:absolute;top:0;left:0;width:82px;height:82px;display:table}
.gauge-text{display:table-cell;width:82px;height:82px;vertical-align:middle;text-align:center;color:#FFFFFF;font-family:Arial,sans-serif;font-size:21px;font-weight:bold;line-height:1}
.gauge-text.compact{font-size:17px}
.heading{font-size:15px;font-weight:bold;letter-spacing:0.6px;color:#F5F5F5;margin-bottom:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sub{font-size:11px;color:#AAAAAA;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.value{font-size:20px;font-weight:bold;color:#F5F5F5;margin:3px 0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.small{font-size:12px;color:#AAAAAA;line-height:1.45;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.net-row{font-size:13px;color:#F5F5F5;line-height:1.55;white-space:nowrap}
.net-label{color:#AAAAAA}
td.art-cell{width:60px}
.album{display:block;width:52px;height:52px;border-radius:4px;background:#161616}
td.song-cell{padding:0 12px}
.musicstatus{font-size:10px;color:#888888;letter-spacing:0.8px;margin-bottom:2px;white-space:nowrap}
.song{font-size:15px;font-weight:bold;color:#F5F5F5;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.artist{font-size:12px;color:#AAAAAA;margin-top:1px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
td.ctrl-cell{width:200px;text-align:right;white-space:nowrap}
.control{display:inline-block;width:32px;height:32px;margin-left:6px;vertical-align:middle;text-align:center}
.control svg{width:22px;height:22px;margin-top:5px;fill:none;stroke:#F5F5F5;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.control.play svg{fill:#FFFFFF;stroke:#FFFFFF}
@media(min-width:1200px){
.brand{font-size:24px}.meta{font-size:14px}
td.gauge-cell{width:120px}
.gauge-box,.gauge-svg,.gauge-label,.gauge-text{width:106px;height:106px}
.gauge-text{font-size:27px}.gauge-text.compact{font-size:22px}
.heading{font-size:21px}.sub{font-size:15px}.value{font-size:27px}.small{font-size:16px}.net-row{font-size:17px}
td.art-cell{width:76px}.album{width:66px;height:66px}
.musicstatus{font-size:13px}.song{font-size:20px}.artist{font-size:16px}
td.ctrl-cell{width:260px}.control{width:42px;height:42px;margin-left:8px}.control svg{width:28px;height:28px;margin-top:7px}
td.footer{font-size:14px}
}
</style></head><body><div class="shell">
<table class="dashboard">
<tr style="height:7%"><td colspan="6" class="header"><table class="inner"><tr><td class="brand">PC DASHBOARD</td><td class="meta">USB CONNECTED &nbsp; | &nbsp; $date &nbsp; $time</td></tr></table></td></tr>
<tr style="height:26%">
<td colspan="3" class="card"><table class="inner"><tr><td class="gauge-cell">$cpuGraph</td><td class="metric-cell"><div class="heading">CPU</div><div class="sub">$processorNameHTML</div><div class="value">$cpuText% &nbsp; | &nbsp; $cpuTempDisplay</div><div class="small">Processor utilization</div></td></tr></table></td>
<td colspan="3" class="card"><table class="inner"><tr><td class="gauge-cell">$gpuGraph</td><td class="metric-cell"><div class="heading">GPU</div><div class="sub">$gpuNameHTML</div><div class="value">$gpuText% &nbsp; | &nbsp; $gpuTempDisplay</div><div class="small">Graphics utilization</div></td></tr></table></td>
</tr>
<tr style="height:23%">
<td colspan="2" class="card"><table class="inner"><tr><td class="gauge-cell">$ramGraph</td><td class="metric-cell"><div class="heading">RAM</div><div class="sub">Memory</div><div class="value">$ramText%</div><div class="small">$usedRamText / $totalRamText GB</div></td></tr></table></td>
<td colspan="2" class="card"><table class="inner"><tr><td class="gauge-cell">$diskGraph</td><td class="metric-cell"><div class="heading">DISK ACTIVITY</div><div class="sub">Physical disk</div><div class="value">$diskText%</div><div class="small">System storage activity</div></td></tr></table></td>
<td colspan="2" class="card"><div class="heading">NETWORK</div><div class="net-row"><span class="net-label">Download:</span> $dlText MB/s</div><div class="net-row"><span class="net-label">Upload:</span> $ulText MB/s</div><div class="small">Uptime: $uptimeText</div></td>
</tr>
<tr style="height:23%">
<td colspan="3" class="card"><table class="inner"><tr><td class="gauge-cell">$cpuTempGraph</td><td class="metric-cell"><div class="heading">CPU TEMPERATURE</div><div class="value">$cpuTempDisplay</div><div class="small">Processor sensor</div></td></tr></table></td>
<td colspan="3" class="card"><table class="inner"><tr><td class="gauge-cell">$gpuTempGraph</td><td class="metric-cell"><div class="heading">GPU TEMPERATURE</div><div class="value">$gpuTempDisplay</div><div class="small">Graphics sensor</div></td></tr></table></td>
</tr>
<tr style="height:15%"><td colspan="6" class="card music"><table class="inner"><tr><td class="art-cell"><img class="album" src="album_art.jpg" alt=""></td><td class="song-cell"><div class="musicstatus">NOW PLAYING &#183; $spotifyStatusHTML</div><div class="song">$spotifyTitleHTML</div><div class="artist">$spotifyArtistHTML</div></td><td class="ctrl-cell"><span class="control">$shuffleIcon</span><span class="control">$previousIcon</span><span class="control play">$playIcon</span><span class="control">$nextIcon</span><span class="control">$repeatIcon</span></td></tr></table></td></tr>
<tr style="height:6%"><td colspan="6" class="footer">SYSTEM UPTIME: $uptimeText &nbsp; | &nbsp; $date &nbsp; $time</td></tr>
</table>
</div></body></html>
"@

        # --------------------------------------
        # ATOMIC WRITE (NO BOM) & USB TRANSFER
        # --------------------------------------

        [System.IO.File]::WriteAllText($tempFile, $html, $utf8NoBom)
        Move-Item -Path $tempFile -Destination $htmlFile -Force
        & $adb -s $device push $htmlFile /sdcard/PCDashboard/index.html | Out-Null

        if ($spotifyData.artwork_updated -and (Test-Path $artworkFile)) {
            & $adb -s $device push $artworkFile /sdcard/PCDashboard/album_art.jpg | Out-Null
        }

        if ($cycleCount -eq 1 -or ($cycleCount % 12) -eq 0) {
            Write-Host "Status $time | CPU: $cpuText% ($cpuTempDisplay) | GPU: $gpuText% ($gpuTempDisplay) | RAM: $ramText% | Disk: $diskText%"
        }

        $elapsedMs = $cycleStopwatch.ElapsedMilliseconds
        $sleepMs = [math]::Max(250, [int]($pollIntervalMs - $elapsedMs))
        Start-Sleep -Milliseconds $sleepMs
    }
}
finally {
    if ($null -ne $cpuCounter) { try { $cpuCounter.Dispose() } catch {} }
    if ($null -ne $diskCounter) { try { $diskCounter.Dispose() } catch {} }
    if (Test-Path $tempFile) { Remove-Item $tempFile -Force -ErrorAction SilentlyContinue }
    if (Test-Path $tempArtworkFile) { Remove-Item $tempArtworkFile -Force -ErrorAction SilentlyContinue }
    if (Test-Path $tempMetaFile) { Remove-Item $tempMetaFile -Force -ErrorAction SilentlyContinue }
    if ($null -ne $monitorMutex) {
        try { $monitorMutex.ReleaseMutex() } catch {}
        try { $monitorMutex.Dispose() } catch {}
    }
    Write-Host "PC Dashboard monitoring stopped."
}
