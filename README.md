# PC Dashboard (Beta) v1.0.0

**A USB-only Windows PC monitoring dashboard for Android phones and tablets.**

PC Dashboard displays live system information from a Windows PC on a connected Android device. Communication between the PC and Android viewer uses USB through Android Debug Bridge (ADB). No Wi-Fi, LAN, Bluetooth, or local network connection is used.

## Downloads

Download the Windows portable package from the **v1.0.0 GitHub Release**.

The package includes the Windows launcher, Android companion viewer APK, ADB platform tools, LibreHardwareMonitor, Spotify helper, monitoring script, and setup notes. Keep the extracted folder intact.

## Features

- CPU and GPU utilization and available temperature sensors
- Detected processor and graphics adapter names
- Memory and disk activity
- Network throughput and system uptime
- CPU and GPU history monitoring
- Optional Spotify Now Playing information and album artwork
- USB dashboard transfer through ADB
- Android companion viewer compatible with Android 4.4/API 19 and later

## Quick start

1. On Android, enable Developer options and USB debugging.
2. Connect the Android device to the Windows PC using a USB data cable.
3. Unlock Android and accept the USB debugging authorization prompt.
4. Extract the downloaded Windows portable ZIP.
5. Run `PCDashboard.exe`.
6. Use the Start controls in the Windows launcher. The launcher installs/updates the companion APK through USB and opens the dashboard.

See [docs/INSTALLATION.md](docs/INSTALLATION.md) for full setup and troubleshooting instructions.

## Requirements

- Windows 10/11, 64-bit
- Android 4.4/API 19 or later
- USB data cable and USB debugging enabled
- LibreHardwareMonitor sensor availability for temperature readings
- Spotify for Windows with an active media session for Now Playing integration

## Privacy and connectivity

PC Dashboard transfers the dashboard page and artwork to Android storage over USB. The Android viewer reads those local files. The viewer does not need internet or network permission.

## Release notes — Beta v1.0.0

First public beta of the USB-only PC monitoring dashboard, including the Windows launcher and Android WebView companion viewer. This is the tested pre-redesign build.

## Third-party components

The distribution bundles third-party components including Android platform-tools and LibreHardwareMonitor. Their respective licenses and notices apply. Review the bundled notices and upstream project terms before redistribution.
