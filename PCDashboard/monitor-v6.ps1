
# ==========================================
# PcDashboard V2 - MONOCHROME
# Huawei T1-701us | Android 4.4.2+
# Windows 11 | USB ADB ONLY
# ==========================================

$adb = if ($env:PCDASHBOARD_ADB) { $env:PCDASHBOARD_ADB } else { Join-Path $PSScriptRoot "platform-tools\adb.exe" }
$folder = if ($env:PCDASHBOARD_ROOT) { $env:PCDASHBOARD_ROOT } else { $PSScriptRoot }
$htmlFile = Join-Path $folder "index.html"
$tempFile = Join-Path $folder ("index." + $PID + ".tmp.html")
$artworkMetaFile = Join-Path $folder "album_art.meta"
$tempMetaFile = Join-Path $folder ("album_art.meta." + $PID + ".tmp")
$themesFile = Join-Path $folder "themes.json"
$settingsFile = Join-Path $folder "settings.json"
$assetsDir = Join-Path $folder "assets"
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$invCulture = [System.Globalization.CultureInfo]::InvariantCulture
$pollIntervalMs = 5000
$lhmUrl = "http://127.0.0.1:8085/data.json"
$cmdPort = 38421
$cmdSocketName = "pcdashboard_cmd"
$refreshEventName = "Local\PCDashboardRefresh"

# Run at BelowNormal priority so monitoring never contends with foreground apps/games.
try {
    [System.Diagnostics.Process]::GetCurrentProcess().PriorityClass = [System.Diagnostics.ProcessPriorityClass]::BelowNormal
}
catch {}

$device = $env:PCDASHBOARD_DEVICE
$viewerPkg = $env:PCDASHBOARD_ANDROID_PKG
if ([string]::IsNullOrWhiteSpace($viewerPkg)) {
    try {
        $pkgs = (& $adb -s $device shell pm list packages com.pcdashboard.viewer 2>$null) -join "`n"
        if ($pkgs -match 'com\.pcdashboard\.viewer\.modern') { $viewerPkg = "com.pcdashboard.viewer.modern" }
        elseif ($pkgs -match 'com\.pcdashboard\.viewer\.legacy') { $viewerPkg = "com.pcdashboard.viewer.legacy" }
    }
    catch {}
}
if ([string]::IsNullOrWhiteSpace($viewerPkg)) { $viewerPkg = "com.pcdashboard.viewer.legacy" }
$remoteDir = "/sdcard/Android/data/$viewerPkg/files/PCDashboard"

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
    Write-Host "PcDashboard monitor is already running."
    exit 0
}

# ------------------------------------------
# CHECK ADB
# ------------------------------------------

Write-Host "=================================="
Write-Host "       PcDashboard v1.0.1"
Write-Host "  System Monitoring Companion"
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

& $adb -s $device shell mkdir -p $remoteDir | Out-Null

Write-Host "Android device connected: $device ($viewerPkg)"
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
# LOW-OVERHEAD ADB RUNNER (NO PS PIPELINE)
# ------------------------------------------

function Invoke-AdbQuiet([string]$arguments, [int]$timeoutMs = 8000) {
    try {
        $psi = New-Object System.Diagnostics.ProcessStartInfo
        $psi.FileName = $adb
        $psi.Arguments = $arguments
        $psi.UseShellExecute = $false
        $psi.CreateNoWindow = $true
        $psi.RedirectStandardOutput = $true
        $psi.RedirectStandardError = $true
        $p = [System.Diagnostics.Process]::Start($psi)
        if ($null -eq $p) { return $false }
        try {
            $null = $p.StandardOutput.ReadToEndAsync()
            $null = $p.StandardError.ReadToEndAsync()
            if (-not $p.WaitForExit($timeoutMs)) {
                try { $p.Kill() } catch {}
                return $false
            }
            return ($p.ExitCode -eq 0)
        }
        finally { $p.Dispose() }
    }
    catch {
        return $false
    }
}

# ------------------------------------------
# USB COMMAND LISTENER (0% CPU IDLE, ZERO SSD WRITES)
# Connects over ADB-forwarded abstract UNIX socket to receive Spotify button taps.
# ------------------------------------------

$cmdClientReady = $false
$cmdClient = $null
$adbForwardActive = $false
try {
    if (-not ("PCDashboard.AdbCommandClient" -as [type])) {
        Add-Type -TypeDefinition @"
using System;
using System.Collections.Concurrent;
using System.IO;
using System.Net.Sockets;
using System.Text;
using System.Threading;

namespace PCDashboard {
    public class AdbCommandClient : IDisposable {
        private readonly int _port;
        private readonly ConcurrentQueue<string> _queue = new ConcurrentQueue<string>();
        private readonly AutoResetEvent _signal = new AutoResetEvent(false);
        private readonly object _writeLock = new object();
        private readonly UTF8Encoding _utf8NoBom = new UTF8Encoding(false);
        private volatile bool _running;
        private volatile bool _isV2;
        private TcpClient _tcp;
        private StreamWriter _writer;
        private Thread _worker;

        public AdbCommandClient(int port) {
            _port = port;
            _running = true;
            _worker = new Thread(RunLoop);
            _worker.IsBackground = true;
            _worker.Start();
        }

        public bool IsConnected {
            get {
                TcpClient c = _tcp;
                return c != null && c.Connected;
            }
        }

        public bool IsV2Client {
            get {
                return IsConnected && _isV2;
            }
        }

        public bool SendLine(string line) {
            if (line == null) return false;
            lock (_writeLock) {
                StreamWriter w = _writer;
                if (w == null) return false;
                try {
                    w.Write(line);
                    w.Write('\n');
                    w.Flush();
                    return true;
                } catch {
                    TcpClient c = _tcp;
                    if (c != null) {
                        try { c.Close(); } catch { }
                    }
                    _writer = null;
                    _isV2 = false;
                    return false;
                }
            }
        }

        private void RunLoop() {
            while (_running) {
                TcpClient client = null;
                try {
                    client = new TcpClient();
                    client.NoDelay = true;
                    IAsyncResult ar = client.BeginConnect("127.0.0.1", _port, null, null);
                    if (!ar.AsyncWaitHandle.WaitOne(800)) {
                        client.Close();
                        SleepQuiet(500);
                        continue;
                    }
                    client.EndConnect(ar);
                    _tcp = client;
                    using (NetworkStream ns = client.GetStream())
                    using (StreamReader reader = new StreamReader(ns, _utf8NoBom))
                    using (StreamWriter writer = new StreamWriter(ns, _utf8NoBom)) {
                        lock (_writeLock) {
                            _writer = writer;
                            _isV2 = false;
                        }
                        while (_running) {
                            string line = reader.ReadLine();
                            if (line == null) break;
                            string cmd = line.Trim().ToLowerInvariant();
                            if (cmd == "hello v2") {
                                _isV2 = true;
                                _queue.Enqueue("__hello__");
                                _signal.Set();
                            } else if (cmd.Length > 0) {
                                _queue.Enqueue(cmd);
                                _signal.Set();
                            }
                        }
                    }
                } catch {
                    // Viewer not open or USB briefly paused; retry quietly.
                } finally {
                    lock (_writeLock) {
                        _writer = null;
                        _isV2 = false;
                    }
                    _tcp = null;
                    if (client != null) {
                        try { client.Close(); } catch { }
                    }
                }
                SleepQuiet(500);
            }
        }

        private void SleepQuiet(int ms) {
            int waited = 0;
            while (_running && waited < ms) {
                Thread.Sleep(100);
                waited += 100;
            }
        }

        public bool WaitForCommand(int timeoutMs, WaitHandle extraWake) {
            if (!_queue.IsEmpty) return true;
            int waitMs = Math.Max(20, timeoutMs);
            if (extraWake == null) return _signal.WaitOne(waitMs);
            int hit = WaitHandle.WaitAny(new WaitHandle[] { _signal, extraWake }, waitMs);
            return hit == 0;
        }

        public bool WaitForCommand(int timeoutMs) {
            return WaitForCommand(timeoutMs, null);
        }

        public bool TryDequeue(out string cmd) {
            return _queue.TryDequeue(out cmd);
        }

        public void Dispose() {
            _running = false;
            lock (_writeLock) {
                _writer = null;
                _isV2 = false;
            }
            TcpClient c = _tcp;
            if (c != null) {
                try { c.Close(); } catch { }
            }
            try { _signal.Set(); } catch { }
            try {
                if (_worker != null && _worker.IsAlive) _worker.Join(500);
            } catch { }
            try { _signal.Dispose(); } catch { }
        }
    }
}
"@ -ErrorAction Stop
    }
    $cmdClientReady = $true
}
catch {
    $cmdClientReady = $false
}

