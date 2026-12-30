# PcDashboard

**System Monitoring Companion**

> Do you have an old device laying around in your drawer, collecting dust? Don't know what to do with it? Then this application is for you! This is a lightweight system monitoring app. It will reside under or beside your monitor as a little companion and show your system usages.
>
> And another feature you might love — if you are using Spotify, you can also see what track is playing and also control tracks from the system monitor itself.

Turn any Android phone or tablet (Android 4.4+) into a real-time external PC monitoring display over **USB only**. No Wi-Fi, internet, Bluetooth, or local network required.

---

## Features

- **USB-only connection via ADB** — works completely offline with zero Wi-Fi or LAN setup.
- **Zero Android permissions required** — both viewer APKs use their app-specific folder, so newer Android devices never ask for storage, media, or network permissions.
- **Broad Android compatibility** — dedicated APKs for **Android 4.4–5.x** (legacy WebView) and **Android 6+** (`targetSdk 34`), both supporting **auto-rotate landscape** (`sensorLandscape`).
- **Built-in APK installer** — automatically detects new Android devices (shown as `Model [Serial]`) and asks which APK version to install, plus a dedicated **Install APK** section in the side menu to install or switch versions anytime.
- **Real-time hardware monitoring** — dynamic CPU & GPU detection (no hardcoded names), utilization gauges, CPU/GPU temperatures, RAM usage, disk activity, network download/upload speeds, and system uptime.
- **Ultra-low overhead & instant response** — non-blocking desktop UI (background ADB/startup checks), cached rounded-canvas rendering, native WinRT Spotify polling (zero helper EXEs), single LibreHardwareMonitor JSON snapshot with cached sensor IDs, persistent .NET counters, `BelowNormal` priority, atomic HTML updates, and minimal SSD writes.
- **Spotify Now Playing & interactive controls** — full-color album artwork (hash-cached for Android 4.4 and modern WebView) plus tap-to-control **Shuffle, Previous, Play/Pause, Next, and Repeat** over USB.
- **8 customizable themes** — Monochrome, Pure OLED Minimal, Amber Terminal, Phosphor Green, Arctic Slate, Crimson Gaming, Nordic Paper (Light), and **Dynamic Temp-Aware**:
  - Sync the desktop app theme with Android or pick an independent PC theme.
  - Separate custom sliders for **Usage (`%`)** and **Temperature (`°C`/`°F`)** with customizable **Normal / Medium / Redline** colors.
  - Optional monochrome **Baobao** dog companion inside CPU & GPU cards (embedded inline for instant updates even on Android 4.4) that reacts to temperatures (happy / fine / sad), switchable on or off.
- **Polished Windows desktop app** — custom Windows & Android gauge icons, theme-matched native titlebar, rounded cards with soft shadows, smooth hover & slide-out menu animations, animated toggle switches, optional **minimize to system tray**, live settings (`2s / 3s / 5s / 10s` refresh, `°C / °F`, show/hide Spotify bar), **Open Log**, and **Check for Updates**.
- **Clean startup & exit** — optional **Start with Windows** (installer edition only, toggled in Settings) and automatic cleanup of all background helper processes when closed.

---

## Quick Setup (3 Minutes)

### Step 1 — Enable USB Debugging on Your Android Device
1. Open **Settings → About phone/tablet**.
2. Tap **Build number** 7 times to unlock **Developer options**.
3. Open **Developer options** and turn on **USB debugging**.
4. Connect the Android device to your Windows PC using a **USB data cable**.
5. Unlock the device and tap **Allow** on the USB debugging prompt (optionally check *Always allow from this computer*).

### Step 2 — Install or Extract PcDashboard on Windows
Download **one** option from the [Releases](https://github.com/Arbose25/PCDashboard/releases) page:

- **Installer (recommended):** Run `PcDashboard_v1.0.1-Setup-Windows-x64.exe`. *(Includes optional "Start PcDashboard when Windows starts".)*
- **Portable:** Extract `PcDashboard_v1.0.1-Portable-Windows-x64.zip` into a normal folder (e.g., `C:\PcDashboard`) and keep all files together.

### Step 3 — Launch & Connect
1. Open **PcDashboard.exe** and approve the Windows administrator prompt so hardware sensors can be read.
2. When your Android device is detected for the first time, a popup asks which APK to install (**Android 6+ (Modern)** or **Android 4.4–5.x (Legacy)**), highlighting the recommended one for your device.
3. Click your choice (or install later from **Menu `☰` → Install APK**).
4. PcDashboard starts **LibreHardwareMonitor**, launches the monitoring loop, transfers the dashboard over USB, and opens it on your Android screen automatically.

If more than one device is connected, choose the device from the **Android Device** dropdown (`Model [Serial]`) and click **START ALL**.

---

## Using PcDashboard

- Click **`☰`** (top-left) to open the side menu: **Dashboard**, **Themes**, **Install APK**, **Settings**, **About**, and **Check for Updates**.
- **Auto-rotate:** Flip your Android phone or tablet 180° in landscape and the dashboard rotates automatically.
- **Spotify controls:** Tap Shuffle, Previous, Play/Pause, Next, or Repeat directly on the Android screen (requires Spotify for Windows open).
- **Stopping:** Click **STOP** (or close PcDashboard) before unplugging the USB cable. All helper processes stop cleanly so nothing stays running in the background.

---

## Troubleshooting

| Issue | Fix |
|---|---|
| Device not listed | Use a **USB data cable** (not charge-only), confirm USB debugging is on, unlock the device to accept the RSA prompt, and click **Refresh**. |
| Viewer says *"Waiting for PcDashboard"* | Confirm **START ALL** is running in PcDashboard and check **Settings → Open Log**. |
| Missed the APK install popup | Open **Menu `☰` → Install APK** and install the recommended version for your device. |
| Temperatures show `N/A` | Sensor availability depends on hardware support in LibreHardwareMonitor. |
| App fails to install on Android | Free up storage or uninstall any older test viewer with a different signature, then install again from **Install APK**. |

See [docs/INSTALLATION.md](docs/INSTALLATION.md) for the full guide.

---

Developed by **Auritra Bose** · GitHub: [@Arbose25](https://github.com/Arbose25/PCDashboard)
