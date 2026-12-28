# PC Dashboard (Beta) v1.0.0 — Installation Guide

PC Dashboard displays Windows PC monitoring information on an Android phone or tablet using a direct USB connection.

**No Wi-Fi, LAN, Bluetooth, internet, or local network is required between the PC and Android device.**

## Package contents

The Windows portable package contains:
- `PCDashboard.exe` — Windows launcher
- `PCDashboardViewer.apk` — Android dashboard viewer (installed automatically by the launcher)
- `monitor-v6.ps1` — metrics collection and dashboard generation
- `spotify_nowplaying.exe` — optional Spotify media-session helper
- `platform-tools/` — ADB
- `LibreHardwareMonitor/` — hardware sensor provider

Keep the complete directory structure intact.

## Android preparation

1. Open **Settings → About phone/tablet**.
2. Tap **Build number** seven times to enable Developer options (the wording can vary by device).
3. Open **Developer options** and enable **USB debugging**.
4. Connect the device to the PC with a USB data cable.
5. Unlock the Android device and accept the USB debugging authorization prompt. Only allow a PC you trust.

## Windows setup

1. Download the portable ZIP from the GitHub Release assets.
2. Extract the ZIP to a normal folder, for example `C:\PCDashboard`.
3. Do not move individual files out of the extracted folder.
4. Run `PCDashboard.exe`. Approve the Windows administrator prompt if requested.
5. Select your Android device if the launcher asks you to choose one.
6. Press **START ALL** if the services do not start automatically.

The launcher starts LibreHardwareMonitor, starts the PowerShell monitoring loop, transfers the dashboard and album artwork over ADB, installs or updates the Android viewer APK, and opens the viewer.

## Stop and disconnect

1. Press **STOP** in the Windows launcher.
2. Close the dashboard viewer on Android.
3. Disconnect the USB cable.

## Troubleshooting

### ADB does not detect the device
- Confirm USB debugging is enabled.
- Unlock Android and accept the RSA authorization dialog.
- Use a data-capable USB cable.
- Try another USB port and use Refresh in the launcher.

### The viewer displays “Waiting for PC Dashboard”
- Keep the USB cable connected.
- Confirm monitoring is running on Windows.
- Check `monitor.log` beside the launcher for ADB push errors.
- Use **Open tablet dashboard** after monitoring starts.

### Android reports that the app cannot be installed
- Check available device storage.
- If a previously installed APK has a different signing key, uninstall that old viewer and run the Windows launcher again.
- Confirm Android 4.4/API 19 or later.

### Temperature readings show N/A
Temperature readings depend on sensors exposed by LibreHardwareMonitor and supported by the PC hardware. Utilization and other readings can still work when a temperature sensor is unavailable.

### Spotify information is missing
Spotify integration is optional. It requires Spotify for Windows and an active Windows media session.

## USB-only and privacy notes

ADB handles device detection, APK installation, dashboard HTML transfer, and artwork transfer over USB. The Android viewer displays the local files transferred to device storage. It does not need Wi-Fi or internet.

## Beta status

This is **PC Dashboard (Beta) v1.0.0**, the first tested beta release. Hardware sensor availability can vary by PC. Please report reproducible bugs with Windows version, Android model/version, and relevant launcher log excerpts.