$adbForwardActive = Invoke-AdbQuiet "-s `"$device`" forward tcp:$cmdPort localabstract:$cmdSocketName" 5000
if ($cmdClientReady -and $adbForwardActive) {
    try {
        $cmdClient = New-Object PCDashboard.AdbCommandClient($cmdPort)
    }
    catch {
        $cmdClient = $null
    }
}

$refreshEvent = $null
try {
    $createdEvt = $false
    $refreshEvent = New-Object System.Threading.EventWaitHandle($false, [System.Threading.EventResetMode]::AutoReset, $refreshEventName, [ref]$createdEvt)
}
catch {
    $refreshEvent = $null
}

# ------------------------------------------
# THEMES & LIVE SETTINGS LOADER (0% OVERHEAD)
# ------------------------------------------

$fallbackTheme = @{
    bg = "#000000"; card = "#090909"; border = "#303030"
    gauge = "#FFFFFF"; track = "#292929"; text = "#F5F5F5"; sub = "#AAAAAA"; muted = "#6E6E6E"
    ctrl_bg = "#161616"; ctrl_active_bg = "#1A1A1A"; ctrl_active_border = "#555555"
    art_bg = "#161616"; tap_highlight = "rgba(255,255,255,0.22)"
    dynamic_temp = $false; temp_warm = "#FFB000"; temp_hot = "#FF3B4E"; temp_warm_c = 65; temp_hot_c = 80
}

$themesCatalog = @{}
try {
    if (Test-Path $themesFile) {
        $themesObj = (Get-Content -Path $themesFile -Raw -Encoding UTF8) | ConvertFrom-Json -ErrorAction Stop
        if ($null -ne $themesObj.themes) {
            foreach ($prop in $themesObj.themes.PSObject.Properties) {
                $t = @{}
                foreach ($k in $fallbackTheme.Keys) { $t[$k] = $fallbackTheme[$k] }
                foreach ($tp in $prop.Value.PSObject.Properties) { $t[$tp.Name] = $tp.Value }
                $themesCatalog[$prop.Name] = $t
            }
        }
    }
}
catch {}

$appSettings = @{
    android_theme = "monochrome"
    refresh_seconds = 5
    temp_unit = "C"
    show_spotify = $true
    baobao_enabled = $true
    usage_warm_pct = 60
    usage_hot_pct = 85
    temp_warm_c = 65
    temp_hot_c = 80
    temp_normal_color = "#FFFFFF"
    temp_warm_color = "#FFB000"
    temp_hot_color = "#FF3B4E"
}
$lastSettingsTicks = -1L

function Test-HexColor($value) {
    return ([string]$value -match '^#[0-9A-Fa-f]{6}$')
}

function Update-SettingsIfChanged {
    try {
        if (-not (Test-Path $settingsFile)) { return }
        $ticks = [System.IO.File]::GetLastWriteTimeUtc($settingsFile).Ticks
        if ($ticks -eq $script:lastSettingsTicks) { return }
        $script:lastSettingsTicks = $ticks
        $obj = ([System.IO.File]::ReadAllText($settingsFile, $utf8NoBom)) | ConvertFrom-Json -ErrorAction Stop
        if ($null -ne $obj.android_theme) {
            $script:appSettings.android_theme = [string]$obj.android_theme
        }
        if ($null -ne $obj.refresh_seconds) {
            $iv = [int]$obj.refresh_seconds
            $script:appSettings.refresh_seconds = [math]::Max(2, [math]::Min(30, $iv))
            $script:pollIntervalMs = $script:appSettings.refresh_seconds * 1000
        }
        if ($null -ne $obj.temp_unit) {
            $u = ([string]$obj.temp_unit).ToUpperInvariant()
            $script:appSettings.temp_unit = if ($u -eq "F") { "F" } else { "C" }
        }
        if ($null -ne $obj.show_spotify) {
            $script:appSettings.show_spotify = [bool]$obj.show_spotify
        }
        if ($null -ne $obj.baobao_enabled) {
            $script:appSettings.baobao_enabled = [bool]$obj.baobao_enabled
        }
        if ($null -ne $obj.usage_warm_pct) {
            $script:appSettings.usage_warm_pct = [math]::Max(10, [math]::Min(90, [int]$obj.usage_warm_pct))
        }
        if ($null -ne $obj.usage_hot_pct) {
            $minHotPct = [int]$script:appSettings.usage_warm_pct + 5
            $script:appSettings.usage_hot_pct = [math]::Max($minHotPct, [math]::Min(100, [int]$obj.usage_hot_pct))
        }
        if ($null -ne $obj.temp_warm_c) {
            $script:appSettings.temp_warm_c = [math]::Max(35, [math]::Min(90, [int]$obj.temp_warm_c))
        }
        if ($null -ne $obj.temp_hot_c) {
            $minHot = [int]$script:appSettings.temp_warm_c + 5
            $script:appSettings.temp_hot_c = [math]::Max($minHot, [math]::Min(105, [int]$obj.temp_hot_c))
        }
        if ($null -ne $obj.temp_normal_color -and (Test-HexColor $obj.temp_normal_color)) {
            $script:appSettings.temp_normal_color = [string]$obj.temp_normal_color
        }
        if ($null -ne $obj.temp_warm_color -and (Test-HexColor $obj.temp_warm_color)) {
            $script:appSettings.temp_warm_color = [string]$obj.temp_warm_color
        }
        if ($null -ne $obj.temp_hot_color -and (Test-HexColor $obj.temp_hot_color)) {
            $script:appSettings.temp_hot_color = [string]$obj.temp_hot_color
        }
    }
    catch {}
}

function Get-ActiveTheme {
    $key = [string]$script:appSettings.android_theme
    if ($script:themesCatalog.ContainsKey($key)) {
        return $script:themesCatalog[$key]
    }
    if ($script:themesCatalog.ContainsKey("monochrome")) {
        return $script:themesCatalog["monochrome"]
    }
    return $script:fallbackTheme
}

function Get-TempArcColor($theme, [double]$tempC, [bool]$valid) {
    if (-not $valid -or -not [bool]$theme.dynamic_temp) { return [string]$theme.gauge }
    if ($tempC -ge [double]$script:appSettings.temp_hot_c) { return [string]$script:appSettings.temp_hot_color }
    if ($tempC -ge [double]$script:appSettings.temp_warm_c) { return [string]$script:appSettings.temp_warm_color }
    return [string]$script:appSettings.temp_normal_color
}

function Get-UsageArcColor($theme, [double]$pct) {
    if (-not [bool]$theme.dynamic_temp) { return [string]$theme.gauge }
    if ($pct -ge [double]$script:appSettings.usage_hot_pct) { return [string]$script:appSettings.temp_hot_color }
    if ($pct -ge [double]$script:appSettings.usage_warm_pct) { return [string]$script:appSettings.temp_warm_color }
    return [string]$script:appSettings.temp_normal_color
}

# Pre-encode Baobao PNGs once into inline base64 data URIs so Android 4.4 WebView
# NEVER serves stale file:// images and switches expressions instantaneously with zero extra ADB pushes.
$baobaoDataUris = @{}
foreach ($pair in @(
    @{ Key = "happy"; File = "baobao_happy.png" },
    @{ Key = "fine";  File = "baobao_fine.png" },
    @{ Key = "sad";   File = "baobao_sad.png" }
)) {
    try {
        $dogPath = Join-Path $assetsDir $pair.File
        if (Test-Path $dogPath) {
            $b64 = [Convert]::ToBase64String([System.IO.File]::ReadAllBytes($dogPath))
            $baobaoDataUris[$pair.Key] = "data:image/png;base64,$b64"
        }
    }
    catch {}
}

function Get-BaobaoMood($theme, [double]$tempC, [bool]$valid) {
    if (-not [bool]$theme.dynamic_temp -or -not [bool]$script:appSettings.baobao_enabled) { return "" }
    if ($valid) {
        if ($tempC -ge [double]$script:appSettings.temp_hot_c) { return "sad" }
        elseif ($tempC -ge [double]$script:appSettings.temp_warm_c) { return "fine" }
        else { return "happy" }
    }
    return "fine"
}

function Get-BaobaoCell($theme, [double]$tempC, [bool]$valid) {
    $mood = Get-BaobaoMood $theme $tempC $valid
    if ([string]::IsNullOrEmpty($mood)) { return "" }
    if (-not $script:baobaoDataUris.ContainsKey($mood)) { return "" }
    $uri = $script:baobaoDataUris[$mood]
    return "<td class=`"dog-cell`"><img class=`"dog-img`" src=`"$uri`" alt=`"`"></td>"
}

