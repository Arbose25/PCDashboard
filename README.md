# PC Dashboard V2

**USB-only Windows PC monitoring dashboard for Android 4.4+ devices.**

PC Dashboard V2 displays live PC hardware and system statistics on an Android phone or tablet. It uses Android Debug Bridge (ADB) over USB and a companion Android WebView app. It does not require Wi-Fi, internet, Bluetooth, or LAN.

## Download and test

Windows installer and portable downloads are published as GitHub Actions artifacts under **Actions → Build PC Dashboard V2 USB test package**. Download the artifact named `PCDashboard-V2-USB-Windows-x64`.

Read the complete **[USB-only installation and troubleshooting guide](docs/INSTALLATION.md)** before installing.

## Features

- CPU/GPU utilization and available temperature sensors
- Dynamic processor and graphics adapter names
- RAM, disk, network throughput and uptime
- CPU/GPU history graphs
- Optional Spotify Now Playing and artwork
- ADB USB dashboard transfer
- Android companion viewer built for Android 4.4/API 19+
- LibreHardwareMonitor configured to start minimized

## Project folders

- `PCDashboard/` — Windows launcher, PowerShell monitor, Spotify helper, and dependencies
- `AndroidViewer/` — Android companion WebView application
- `.github/workflows/build-v2-test.yml` — Windows and Android package build

## Build notes

The Android viewer is built with Gradle and Java 17. The Windows launcher is packaged with PyInstaller. The test workflow bundles the APK, ADB, LibreHardwareMonitor, Spotify helper, and Windows EXE into a portable ZIP.

This V2 test build is intended for validation before the first stable release. Do not treat it as a production release until USB connection, Android WebView refresh, and hardware readings have been tested on target devices.

## License

PC Dashboard source and bundled third-party components may have different license terms. Review their respective license and notice files before redistribution.
