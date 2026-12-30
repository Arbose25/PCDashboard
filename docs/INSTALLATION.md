# PcDashboard — Installation & Troubleshooting Guide

PcDashboard displays real-time Windows PC hardware statistics and Spotify Now Playing on an Android phone or tablet (Android 4.4+) using **USB only** — no Wi-Fi, internet, Bluetooth, or LAN required.

---

## Package Contents

- `PCDashboard.exe` — Windows desktop launcher and control app
- `PCDashboardViewer-Android4.4-5.apk` — Android viewer for Android 4.4–5.x (API 19–22)
- `PCDashboardViewer-Android6plus.apk` — Android viewer for Android 6+ (API 23+, targets API 34)
- `monitor-v6.ps1` — Low-overhead monitoring, theme rendering, and native WinRT Spotify engine
- `themes.json` — Shared theme palettes for PC and Android
- `assets/` — Windows icon (`pcdashboard.ico`) and monochrome Baobao companion illustrations
- `platform-tools/` — Android Debug Bridge (`adb.exe`)
- `LibreHardwareMonitor/` — Hardware sensor provider

---

## 1. Android Setup

1. Open **Settings → About phone/tablet**.
2. Tap **Build number** 7 times to enable **Developer options**.
3. Open **Developer options** and enable **USB debugging**.
4. Connect the Android device to your Windows PC with a **USB data cable**.
5. Unlock the screen and tap **Allow** on the USB debugging authorization prompt.

### Android Permissions
Neither viewer APK requests **any** runtime permissions (no storage, media, phone, or internet permissions). Dashboard files are stored directly inside the app's own external folder (`/sdcard/Android/data/<package>/files/PCDashboard/`) over USB ADB.

---

## 2. Windows Setup

### Installer (recommended)
1. Download and run `PcDashboard_v1.0.1-Setup-Windows-x64.exe` from the [Releases](https://github.com/Arbose25/PCDashboard/releases) page.
2. Optionally check **Start PcDashboard when Windows starts** during installation (can also be toggled anytime in **Settings**).
3. Launch **PcDashboard** and approve the administrator prompt so LibreHardwareMonitor can read hardware sensors.

### Portable
1. Extract `PcDashboard_v1.0.1-Portable-Windows-x64.zip` into a regular folder (e.g., `C:\PcDashboard`).
2. Keep all files and subfolders together.
3. Run `PCDashboard.exe`. *(Note: the "Start with Windows" toggle is available in the installed edition only — portable build not supported.)*

---

## 3. Installing the Android Viewer APK

- **Automatic prompt:** The first time PcDashboard detects a new Android device (`Model [Serial]`), a popup shows its Android version and API level and recommends the right APK variant (**Android 6+ (Modern)** or **Android 4.4–5.x (Legacy)**).
- **Manual install anytime:** If you dismissed the popup or want to switch/reinstall an APK, open **Menu `☰` → Install APK**, select your device, and click **Install**.

---

## 4. Stopping Cleanly

Click **STOP** or close the **PcDashboard** window before disconnecting the USB cable. PcDashboard:
- terminates the monitoring script and process tree,
- closes LibreHardwareMonitor gracefully so its driver unloads cleanly,
- stops the ADB server, and
- performs a final native Win32 sweep of any remaining helper executable from the app folder (plus a kernel Job Object safety net).

Your portable folder can be moved or deleted right after closing PcDashboard.

---

## 5. Troubleshooting

- **Device does not appear in dropdown:** Confirm USB debugging is enabled, unlock the screen and accept the RSA prompt, make sure you are using a USB data cable (not charge-only), try another USB port, and click **Refresh**.
- **Viewer shows "Waiting for PcDashboard":** Confirm **START ALL** is active, keep the USB cable connected, and check **Settings → Open Log**.
- **Missed the APK popup:** Open **Menu `☰` → Install APK** to install directly over USB.
- **App fails to install:** Free up space on Android or uninstall any older test viewer signed with a different key, then retry from **Install APK**.
- **Temperatures show `N/A`:** Sensor readings depend on what LibreHardwareMonitor exposes for your CPU/GPU.
- **Spotify info not updating:** Ensure Spotify for Windows is open so Windows exposes an active media session.