function Push-ArtworkIfNeeded($spotifyData, [bool]$force = $false) {
    if ($null -eq $spotifyData -or -not $spotifyData.artwork_name) { return $false }
    if (-not ($force -or $spotifyData.artwork_updated -or -not $script:artPushedToDevice)) { return $true }
    $localArtPath = Join-Path $folder $spotifyData.artwork_name
    if (-not (Test-Path $localArtPath)) { return $false }
    $remoteArtPath = "$remoteDir/" + $spotifyData.artwork_name
    if (Invoke-AdbQuiet "-s `"$device`" push `"$localArtPath`" `"$remoteArtPath`"" 10000) {
        $script:artPushedToDevice = $true
        if ($script:prevDeviceArtName -and $script:prevDeviceArtName -ne $spotifyData.artwork_name) {
            $null = Invoke-AdbQuiet "-s `"$device`" shell rm -f $remoteDir/$script:prevDeviceArtName" 5000
            $script:prevDeviceArtName = $null
        }
        return $true
    }
    return $false
}

function Send-SpotifyFastUpdate([bool]$allowArtPush = $true) {
    $sp = Get-SpotifyStatus
    $artForUi = if ($sp.artwork_name -and ($script:artPushedToDevice -and -not $sp.artwork_updated)) { [string]$sp.artwork_name } else { "" }
    $spPayload = @{
        status = [string]$sp.status
        title = [string]$sp.title
        artist = [string]$sp.artist
        shuffle = [bool]$sp.shuffle
        repeat = [string]$sp.repeat
        art = $artForUi
    }
    $null = $script:cmdClient.SendLine("SPOTIFY " + $script:jsonSerializer.Serialize($spPayload))
    if ($allowArtPush -and $sp.artwork_name -and ($sp.artwork_updated -or -not $script:artPushedToDevice)) {
        if (Push-ArtworkIfNeeded $sp $false) {
            $spPayload.art = [string]$sp.artwork_name
            $null = $script:cmdClient.SendLine("SPOTIFY " + $script:jsonSerializer.Serialize($spPayload))
        }
    }
    return $sp
}

Update-SettingsIfChanged

# ------------------------------------------
# NATIVE IN-PROCESS SPOTIFY (WINRT GSMTC)
# ZERO EXTERNAL EXE, ZERO PYINSTALLER, ZERO TEMP WRITES
# Uses content-hashed filenames with real image extension (.png/.jpg)
# so Android 4.4.2 WebView (Chromium 30) ALWAYS displays new artwork immediately.
# ------------------------------------------

$winrtReady = $false
$asTaskGeneric = $null
$asStreamMethod = $null
$gsmtcManager = $null
$gsmtcRetryAt = [DateTime]::MinValue
$lastTrackKey = $null
$lastArtHash = $null
$lastArtName = $null
$prevDeviceArtName = $null
$artPushedToDevice = $false
$sha256 = [System.Security.Cryptography.SHA256]::Create()

function Get-ImageExtension([byte[]]$bytes) {
    if ($null -eq $bytes -or $bytes.Length -lt 4) { return ".jpg" }
    if ($bytes[0] -eq 0x89 -and $bytes[1] -eq 0x50 -and $bytes[2] -eq 0x4E -and $bytes[3] -eq 0x47) { return ".png" }
    if ($bytes[0] -eq 0xFF -and $bytes[1] -eq 0xD8 -and $bytes[2] -eq 0xFF) { return ".jpg" }
    if ($bytes[0] -eq 0x47 -and $bytes[1] -eq 0x49 -and $bytes[2] -eq 0x46) { return ".gif" }
    if ($bytes.Length -ge 12 -and $bytes[0] -eq 0x52 -and $bytes[1] -eq 0x49 -and $bytes[2] -eq 0x46 -and $bytes[3] -eq 0x46 -and
        $bytes[8] -eq 0x57 -and $bytes[9] -eq 0x45 -and $bytes[10] -eq 0x42 -and $bytes[11] -eq 0x50) { return ".webp" }
    return ".jpg"
}

function Get-BytesSha256([byte[]]$bytes) {
    return ([System.BitConverter]::ToString($script:sha256.ComputeHash($bytes)) -replace '-', '')
}

# Seed artwork cache from disk once at startup (format: line1=trackKey, line2=filename, line3=sha256)
try {
    if (Test-Path $artworkMetaFile) {
        $metaLines = [System.IO.File]::ReadAllLines($artworkMetaFile, $utf8NoBom)
        if ($metaLines.Length -ge 3) {
            $candidatePath = Join-Path $folder $metaLines[1]
            if ($metaLines[1] -match '^art_[0-9A-F]{8}\.(png|jpg|gif|webp)$' -and (Test-Path $candidatePath)) {
                $lastTrackKey = $metaLines[0]
                $lastArtName = $metaLines[1]
                $lastArtHash = $metaLines[2]
            }
        }
    }
}
catch {
    $lastTrackKey = $null
    $lastArtName = $null
    $lastArtHash = $null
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
    [Windows.Media.MediaPlaybackAutoRepeatMode, Windows.Media, ContentType=WindowsRuntime] | Out-Null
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

function Save-ArtworkMeta([string]$key, [string]$fileName, [string]$hash) {
    $safeKey = $key -replace "[\r\n]+", " "
    $metaText = $safeKey + "`n" + $fileName + "`n" + $hash
    [System.IO.File]::WriteAllText($tempMetaFile, $metaText, $utf8NoBom)
    Move-Item -Path $tempMetaFile -Destination $artworkMetaFile -Force
}

function Get-SpotifySession {
    if (-not $script:winrtReady) { return $null }
    if ($null -eq $script:gsmtcManager) {
        if ((Get-Date) -lt $script:gsmtcRetryAt) { return $null }
        $script:gsmtcManager = Await-WinRT ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
    }
    $sessions = $script:gsmtcManager.GetSessions()
    foreach ($s in $sessions) {
        if ($s.SourceAppUserModelId -and $s.SourceAppUserModelId -match 'spotify') {
            return $s
        }
    }
    return $null
}

function Invoke-SpotifyControl([string]$cmd) {
    if (-not $script:winrtReady) { return $false }
    try {
        $session = Get-SpotifySession
        if ($null -eq $session) { return $false }
        $pb = $session.GetPlaybackInfo()
        switch ($cmd) {
            "play" {
                $null = Await-WinRT ($session.TryTogglePlayPauseAsync()) ([bool])
                return $true
            }
            "next" {
                $null = Await-WinRT ($session.TrySkipNextAsync()) ([bool])
                return $true
            }
            "prev" {
                $null = Await-WinRT ($session.TrySkipPreviousAsync()) ([bool])
                return $true
            }
            "shuffle" {
                $current = ($null -ne $pb -and $pb.IsShuffleActive -eq $true)
                $null = Await-WinRT ($session.TryChangeShuffleActiveAsync(-not $current)) ([bool])
                return $true
            }
            "repeat" {
                $mode = if ($null -ne $pb -and $null -ne $pb.AutoRepeatMode) { $pb.AutoRepeatMode.ToString() } else { "None" }
                $nextMode = switch ($mode) {
                    "None"  { [Windows.Media.MediaPlaybackAutoRepeatMode]::List }
                    "List"  { [Windows.Media.MediaPlaybackAutoRepeatMode]::Track }
                    default { [Windows.Media.MediaPlaybackAutoRepeatMode]::None }
                }
                $null = Await-WinRT ($session.TryChangeAutoRepeatModeAsync($nextMode)) ([bool])
                return $true
            }
        }
    }
    catch {
        $script:gsmtcManager = $null
        $script:gsmtcRetryAt = (Get-Date).AddSeconds(5)
    }
    return $false
}

function Get-SpotifyStatus {
    $result = @{
        available = $false
        title = "Nothing playing"
        artist = "Spotify not active"
        album = ""
        status = "NO MUSIC"
        shuffle = $false
        repeat = "NONE"
        artwork_name = $script:lastArtName
        artwork_updated = $false
    }

    if (-not $script:winrtReady) {
        $result.title = "Spotify unavailable"
        $result.artist = "Windows media API unavailable"
        $result.status = "OFFLINE"
        return $result
    }

    try {
        $spotifySession = Get-SpotifySession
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
        $result.shuffle = ($null -ne $playback -and $playback.IsShuffleActive -eq $true)
        $result.repeat = if ($null -ne $playback -and $null -ne $playback.AutoRepeatMode) { $playback.AutoRepeatMode.ToString().ToUpperInvariant() } else { "NONE" }

        $trackKey = $result.title + "|" + $result.artist + "|" + $result.album
        $cachedArtExists = ($null -ne $script:lastArtName) -and (Test-Path (Join-Path $folder $script:lastArtName))

        # Fast path: track unchanged and cached file exists, zero disk reads/writes
        if ($trackKey -eq $script:lastTrackKey -and ($cachedArtExists -or $null -eq $script:lastArtName)) {
            $result.artwork_name = if ($cachedArtExists) { $script:lastArtName } else { $null }
            return $result
        }

        $thumbnail = $props.Thumbnail
        if ($null -eq $thumbnail) {
            $script:lastTrackKey = $trackKey
            $result.artwork_name = if ($cachedArtExists) { $script:lastArtName } else { $null }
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
            $ext = Get-ImageExtension $artBytes
            $newArtName = "art_" + $newHash.Substring(0, 8) + $ext
            $newArtPath = Join-Path $folder $newArtName

            if ((-not (Test-Path $newArtPath)) -or ($newHash -ne $script:lastArtHash)) {
                $oldName = $script:lastArtName
                $tempArtPath = Join-Path $folder ("art." + $PID + ".tmp")
                [System.IO.File]::WriteAllBytes($tempArtPath, $artBytes)
                Move-Item -Path $tempArtPath -Destination $newArtPath -Force

                # Remove previous cached artwork file so disk does not accumulate old covers.
                if ($oldName -and $oldName -ne $newArtName) {
                    $oldPath = Join-Path $folder $oldName
                    if (Test-Path $oldPath) { Remove-Item $oldPath -Force -ErrorAction SilentlyContinue }
                    $script:prevDeviceArtName = $oldName
                }

                $script:lastArtHash = $newHash
                $script:lastArtName = $newArtName
                $result.artwork_updated = $true
            }

            if ($trackKey -ne $script:lastTrackKey) {
                Save-ArtworkMeta $trackKey $script:lastArtName $script:lastArtHash
                $script:lastTrackKey = $trackKey
            }
            $result.artwork_name = $script:lastArtName
        }
        else {
            $script:lastTrackKey = $trackKey
            $result.artwork_name = if ($cachedArtExists) { $script:lastArtName } else { $null }
        }
    }
    catch {
        $script:gsmtcManager = $null
        $script:gsmtcRetryAt = (Get-Date).AddSeconds(15)
        $result.title = "Spotify unavailable"
        $result.artist = "Reconnecting media session"
        $result.status = "OFFLINE"
        $result.artwork_name = $null
    }

    return $result
}

# ------------------------------------------
# CIRCULAR GAUGE GENERATOR (ANDROID 4.4 PROOF)
# SVG renders ONLY the ring; HTML/CSS table-cell centers the text identically
# on Android 4.4.2 (Chromium 30), Android 6+, and desktop browsers.
# ------------------------------------------

function Make-Graph($value, $color = "#FFFFFF", $trackColor = "#292929", $displayText = $null) {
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

    return "<div class=`"gauge-box`"><svg class=`"gauge-svg`" viewBox=`"0 0 120 120`" width=`"82`" height=`"82`" xmlns=`"http://www.w3.org/2000/svg`"><circle cx=`"60`" cy=`"60`" r=`"$radius`" fill=`"none`" stroke=`"$trackColor`" stroke-width=`"9`"/>$progressArc</svg><div class=`"gauge-label`"><span class=`"$labelClass`">$displayText</span></div></div>"
}

# ------------------------------------------
# LIBREHARDWAREMONITOR FAST SENSOR LOOKUPS
# Uses persistent WebClient + cached SensorId string scan (~2ms total, 0 JSON parse)
# Discovers SensorIds dynamically once via JavaScriptSerializer on startup or mismatch.
# ------------------------------------------

Add-Type -AssemblyName System.Web.Extensions
$webClient = New-Object System.Net.WebClient
$webClient.Encoding = [System.Text.Encoding]::UTF8
$webClient.Headers.Add("Cache-Control", "no-cache")
$jsonSerializer = New-Object System.Web.Script.Serialization.JavaScriptSerializer
$jsonSerializer.MaxJsonLength = 10485760

$cachedSensorIds = @{
    CpuTemp = $null
    GpuTemp = $null
    CpuLoad = $null
    GpuLoad = $null
}

function Find-LHMSensorDict($nodes, $hardwarePattern, $sensorType, $sensorPattern, $insideHardware = $false) {
    if ($null -eq $nodes) { return $null }
    foreach ($node in $nodes) {
        if ($null -eq $node) { continue }
        $hardwareFound = $insideHardware
        $text = [string]$node["Text"]
        if ($text -match $hardwarePattern) {
            $hardwareFound = $true
        }

        if ($hardwareFound -and ([string]$node["Type"]) -eq $sensorType -and
            ([string]$node["Value"]) -and $text -match $sensorPattern) {
            return $node
        }

        $children = $node["Children"]
        if ($null -ne $children) {
            $found = Find-LHMSensorDict $children $hardwarePattern $sensorType $sensorPattern $hardwareFound
            if ($null -ne $found) { return $found }
        }
    }
    return $null
}

function Discover-LHMSensorIds([string]$rawJson) {
    try {
        $root = $script:jsonSerializer.DeserializeObject($rawJson)
        if ($null -eq $root) { return }
        $nodes = @($root)

        $cpuHw = @("AMD Ryzen|AMD CPU|Intel Core|Intel CPU|CPU")
        $gpuHw = @("NVIDIA|GeForce|RTX|GTX|Radeon RX|Intel.*Arc", "Radeon|Intel.*Graphics|GPU")

        $script:cachedSensorIds.CpuTemp = $null
        foreach ($hw in $cpuHw) {
            foreach ($p in @("Tctl/Tdie|CPU Package|Package", "CCD|Die", "Core")) {
                $n = Find-LHMSensorDict $nodes $hw "Temperature" $p
                if ($null -ne $n -and $n["SensorId"]) { $script:cachedSensorIds.CpuTemp = [string]$n["SensorId"]; break }
            }
            if ($script:cachedSensorIds.CpuTemp) { break }
        }

        $script:cachedSensorIds.GpuTemp = $null
        foreach ($hw in $gpuHw) {
            foreach ($p in @("GPU Core", "GPU Temperature|Core")) {
                $n = Find-LHMSensorDict $nodes $hw "Temperature" $p
                if ($null -ne $n -and $n["SensorId"]) { $script:cachedSensorIds.GpuTemp = [string]$n["SensorId"]; break }
            }
            if ($script:cachedSensorIds.GpuTemp) { break }
        }

        $script:cachedSensorIds.CpuLoad = $null
        foreach ($hw in $cpuHw) {
            foreach ($p in @("^CPU Total$", "Total")) {
                $n = Find-LHMSensorDict $nodes $hw "Load" $p
                if ($null -ne $n -and $n["SensorId"]) { $script:cachedSensorIds.CpuLoad = [string]$n["SensorId"]; break }
            }
            if ($script:cachedSensorIds.CpuLoad) { break }
        }

        $script:cachedSensorIds.GpuLoad = $null
        foreach ($hw in $gpuHw) {
            foreach ($p in @("^GPU Core$", "^D3D 3D$", "GPU Core|3D|Utilization")) {
                $n = Find-LHMSensorDict $nodes $hw "Load" $p
                if ($null -ne $n -and $n["SensorId"]) { $script:cachedSensorIds.GpuLoad = [string]$n["SensorId"]; break }
            }
            if ($script:cachedSensorIds.GpuLoad) { break }
        }
    }
    catch {}
}

function Read-CachedSensorValue([string]$rawJson, [string]$sensorId) {
    if ([string]::IsNullOrEmpty($rawJson) -or [string]::IsNullOrEmpty($sensorId)) { return $null }
    $needle = '"SensorId":"' + $sensorId + '"'
    $idx = $rawJson.IndexOf($needle, [System.StringComparison]::Ordinal)
    if ($idx -lt 0) { return $null }
    $valKey = '"Value":"'
    $vStart = $rawJson.LastIndexOf($valKey, $idx, [System.StringComparison]::Ordinal)
    if ($vStart -lt 0 -or ($idx - $vStart) -gt 240) { return $null }
    $vStart += $valKey.Length
    $vEnd = $rawJson.IndexOf('"', $vStart)
    if ($vEnd -le $vStart) { return $null }
    $valStr = $rawJson.Substring($vStart, $vEnd - $vStart)
    $m = [regex]::Match($valStr, '-?\d+(\.\d+)?')
    if (-not $m.Success) { return $null }
    return [double]::Parse($m.Value, $invCulture)
}

function Fetch-LHMSnapshot {
    try {
        return $script:webClient.DownloadString($lhmUrl)
    }
    catch {
        return $null
    }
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
$repeatOneIcon = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M17 2l4 4-4 4M3 11V9a3 3 0 0 1 3-3h15M7 22l-4-4 4-4m14-1v2a3 3 0 0 1-3 3H3"/><path d="M11 10.5l1.5-1v5"/></svg>'
$pauseIcon = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M8 5v14M16 5v14"/></svg>'
$playArrowIcon = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M7 4l13 8-13 8z"/></svg>'
$githubIcon = '<svg class="gh-icon" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0 0 16 8c0-4.42-3.58-8-8-8z"/></svg>'

# ------------------------------------------
# MAIN MONITORING LOOP
# ------------------------------------------

$previousNetwork = $null
$netStopwatch = [System.Diagnostics.Stopwatch]::StartNew()
$cycleStopwatch = New-Object System.Diagnostics.Stopwatch
$cycleCount = 0
$lastGpuValue = 0
$lastStateJson = $null
$degChar = [string][char]0x00B0

try {
    while ($true) {
        $cycleStopwatch.Restart()
        $cycleCount++
        Update-SettingsIfChanged
        $theme = Get-ActiveTheme
        $tempUnit = [string]$appSettings.temp_unit
        $showSpotify = [bool]$appSettings.show_spotify

        # Fetch raw LHM JSON via persistent WebClient (~2ms) and scan cached SensorIds (<0.2ms, zero parse!)
        $lhmRaw = Fetch-LHMSnapshot
        $cpuTempVal = $null
        $gpuTempVal = $null
        $cpuFromLhm = $null
        $gpuFromLhm = $null

        if ($null -ne $lhmRaw) {
            if (-not $cachedSensorIds.CpuTemp -and -not $cachedSensorIds.GpuTemp -and
                -not $cachedSensorIds.CpuLoad -and -not $cachedSensorIds.GpuLoad) {
                Discover-LHMSensorIds $lhmRaw
            }
            $cpuTempVal = Read-CachedSensorValue $lhmRaw $cachedSensorIds.CpuTemp
            $gpuTempVal = Read-CachedSensorValue $lhmRaw $cachedSensorIds.GpuTemp
            $cpuFromLhm = Read-CachedSensorValue $lhmRaw $cachedSensorIds.CpuLoad
            $gpuFromLhm = Read-CachedSensorValue $lhmRaw $cachedSensorIds.GpuLoad

            # Re-discover once if LHM restarted and sensor IDs shifted.
            if ($null -eq $cpuTempVal -and $null -eq $cpuFromLhm -and ($cycleCount % 6) -eq 0) {
                Discover-LHMSensorIds $lhmRaw
                $cpuTempVal = Read-CachedSensorValue $lhmRaw $cachedSensorIds.CpuTemp
                $gpuTempVal = Read-CachedSensorValue $lhmRaw $cachedSensorIds.GpuTemp
                $cpuFromLhm = Read-CachedSensorValue $lhmRaw $cachedSensorIds.CpuLoad
                $gpuFromLhm = Read-CachedSensorValue $lhmRaw $cachedSensorIds.GpuLoad
            }
        }

        $cpuTemp = if ($null -ne $cpuTempVal) { [math]::Round($cpuTempVal, 0) } else { "N/A" }
        $gpuTemp = if ($null -ne $gpuTempVal) { [math]::Round($gpuTempVal, 0) } else { "N/A" }

        # CPU USAGE: prefer LHM snapshot, fall back to persistent PerformanceCounter
        $cpu = if ($null -ne $cpuFromLhm) { Clamp-Percent $cpuFromLhm } else { Read-Counter $cpuCounter '\Processor(_Total)\% Processor Time' }

        # GPU USAGE: prefer LHM snapshot (avoids 2.6s Get-Counter CPU spike across 694 engines!)
        if ($null -ne $gpuFromLhm) {
            $gpu = Clamp-Percent $gpuFromLhm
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
        if ($showSpotify) {
            $spotifyData = Get-SpotifyStatus
            $spotifyTitle = [string]$spotifyData.title
            $spotifyArtist = [string]$spotifyData.artist
            $spotifyStatus = [string]$spotifyData.status

            $spotifyTitleHTML = [System.Net.WebUtility]::HtmlEncode($spotifyTitle)
            $spotifyArtistHTML = [System.Net.WebUtility]::HtmlEncode($spotifyArtist)
            $spotifyStatusHTML = [System.Net.WebUtility]::HtmlEncode($spotifyStatus)
            $artworkHTML = if ($spotifyData.artwork_name) {
                '<img class="album" src="' + $spotifyData.artwork_name + '" alt="">'
            }
            else {
                '<div class="album"></div>'
            }

            $playIcon = if ($spotifyStatus -match 'PLAYING') { $pauseIcon } else { $playArrowIcon }
            $shuffleClass = if ($spotifyData.shuffle) { "control active" } else { "control muted" }
            $repeatClass = if ($spotifyData.repeat -eq "LIST" -or $spotifyData.repeat -eq "TRACK") { "control active" } else { "control muted" }
            $activeRepeatIcon = if ($spotifyData.repeat -eq "TRACK") { $repeatOneIcon } else { $repeatIcon }
        }
        else {
            $spotifyData = @{ artwork_name = $null; artwork_updated = $false }
        }

        # GAUGES (theme-aware + optional dynamic temperature colors)
        $cpuTempNumber = 0.0
        $gpuTempNumber = 0.0
        $cpuTempValid = [double]::TryParse([string]$cpuTemp, [System.Globalization.NumberStyles]::Float, $invCulture, [ref]$cpuTempNumber)
        $gpuTempValid = [double]::TryParse([string]$gpuTemp, [System.Globalization.NumberStyles]::Float, $invCulture, [ref]$gpuTempNumber)

        $cpuTempArcColor = Get-TempArcColor $theme $cpuTempNumber $cpuTempValid
        $gpuTempArcColor = Get-TempArcColor $theme $gpuTempNumber $gpuTempValid
        $cpuUsageArcColor = Get-UsageArcColor $theme $cpu
        $gpuUsageArcColor = Get-UsageArcColor $theme $gpu
        $cpuDogCell = Get-BaobaoCell $theme $cpuTempNumber $cpuTempValid
        $gpuDogCell = Get-BaobaoCell $theme $gpuTempNumber $gpuTempValid
        $baseGaugeColor = [string]$theme.gauge
        $trackColor = [string]$theme.track

        $cpuGraph = Make-Graph $cpu $cpuUsageArcColor $trackColor
        $gpuGraph = Make-Graph $gpu $gpuUsageArcColor $trackColor
        $ramGraph = Make-Graph $ramPercent $baseGaugeColor $trackColor
        $diskGraph = Make-Graph $disk $baseGaugeColor $trackColor

        if ($cpuTempValid) {
            $cpuTempShown = if ($tempUnit -eq "F") { [math]::Round(($cpuTempNumber * 9 / 5) + 32, 0) } else { $cpuTempNumber }
            $cpuTempGaugeText = $cpuTempShown.ToString($invCulture) + "&#176;"
            $cpuTempDisplay = $cpuTempGaugeText + $tempUnit
            $cpuTempGraph = Make-Graph $cpuTempNumber $cpuTempArcColor $trackColor $cpuTempGaugeText
        }
        else {
            $cpuTempDisplay = "N/A"
            $cpuTempGraph = Make-Graph 0 $baseGaugeColor $trackColor "N/A"
        }

        if ($gpuTempValid) {
            $gpuTempShown = if ($tempUnit -eq "F") { [math]::Round(($gpuTempNumber * 9 / 5) + 32, 0) } else { $gpuTempNumber }
            $gpuTempGaugeText = $gpuTempShown.ToString($invCulture) + "&#176;"
            $gpuTempDisplay = $gpuTempGaugeText + $tempUnit
            $gpuTempGraph = Make-Graph $gpuTempNumber $gpuTempArcColor $trackColor $gpuTempGaugeText
        }
        else {
            $gpuTempDisplay = "N/A"
            $gpuTempGraph = Make-Graph 0 $baseGaugeColor $trackColor "N/A"
        }

        $tBg = [string]$theme.bg
        $tCard = [string]$theme.card
        $tBorder = [string]$theme.border
        $tText = [string]$theme.text
        $tSub = [string]$theme.sub
        $tMuted = [string]$theme.muted
        $tCtrlBg = [string]$theme.ctrl_bg
        $tCtrlActBg = [string]$theme.ctrl_active_bg
        $tCtrlActBorder = [string]$theme.ctrl_active_border
        $tArtBg = [string]$theme.art_bg
        $tTap = [string]$theme.tap_highlight
        $tAccent = [string]$theme.gauge

        if ($showSpotify) {
            $row1H = "23%"; $row2H = "22%"; $row3H = "21%"
            $spotifyRowHTML = "<tr style=`"height:21%`"><td colspan=`"6`" class=`"card music`"><table class=`"inner`"><tr><td class=`"art-cell`">$artworkHTML</td><td class=`"song-cell`"><div class=`"musicstatus`">NOW PLAYING &#183; $spotifyStatusHTML</div><div class=`"song`">$spotifyTitleHTML</div><div class=`"artist`">$spotifyArtistHTML</div></td><td class=`"ctrl-cell`"><a class=`"$shuffleClass`" href=`"pcd://shuffle`">$shuffleIcon</a><a class=`"control`" href=`"pcd://prev`">$previousIcon</a><a class=`"control play`" href=`"pcd://play`">$playIcon</a><a class=`"control`" href=`"pcd://next`">$nextIcon</a><a class=`"$repeatClass`" href=`"pcd://repeat`">$activeRepeatIcon</a></td></tr></table></td></tr>"
        }
        else {
            $row1H = "31%"; $row2H = "28%"; $row3H = "28%"
            $spotifyRowHTML = ""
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
<title>PcDashboard</title>
<style>
html,body,div,table,tr,td,span,img,a{-webkit-box-sizing:border-box;box-sizing:border-box}
html,body{margin:0;padding:0;width:100%;height:100%;background:$tBg;color:$tText;font-family:Arial,sans-serif;overflow:hidden}
.shell{width:100%;height:100%;padding:0 2px}
table.dashboard{border-collapse:separate;border-spacing:6px 5px;table-layout:fixed;width:100%;height:100%}
td.card{padding:6px 10px;background:$tCard;border:1px solid $tBorder;border-radius:6px;vertical-align:middle;overflow:hidden}
td.header{height:7%;background:$tBg;border:0;padding:0 2px;vertical-align:middle}
td.footer{height:6%;background:$tBg;border:0;color:$tSub;font-size:11px;padding:0 2px;vertical-align:middle}
td.music{padding:6px 10px}
table.inner{border-collapse:collapse;border-spacing:0;table-layout:fixed;width:100%;height:100%;background:transparent}
table.inner td{padding:0;border:0;border-radius:0;background:transparent;vertical-align:middle;overflow:hidden}
.brand{font-size:18px;font-weight:bold;letter-spacing:1.2px;color:$tText;text-align:left}
.meta{font-size:11px;color:$tSub;text-align:right;white-space:nowrap}
td.gauge-cell{width:92px;text-align:left}
td.metric-cell{padding-left:6px;vertical-align:middle}
td.dog-cell{width:84px;text-align:right;vertical-align:middle;padding-right:2px}
.dog-img{display:block;width:76px;height:76px;margin-left:auto}
.gauge-box{position:relative;width:82px;height:82px}
.gauge-svg{display:block;width:82px;height:82px}
.gauge-label{position:absolute;top:0;left:0;width:82px;height:82px;display:table}
.gauge-text{display:table-cell;width:82px;height:82px;vertical-align:middle;text-align:center;color:$tText;font-family:Arial,sans-serif;font-size:21px;font-weight:bold;line-height:1}
.gauge-text.compact{font-size:17px}
.heading{font-size:15px;font-weight:bold;letter-spacing:0.6px;color:$tText;margin-bottom:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sub{font-size:11px;color:$tSub;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.value{font-size:20px;font-weight:bold;color:$tText;margin:3px 0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.small{font-size:12px;color:$tSub;line-height:1.45;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.net-row{font-size:13px;color:$tText;line-height:1.55;white-space:nowrap}
.net-label{color:$tSub}
td.art-cell{width:84px}
.album{display:block;width:74px;height:74px;border-radius:6px;background:$tArtBg}
td.song-cell{padding:0 14px}
.musicstatus{font-size:10px;color:$tMuted;letter-spacing:0.8px;margin-bottom:3px;white-space:nowrap}
.song{font-size:16px;font-weight:bold;color:$tText;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.artist{font-size:13px;color:$tSub;margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
td.ctrl-cell{width:228px;text-align:right;white-space:nowrap}
a.control{display:inline-block;width:36px;height:36px;margin-left:5px;vertical-align:middle;text-align:center;text-decoration:none;border-radius:18px;border:1px solid transparent;-webkit-tap-highlight-color:$tTap}
a.control svg{width:22px;height:22px;margin-top:6px;fill:none;stroke:$tText;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
a.control.muted svg{stroke:$tMuted}
a.control.active{border-color:$tCtrlActBorder;background:$tCtrlActBg}
a.control.active svg{stroke:$tAccent}
a.control.play{border-color:$tBorder;background:$tCtrlBg}
a.control.play svg{fill:$tAccent;stroke:$tAccent}
.footer-credit{color:$tSub;font-size:11px;text-align:center;white-space:nowrap}
.gh-wrap{display:inline-block;margin-left:8px;vertical-align:middle;color:$tText}
.gh-icon{width:13px;height:13px;fill:$tText;vertical-align:middle;margin-right:4px;margin-top:-2px}
@media(min-width:1200px){
.brand{font-size:24px}.meta{font-size:14px}
td.gauge-cell{width:120px}
td.dog-cell{width:110px}.dog-img{width:98px;height:98px}
.gauge-box,.gauge-svg,.gauge-label,.gauge-text{width:106px;height:106px}
.gauge-text{font-size:27px}.gauge-text.compact{font-size:22px}
.heading{font-size:21px}.sub{font-size:15px}.value{font-size:27px}.small{font-size:16px}.net-row{font-size:17px}
td.art-cell{width:110px}.album{width:96px;height:96px;border-radius:8px}
.musicstatus{font-size:13px}.song{font-size:21px}.artist{font-size:16px}
td.ctrl-cell{width:290px}a.control{width:46px;height:46px;margin-left:7px;border-radius:23px}a.control svg{width:28px;height:28px;margin-top:8px}
td.footer,.footer-credit{font-size:14px}.gh-icon{width:16px;height:16px}
}
</style></head><body><div class="shell">
<table class="dashboard">
<tr style="height:7%"><td colspan="6" class="header"><table class="inner"><tr><td class="brand">PcDashboard</td><td class="meta">USB CONNECTED &nbsp; | &nbsp; $date &nbsp; $time</td></tr></table></td></tr>
<tr style="height:$row1H">
<td colspan="3" class="card"><table class="inner"><tr><td class="gauge-cell">$cpuGraph</td><td class="metric-cell"><div class="heading">CPU</div><div class="sub">$processorNameHTML</div><div class="value">$cpuText% &nbsp; | &nbsp; $cpuTempDisplay</div><div class="small">Processor utilization</div></td>$cpuDogCell</tr></table></td>
<td colspan="3" class="card"><table class="inner"><tr><td class="gauge-cell">$gpuGraph</td><td class="metric-cell"><div class="heading">GPU</div><div class="sub">$gpuNameHTML</div><div class="value">$gpuText% &nbsp; | &nbsp; $gpuTempDisplay</div><div class="small">Graphics utilization</div></td>$gpuDogCell</tr></table></td>
</tr>
<tr style="height:$row2H">
<td colspan="2" class="card"><table class="inner"><tr><td class="gauge-cell">$ramGraph</td><td class="metric-cell"><div class="heading">RAM</div><div class="sub">Memory</div><div class="value">$ramText%</div><div class="small">$usedRamText / $totalRamText GB</div></td></tr></table></td>
<td colspan="2" class="card"><table class="inner"><tr><td class="gauge-cell">$diskGraph</td><td class="metric-cell"><div class="heading">DISK ACTIVITY</div><div class="sub">Physical disk</div><div class="value">$diskText%</div><div class="small">System storage activity</div></td></tr></table></td>
<td colspan="2" class="card"><div class="heading">NETWORK</div><div class="net-row"><span class="net-label">Download:</span> $dlText MB/s</div><div class="net-row"><span class="net-label">Upload:</span> $ulText MB/s</div><div class="small">Uptime: $uptimeText</div></td>
</tr>
<tr style="height:$row3H">
<td colspan="3" class="card"><table class="inner"><tr><td class="gauge-cell">$cpuTempGraph</td><td class="metric-cell"><div class="heading">CPU TEMPERATURE</div><div class="value">$cpuTempDisplay</div><div class="small">Processor sensor</div></td></tr></table></td>
<td colspan="3" class="card"><table class="inner"><tr><td class="gauge-cell">$gpuTempGraph</td><td class="metric-cell"><div class="heading">GPU TEMPERATURE</div><div class="value">$gpuTempDisplay</div><div class="small">Graphics sensor</div></td></tr></table></td>
</tr>
$spotifyRowHTML
<tr style="height:6%"><td colspan="6" class="footer"><div class="footer-credit">Developed by Auritra Bose <span class="gh-wrap">$githubIcon<span>Arbose25</span></span></div></td></tr>
</table>
</div></body></html>
"@

        # --------------------------------------
        # SEND STATE: FAST FULL-DUPLEX SOCKET (V2) OR ATOMIC HTML FALLBACK
        # --------------------------------------

        $cpuMood = Get-BaobaoMood $theme $cpuTempNumber $cpuTempValid
        $gpuMood = Get-BaobaoMood $theme $gpuTempNumber $gpuTempValid
        $cpuTempGaugePlain = if ($cpuTempValid) { $cpuTempShown.ToString($invCulture) + $degChar } else { "N/A" }
        $gpuTempGaugePlain = if ($gpuTempValid) { $gpuTempShown.ToString($invCulture) + $degChar } else { "N/A" }
        $cpuTempDispPlain = if ($cpuTempValid) { $cpuTempGaugePlain + $tempUnit } else { "N/A" }
        $gpuTempDispPlain = if ($gpuTempValid) { $gpuTempGaugePlain + $tempUnit } else { "N/A" }

        $useLiveSocket = ($null -ne $cmdClient -and $cmdClient.IsV2Client)
        if ($useLiveSocket) {
            if ($showSpotify -and $spotifyData.artwork_name -and ($spotifyData.artwork_updated -or -not $artPushedToDevice)) {
                $null = Push-ArtworkIfNeeded $spotifyData $false
            }
            $stateObj = @{
                theme = @{
                    bg = $tBg; card = $tCard; border = $tBorder; text = $tText; sub = $tSub; muted = $tMuted
                    ctrl_bg = $tCtrlBg; ctrl_active_bg = $tCtrlActBg; ctrl_active_border = $tCtrlActBorder
                    art_bg = $tArtBg; gauge = $tAccent; track = $trackColor
                }
                meta = "USB CONNECTED  |  $date  $time"
                showSp = $showSpotify
                cpuName = $processorName
                gpuName = $gpuName
                cpu = $cpu; cpuTxt = $cpuText; cpuCol = $cpuUsageArcColor
                cpuTempDisp = $cpuTempDispPlain
                cpuTempArc = if ($cpuTempValid) { $cpuTempNumber } else { 0 }
                cpuTempGauge = $cpuTempGaugePlain
                cpuTCol = $cpuTempArcColor
                cpuMood = $cpuMood
                gpu = $gpu; gpuTxt = $gpuText; gpuCol = $gpuUsageArcColor
                gpuTempDisp = $gpuTempDispPlain
                gpuTempArc = if ($gpuTempValid) { $gpuTempNumber } else { 0 }
                gpuTempGauge = $gpuTempGaugePlain
                gpuTCol = $gpuTempArcColor
                gpuMood = $gpuMood
                ram = $ramPercent; ramTxt = $ramText; ramUsed = $usedRamText; ramTotal = $totalRamText
                disk = $disk; diskTxt = $diskText
                dl = $dlText; ul = $ulText; uptime = $uptimeText
            }
            if ($showSpotify) {
                $stateObj.sp = @{
                    status = $spotifyStatus
                    title = $spotifyTitle
                    artist = $spotifyArtist
                    shuffle = [bool]$spotifyData.shuffle
                    repeat = [string]$spotifyData.repeat
                    art = if ($spotifyData.artwork_name) { [string]$spotifyData.artwork_name } else { "" }
                }
            }
            $lastStateJson = $jsonSerializer.Serialize($stateObj)
            $useLiveSocket = $cmdClient.SendLine("STATE " + $lastStateJson)
        }

        if (-not $useLiveSocket) {
            if ($showSpotify -and $spotifyData.artwork_name -and ($spotifyData.artwork_updated -or -not $artPushedToDevice)) {
                $null = Push-ArtworkIfNeeded $spotifyData $false
            }
            # Fallback for older APKs without live v2 socket support: atomic write + push + mv.
            [System.IO.File]::WriteAllText($tempFile, $html, $utf8NoBom)
            Move-Item -Path $tempFile -Destination $htmlFile -Force
            $remoteTmp = "$remoteDir/index.tmp.html"
            if (Invoke-AdbQuiet "-s `"$device`" push `"$htmlFile`" `"$remoteTmp`"" 8000) {
                $null = Invoke-AdbQuiet "-s `"$device`" shell mv -f `"$remoteTmp`" `"$remoteDir/index.html`"" 5000
            }
        }

        if ($cycleCount -eq 1 -or ($cycleCount % 12) -eq 0) {
            Write-Host "Status $time | CPU: $cpuText% ($cpuTempDisplay) | GPU: $gpuText% ($gpuTempDisplay) | RAM: $ramText% | Disk: $diskText%"
        }

        $elapsedMs = $cycleStopwatch.ElapsedMilliseconds
        $waitBudgetMs = [math]::Max(200, [int]($pollIntervalMs - $elapsedMs))

        # Wait on command or settings-refresh event (0% CPU) for instant response.
        # In live v2 mode, Spotify commands are answered immediately over the socket
        # without re-running hardware sensors or spawning adb.exe!
        if ($null -ne $cmdClient) {
            $waitTimer = [System.Diagnostics.Stopwatch]::StartNew()
            while ($true) {
                $remainingMs = [int]($waitBudgetMs - $waitTimer.ElapsedMilliseconds)
                if ($remainingMs -le 0) { break }
                $gotCmd = $cmdClient.WaitForCommand($remainingMs, $refreshEvent)
                if (-not $gotCmd) {
                    if (-not $cmdClient.IsConnected) {
                        $adbForwardActive = Invoke-AdbQuiet "-s `"$device`" forward tcp:$cmdPort localabstract:$cmdSocketName" 4000
                    }
                    # Settings refresh event or timeout -> start next full cycle.
                    break
                }

                $pendingCmd = $null
                $didHello = $false
                $didTrackSkip = $false
                $didSpotifyCmd = $false
                $legacyBreak = $false
                $prevKeyBeforeSkip = $script:lastTrackKey

                while ($cmdClient.TryDequeue([ref]$pendingCmd)) {
                    if ($pendingCmd -eq "__hello__") {
                        $didHello = $true
                    }
                    elseif (Invoke-SpotifyControl $pendingCmd) {
                        $didSpotifyCmd = $true
                        if ($pendingCmd -eq "next" -or $pendingCmd -eq "prev") {
                            $didTrackSkip = $true
                        }
                    }
                }

                if ($didHello -and $cmdClient.IsV2Client) {
                    $artPushedToDevice = $false
                    if ($lastStateJson) {
                        if ($showSpotify -and $spotifyData.artwork_name) {
                            $null = Push-ArtworkIfNeeded $spotifyData $true
                        }
                        $null = $cmdClient.SendLine("STATE " + $lastStateJson)
                    }
                    else {
                        break
                    }
                }

                if ($didSpotifyCmd) {
                    if ($cmdClient.IsV2Client) {
                        if ($didTrackSkip) {
                            Start-Sleep -Milliseconds 160
                            $null = Send-SpotifyFastUpdate $true
                            if ($script:lastTrackKey -eq $prevKeyBeforeSkip) {
                                Start-Sleep -Milliseconds 280
                                $null = Send-SpotifyFastUpdate $true
                            }
                        }
                        else {
                            Start-Sleep -Milliseconds 65
                            $null = Send-SpotifyFastUpdate $false
                        }
                    }
                    else {
                        Start-Sleep -Milliseconds 220
                        $legacyBreak = $true
                    }
                }

                if ($legacyBreak) { break }
            }
            $waitTimer.Stop()
        }
        elseif ($null -ne $refreshEvent) {
            $null = $refreshEvent.WaitOne($waitBudgetMs)
        }
        else {
            Start-Sleep -Milliseconds $waitBudgetMs
        }
    }
}
finally {
    if ($null -ne $cmdClient) { try { $cmdClient.Dispose() } catch {} }
    if ($null -ne $refreshEvent) { try { $refreshEvent.Dispose() } catch {} }
    if ($adbForwardActive) { $null = Invoke-AdbQuiet "-s `"$device`" forward --remove tcp:$cmdPort" 3000 }
    if ($null -ne $webClient) { try { $webClient.Dispose() } catch {} }
    if ($null -ne $sha256) { try { $sha256.Dispose() } catch {} }
    if ($null -ne $cpuCounter) { try { $cpuCounter.Dispose() } catch {} }
    if ($null -ne $diskCounter) { try { $diskCounter.Dispose() } catch {} }
    if (Test-Path $tempFile) { Remove-Item $tempFile -Force -ErrorAction SilentlyContinue }
    if (Test-Path $tempMetaFile) { Remove-Item $tempMetaFile -Force -ErrorAction SilentlyContinue }
    $staleArtTmp = Join-Path $folder ("art." + $PID + ".tmp")
    if (Test-Path $staleArtTmp) { Remove-Item $staleArtTmp -Force -ErrorAction SilentlyContinue }
    if ($null -ne $monitorMutex) {
        try { $monitorMutex.ReleaseMutex() } catch {}
        try { $monitorMutex.Dispose() } catch {}
    }
    Write-Host "PcDashboard monitoring stopped."
}
