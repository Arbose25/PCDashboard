# PcDashboard — USB-Only Setup Guide

PcDashboard displays real-time Windows PC hardware statistics and Spotify Now Playing on an Android phone or tablet (Android 4.4+) using **USB only** — no Wi-Fi, internet, Bluetooth, or LAN required.

## Package Contents

- `PCDashboard.exe` — Windows desktop launcher and control app
- `PCDashboardViewer-Android4.4-5.apk` — Android viewer for Android 4.4–5.x (API 19–22)
- `PCDashboardViewer-Android6plus.apk` — Android viewer for Android 6+ (API 23+)
- `monitor-v6.ps1` — Low-overhead monitoring, theme rendering, and native WinRT Spotify engine
- `themes.json` — Shared theme palettes for PC and Android
- `assets/` — Monochrome Baobao companion illustrations for Dynamic Temp-Aware theme
- `platform-tools/` — Android Debug Bridge (`adb.exe`)
- `LibreHardwareMonitor/` — Hardware sensor provider

## Android Setup

1. Open **Settings → About phone/tablet**.
2. Tap **Build number** 7 times to enable **Developer options**.
3. Open **Developer options** and enable **USB debugging**.
4. Connect the Android device to your Windows PC with a **USB data cable**.
5. Unlock the device and accept the USB debugging authorization prompt.

## Windows Setup

### Installer (recommended)
1. Download and run `PcDashboard_v1.0.0-Setup-Windows-x64.exe` from the [Releases](https://github.com/Arbose25/PCDashboard/releases) page.
2. Optionally enable **Start PcDashboard when Windows starts** during setup (can also be toggled later inside **Settings**).
3. Launch **PcDashboard** and approve the administrator prompt so hardware sensors can be read.

### Portable
1. Extract `PcDashboard_v1.0.0-Portable-Windows-x64.zip` to a normal folder (for example `C:\PcDashboard`).
2. Keep all files and subfolders together.
3. Run `PCDashboard.exe`. *(Note: Windows startup toggle is available in the installed edition only.)*

The launcher starts LibreHardwareMonitor, starts the monitoring engine, detects your Android API level, installs the matching viewer APK over ADB, transfers the dashboard over USB, and opens the viewer automatically.

## Stopping

Click **STOP** or close the PcDashboard window before unplugging the USB cable. PcDashboard stops the monitor, LibreHardwareMonitor (if launched by PcDashboard), and the ADB server cleanly so no background processes remain running.

## Troubleshooting

- **ADB does not show the device:** Verify USB debugging is enabled, unlock the screen for the RSA prompt, use a USB data cable, try another USB port, and click **Refresh**.
- **Viewer shows "Waiting for PcDashboard":** Confirm **START ALL** is active, keep the cable connected, and check **Settings → Open Log**.
- **App fails to install:** Check free storage, remove any older test viewer with a different signature, and press **START ALL** again.
- **Missing temperatures:** Temperature readings depend on sensors exposed by LibreHardwareMonitor on your specific CPU/GPU.
- **Spotify missing:** Open Spotify for Windows so Windows exposes an active media session.
