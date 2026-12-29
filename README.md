# PcDashboard

**System Monitoring Companion** — Turn any Android phone or tablet (Android 4.4+) into a real-time external PC monitoring display over **USB only**. No Wi-Fi, internet, Bluetooth, or local network required.

---

## Features

- **USB-only connection via ADB** — works offline with zero Wi-Fi or LAN setup.
- **Broad Android compatibility** — dedicated APKs for **Android 4.4–5.x** (legacy WebView) and **Android 6+**.
- **Real-time hardware monitoring** — dynamic CPU & GPU detection (no hardcoded names), utilization gauges, CPU/GPU temperatures, RAM usage, disk activity, network download/upload speeds, and system uptime.
- **Ultra-low overhead** — native WinRT Spotify polling (zero helper EXEs), single LibreHardwareMonitor JSON snapshot with cached sensor IDs, persistent .NET counters, `BelowNormal` priority, and minimal SSD writes.
- **Spotify Now Playing & interactive controls** — full-color album artwork (with smart hash-based caching that works on Android 4.4 and modern WebView) plus tap-to-control **Shuffle, Previous, Play/Pause, Next, and Repeat** over USB.
- **8 customizable themes** — Monochrome, Pure OLED Minimal, Amber Terminal, Phosphor Green, Arctic Slate, Crimson Gaming, Nordic Paper (Light), and **Dynamic Temp-Aware**.
  - Sync the desktop app theme with Android or pick an independent PC theme.
  - Custom **Usage** (`%`) and **Temperature** (`°C`/`°F`) threshold sliders and colors for Dynamic Temp-Aware.
  - Optional monochrome **Baobao** dog companion inside CPU & GPU cards that reacts to temperatures (happy / fine / sad), switchable on or off.
- **Polished Windows desktop app** — theme-matched titlebar, rounded cards with hover animations, animated slider toggles, slide-out navigation menu, optional **minimize to system tray**, live settings (`2s / 3s / 5s / 10s` refresh, `°C / °F`, hide/show Spotify bar), **Open Log**, and **Check for Updates**.
- **Clean startup & shutdown** — optional **Start with Windows** (installer version only, toggled in Settings) and full background process cleanup on exit.

---

## Quick Setup (3 Minutes)

### Step 1 — Enable USB Debugging on your Android device
1. Open **Settings → About phone/tablet**.
2. Tap **Build number** 7 times to unlock **Developer options**.
3. Open **Developer options** and turn on **USB debugging**.
4. Connect the Android device to your Windows PC using a **USB data cable**.
5. Unlock the device and tap **Allow** on the USB debugging prompt (optionally check *Always allow from this computer*).

### Step 2 — Install or Extract PcDashboard on Windows
Choose **one** option from the [Releases](https://github.com/Arbose25/PCDashboard/releases) page:

- **Installer (recommended):** Run `PcDashboard_v1.0.0-Setup-Windows-x64.exe`. *(Includes optional "Start PcDashboard when Windows starts".)*
- **Portable:** Extract `PcDashboard_v1.0.0-Portable-Windows-x64.zip` into a normal folder (e.g., `C:\PcDashboard`) and keep all files together.

### Step 3 — Launch
1. Open **PcDashboard.exe** (approve the Windows administrator prompt so hardware sensors can be read).
2. PcDashboard automatically:
   - starts **LibreHardwareMonitor**,
   - detects your Android device over USB,
   - installs the matching Android viewer APK (`Android 4.4–5.x` or `Android 6+`),
   - opens the live dashboard on your Android screen.

If more than one device is connected, pick the one you want from the **Android Device** dropdown and click **START ALL**.

---

## Using PcDashboard

- Click **`☰`** (top-left) to open the side menu: **Dashboard**, **Themes**, **Settings**, **About**, and **Check for Updates**.
- **Stopping:** Click **STOP** (or close PcDashboard) before unplugging the USB cable. All helper processes exit cleanly so nothing stays running in the background.
- **Spotify controls:** Tap Shuffle, Previous, Play/Pause, Next, or Repeat directly on the Android screen (requires Spotify for Windows playing/open).

---

## Troubleshooting

| Issue | Fix |
|---|---|
| Device not listed | Use a **USB data cable** (not charge-only), confirm USB debugging is on, unlock the device to accept the RSA prompt, and click **Refresh**. |
| Viewer says *"Waiting for PcDashboard"* | Make sure **START ALL** is running in PcDashboard and check **Settings → Open Log**. |
| Temperatures show `N/A` | Sensor exposure depends on hardware support in LibreHardwareMonitor. |
| App not installed on Android | Free up storage or uninstall any older manually-installed PcDashboard viewer, then click **START ALL**. |

See [docs/INSTALLATION.md](docs/INSTALLATION.md) for more details.

---

Developed by **Auritra Bose** · GitHub: [@Arbose25](https://github.com/Arbose25/PCDashboard)
