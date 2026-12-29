from __future__ import annotations

import ctypes
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from ctypes import wintypes
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk


APP_NAME = "PC Dashboard"
APP_VERSION = "2.1.0"
REPO_URL = "https://github.com/Arbose25/PCDashboardv2.0.0"
TRAY_TOOLTIP = "PcDashboard \u2014 System Monitor"
STARTUP_TASK_NAME = "PCDashboardAutoStart"
REFRESH_EVENT_NAME = "Local\\PCDashboardRefresh"
LHM_PORT = 8085
TABLET_FOLDER = "/sdcard/PCDashboard"
TABLET_INDEX = TABLET_FOLDER + "/index.html"

DEFAULT_SETTINGS = {
    "android_theme": "monochrome",
    "pc_theme": "monochrome",
    "sync_themes": True,
    "refresh_seconds": 5,
    "temp_unit": "C",
    "show_spotify": True,
    "auto_start_monitoring": True,
    "start_minimized_on_autostart": False,
}

FALLBACK_THEMES = {
    "monochrome": {
        "name": "Monochrome",
        "description": "Pitch-black studio look with crisp white gauges",
        "bg": "#000000",
        "card": "#090909",
        "card_alt": "#141414",
        "border": "#303030",
        "gauge": "#FFFFFF",
        "track": "#292929",
        "text": "#F5F5F5",
        "sub": "#AAAAAA",
        "muted": "#6E6E6E",
        "accent": "#FFFFFF",
        "accent_text": "#000000",
        "ctrl_bg": "#161616",
        "ctrl_active_bg": "#1A1A1A",
        "ctrl_active_border": "#555555",
        "divider": "#1C1C1C",
        "dynamic_temp": False,
    }
}


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


ROOT = app_dir()
THEMES_FILE = ROOT / "themes.json"
SETTINGS_FILE = ROOT / "settings.json"
INSTALLED_MARKER = ROOT / ".installed"


def is_installed_build() -> bool:
    return INSTALLED_MARKER.is_file()


def load_themes() -> dict[str, dict]:
    try:
        data = json.loads(THEMES_FILE.read_text(encoding="utf-8"))
        themes = data.get("themes", {})
        if isinstance(themes, dict) and themes:
            merged: dict[str, dict] = {}
            base = FALLBACK_THEMES["monochrome"]
            for key, raw in themes.items():
                if isinstance(raw, dict):
                    item = dict(base)
                    item.update(raw)
                    merged[str(key)] = item
            if merged:
                return merged
    except Exception:
        pass
    return dict(FALLBACK_THEMES)


def load_settings(valid_themes: dict[str, dict]) -> dict:
    settings = dict(DEFAULT_SETTINGS)
    try:
        if SETTINGS_FILE.is_file():
            raw = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                settings.update(raw)
    except Exception:
        pass
    if settings["android_theme"] not in valid_themes:
        settings["android_theme"] = next(iter(valid_themes))
    if settings["pc_theme"] not in valid_themes:
        settings["pc_theme"] = settings["android_theme"]
    try:
        settings["refresh_seconds"] = max(2, min(30, int(settings["refresh_seconds"])))
    except (ValueError, TypeError):
        settings["refresh_seconds"] = 5
    settings["temp_unit"] = "F" if str(settings["temp_unit"]).upper() == "F" else "C"
    for bkey in ("sync_themes", "show_spotify", "auto_start_monitoring", "start_minimized_on_autostart"):
        settings[bkey] = bool(settings[bkey])
    return settings


def save_settings(settings: dict) -> None:
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    os.replace(tmp, SETTINGS_FILE)
    signal_monitor_refresh()


def signal_monitor_refresh() -> None:
    if os.name != "nt":
        return
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        EVENT_MODIFY_STATE = 0x0002
        kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.OpenEventW.restype = wintypes.HANDLE
        kernel32.SetEvent.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenEventW(EVENT_MODIFY_STATE, False, REFRESH_EVENT_NAME)
        if handle:
            kernel32.SetEvent(handle)
            kernel32.CloseHandle(handle)
    except Exception:
        pass


def run_capture(args: list[str], timeout: int = 8) -> subprocess.CompletedProcess:
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def get_startup_task_enabled() -> bool:
    if os.name != "nt" or not is_installed_build():
        return False
    try:
        res = run_capture(["schtasks", "/Query", "/TN", STARTUP_TASK_NAME], timeout=5)
        return res.returncode == 0
    except Exception:
        return False


def set_startup_task_enabled(enable: bool) -> tuple[bool, str]:
    if os.name != "nt" or not is_installed_build():
        return False, "Windows startup is available in the installed version only."
    exe_path = Path(sys.executable).resolve() if getattr(sys, "frozen", False) else (ROOT / "PCDashboard.exe")
    if enable:
        tr = f'"{exe_path}" --autostart'
        res = run_capture(
            ["schtasks", "/Create", "/TN", STARTUP_TASK_NAME, "/TR", tr, "/SC", "ONLOGON", "/RL", "HIGHEST", "/F"],
            timeout=10,
        )
        if res.returncode != 0:
            return False, (res.stderr or res.stdout or "Failed to create startup task.").strip()
        return True, "PC Dashboard will start automatically when Windows starts."
    res = run_capture(["schtasks", "/Delete", "/TN", STARTUP_TASK_NAME, "/F"], timeout=10)
    if res.returncode != 0 and "cannot find" not in (res.stderr + res.stdout).lower():
        return False, (res.stderr or res.stdout or "Failed to remove startup task.").strip()
    return True, "Windows startup disabled."


def find_lhm_exe() -> Path | None:
    preferred = ROOT / "LibreHardwareMonitor" / "LibreHardwareMonitor.exe"
    if preferred.is_file():
        return preferred
    matches = list(ROOT.rglob("LibreHardwareMonitor.exe"))
    return matches[0] if matches else None


def configure_lhm(exe: Path) -> None:
    """Enable LHM's built-in HTTP sensor server in its adjacent .config file."""
    config = exe.with_suffix(".config")
    if config.exists():
        tree = ET.parse(config)
        root = tree.getroot()
    else:
        root = ET.Element("configuration")
        tree = ET.ElementTree(root)

    app_settings = root.find("appSettings")
    if app_settings is None:
        app_settings = ET.SubElement(root, "appSettings")

    def set_setting(key: str, value: str) -> None:
        entry = next((x for x in app_settings.findall("add") if x.get("key") == key), None)
        if entry is None:
            entry = ET.SubElement(app_settings, "add")
            entry.set("key", key)
        entry.set("value", value)

    set_setting("runWebServerMenuItem", "true")
    set_setting("listenerIp", "127.0.0.1")
    set_setting("listenerPort", str(LHM_PORT))
    set_setting("startMinMenuItem", "true")
    set_setting("minTrayMenuItem", "true")
    tree.write(config, encoding="utf-8", xml_declaration=True)


class WindowsTrayIcon:
    """Zero-dependency Windows system tray icon using Shell_NotifyIconW."""

    WM_DESTROY = 0x0002
    WM_CLOSE = 0x0010
    WM_LBUTTONUP = 0x0202
    WM_LBUTTONDBLCLK = 0x0203
    WM_RBUTTONUP = 0x0205
    WM_USER = 0x0400
    WM_TRAY = WM_USER + 20

    NIM_ADD = 0x00000000
    NIM_DELETE = 0x00000002
    NIF_MESSAGE = 0x00000001
    NIF_ICON = 0x00000002
    NIF_TIP = 0x00000004

    TPM_RETURNCMD = 0x0100
    TPM_NONOTIFY = 0x0080
    TPM_RIGHTBUTTON = 0x0002
    MF_STRING = 0x0000
    MF_SEPARATOR = 0x0800
    IDI_APPLICATION = 32512

    CMD_SHOW = 1001
    CMD_OPEN_ANDROID = 1002
    CMD_TOGGLE_RUN = 1003
    CMD_EXIT = 1004

    def __init__(self, tooltip: str, on_command, is_running_fn) -> None:
        self.tooltip = tooltip
        self.on_command = on_command
        self.is_running_fn = is_running_fn
        self._hwnd = None
        self._hicon = None
        self._owns_icon = False
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._wndproc_ref = None
        self._class_name = f"PCDashboardTray_{os.getpid()}"
        self._hinstance = None
        self._active = False

    def start(self) -> bool:
        if os.name != "nt":
            return False
        if self._thread and self._thread.is_alive():
            return True
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="PCD-Tray")
        self._thread.start()
        self._ready.wait(timeout=2.0)
        return self._hwnd is not None

    def stop(self) -> None:
        if os.name != "nt":
            return
        hwnd = self._hwnd
        if hwnd:
            try:
                user32 = ctypes.windll.user32
                user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
                user32.PostMessageW(hwnd, self.WM_CLOSE, 0, 0)
            except Exception:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None
        self._hwnd = None

    def _create_monochrome_icon(self):
        """Build a crisp 16x16 white-on-black gauge/dashboard HICON in memory."""
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        size = 16

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        class ICONINFO(ctypes.Structure):
            _fields_ = [
                ("fIcon", wintypes.BOOL),
                ("xHotspot", wintypes.DWORD),
                ("yHotspot", wintypes.DWORD),
                ("hbmMask", wintypes.HBITMAP),
                ("hbmColor", wintypes.HBITMAP),
            ]

        pixels = (ctypes.c_uint32 * (size * size))()
        cx, cy = 7.5, 7.5
        for y in range(size):
            for x in range(size):
                dx, dy = x - cx, y - cy
                dist = (dx * dx + dy * dy) ** 0.5
                if abs(x - cx) > 6.8 or abs(y - cy) > 6.8:
                    pixels[y * size + x] = 0x00000000
                elif 4.0 <= dist <= 5.6:
                    pixels[y * size + x] = 0xFFFFFFFF if not (dx < -0.5 and dy > 0.5) else 0xFF4A4A4A
                elif dist <= 1.7:
                    pixels[y * size + x] = 0xFFFFFFFF
                else:
                    pixels[y * size + x] = 0xFF0A0A0A

        bih = BITMAPINFOHEADER()
        bih.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bih.biWidth = size
        bih.biHeight = -size
        bih.biPlanes = 1
        bih.biBitCount = 32
        bih.biCompression = 0

        bits_ptr = ctypes.c_void_p()
        gdi32.CreateDIBSection.restype = wintypes.HBITMAP
        gdi32.CreateDIBSection.argtypes = [
            wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
        ]
        gdi32.CreateBitmap.argtypes = [
            ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
        ]
        gdi32.CreateBitmap.restype = wintypes.HBITMAP
        gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
        gdi32.DeleteObject.restype = wintypes.BOOL

        hbm_color = gdi32.CreateDIBSection(None, ctypes.byref(bih), 0, ctypes.byref(bits_ptr), None, 0)
        if not hbm_color or not bits_ptr:
            return None
        ctypes.memmove(bits_ptr, pixels, ctypes.sizeof(pixels))

        mask_data = (ctypes.c_ubyte * (size * 2))()
        hbm_mask = gdi32.CreateBitmap(size, size, 1, 1, mask_data)
        if not hbm_mask:
            gdi32.DeleteObject(hbm_color)
            return None

        info = ICONINFO()
        info.fIcon = True
        info.xHotspot = 0
        info.yHotspot = 0
        info.hbmMask = hbm_mask
        info.hbmColor = hbm_color

        user32.CreateIconIndirect.restype = wintypes.HICON
        user32.CreateIconIndirect.argtypes = [ctypes.POINTER(ICONINFO)]
        hicon = user32.CreateIconIndirect(ctypes.byref(info))

        gdi32.DeleteObject(hbm_color)
        gdi32.DeleteObject(hbm_mask)
        return hicon

    def _run(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        shell32 = ctypes.windll.shell32

        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

        class WNDCLASSEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.UINT),
                ("style", wintypes.UINT),
                ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE),
                ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR),
                ("hIconSm", wintypes.HICON),
            ]

        class NOTIFYICONDATAW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("hWnd", wintypes.HWND),
                ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT),
                ("uCallbackMessage", wintypes.UINT),
                ("hIcon", wintypes.HICON),
                ("szTip", wintypes.WCHAR * 128),
            ]

        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = LRESULT
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]
        user32.CreatePopupMenu.restype = wintypes.HMENU
        user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
        user32.TrackPopupMenu.argtypes = [
            wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, wintypes.HWND, wintypes.LPVOID,
        ]
        user32.TrackPopupMenu.restype = wintypes.BOOL
        user32.DestroyMenu.argtypes = [wintypes.HMENU]
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        user32.DestroyIcon.argtypes = [wintypes.HICON]
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
        user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
        user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
        user32.LoadIconW.restype = wintypes.HICON
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
        shell32.Shell_NotifyIconW.restype = wintypes.BOOL

        def show_menu(hwnd) -> None:
            menu = user32.CreatePopupMenu()
            if not menu:
                return
            try:
                user32.AppendMenuW(menu, self.MF_STRING, self.CMD_SHOW, "Open PC Dashboard")
                user32.AppendMenuW(menu, self.MF_STRING, self.CMD_OPEN_ANDROID, "Open Android Dashboard")
                user32.AppendMenuW(menu, self.MF_SEPARATOR, 0, None)
                toggle_text = "Stop Monitoring" if self.is_running_fn() else "Start Monitoring"
                user32.AppendMenuW(menu, self.MF_STRING, self.CMD_TOGGLE_RUN, toggle_text)
                user32.AppendMenuW(menu, self.MF_SEPARATOR, 0, None)
                user32.AppendMenuW(menu, self.MF_STRING, self.CMD_EXIT, "Exit")

                pt = wintypes.POINT()
                user32.GetCursorPos(ctypes.byref(pt))
                user32.SetForegroundWindow(hwnd)
                cmd = user32.TrackPopupMenu(
                    menu,
                    self.TPM_RETURNCMD | self.TPM_NONOTIFY | self.TPM_RIGHTBUTTON,
                    pt.x, pt.y, 0, hwnd, None,
                )
                if cmd == self.CMD_SHOW:
                    self.on_command("show")
                elif cmd == self.CMD_OPEN_ANDROID:
                    self.on_command("open_android")
                elif cmd == self.CMD_TOGGLE_RUN:
                    self.on_command("toggle_run")
                elif cmd == self.CMD_EXIT:
                    self.on_command("exit")
            finally:
                user32.DestroyMenu(menu)

        def wndproc(hwnd, msg, wparam, lparam):
            if msg == self.WM_TRAY:
                ev = lparam & 0xFFFF
                if ev in (self.WM_LBUTTONUP, self.WM_LBUTTONDBLCLK):
                    self.on_command("show")
                elif ev == self.WM_RBUTTONUP:
                    show_menu(hwnd)
                return 0
            if msg == self.WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            if msg == self.WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc_ref = WNDPROC(wndproc)
        self._hinstance = kernel32.GetModuleHandleW(None)

        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = self._hinstance
        wc.lpszClassName = self._class_name
        user32.RegisterClassExW(ctypes.byref(wc))

        hwnd = user32.CreateWindowExW(
            0, self._class_name, "PCDashboardTrayWindow", 0,
            0, 0, 0, 0, None, None, self._hinstance, None,
        )
        if not hwnd:
            self._ready.set()
            return

        self._hwnd = hwnd
        self._hicon = self._create_monochrome_icon()
        if self._hicon:
            self._owns_icon = True
        else:
            self._hicon = user32.LoadIconW(None, ctypes.cast(self.IDI_APPLICATION, wintypes.LPCWSTR))

        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = self.NIF_MESSAGE | self.NIF_ICON | self.NIF_TIP
        nid.uCallbackMessage = self.WM_TRAY
        nid.hIcon = self._hicon
        nid.szTip = self.tooltip[:127]

        self._active = bool(shell32.Shell_NotifyIconW(self.NIM_ADD, ctypes.byref(nid)))
        self._ready.set()

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if self._active:
            shell32.Shell_NotifyIconW(self.NIM_DELETE, ctypes.byref(nid))
            self._active = False
        if self._owns_icon and self._hicon:
            user32.DestroyIcon(self._hicon)
            self._hicon = None
        user32.UnregisterClassW(self._class_name, self._hinstance)


class DashboardApp:
    def __init__(self, root: tk.Tk, autostart_launch: bool = False):
        self.root = root
        self.root.title("PC Dashboard")
        self.root.geometry("680x530")
        self.root.minsize(620, 490)
        self.events: queue.Queue[tuple[str, str]] = queue.Queue()

        self.themes = load_themes()
        self.settings = load_settings(self.themes)
        self.installed = is_installed_build()
        self.startup_enabled = get_startup_task_enabled() if self.installed else False

        self.adb = ROOT / "platform-tools" / "adb.exe"
        self.monitor_script = ROOT / "monitor-v6.ps1"
        self.viewer_apk = ROOT / "PCDashboardViewer.apk"
        self.viewer_apk_legacy = ROOT / "PCDashboardViewer-Android4.4-5.apk"
        self.viewer_apk_modern = ROOT / "PCDashboardViewer-Android6plus.apk"
        self.viewer_package = "com.pcdashboard.viewer.legacy"
        self.html_file = ROOT / "index.html"

        self.monitor_proc: subprocess.Popen | None = None
        self.lhm_proc: subprocess.Popen | None = None
        self.owns_lhm = False
        self.log_handle = None
        self.running = False
        self.starting = False
        self._auto_start_pending = self.settings["auto_start_monitoring"]
        self._hidden_to_tray = False
        self._exiting = False
        self._drawer_open = False
        self._current_page = "dashboard"
        self._pill_active = False

        # Dynamic status tracking (persists across theme rebuilds)
        self.status_vars = {
            "lhm": tk.StringVar(value="Not started"),
            "adb": tk.StringVar(value="Checking..."),
            "monitor": tk.StringVar(value="Stopped"),
            "android": tk.StringVar(value="Not opened"),
        }
        self.dot_states = {
            "lhm": "idle",
            "adb": "working",
            "monitor": "idle",
            "android": "idle",
        }
        self.pill_text = "IDLE"
        self.message_var = tk.StringVar(
            value="Connect your Android device with USB debugging enabled."
        )
        self.devices_list: list[str] = []
        self.selected_device = ""

        # Tkinter control vars for settings/themes
        self.sync_themes_var = tk.BooleanVar(value=self.settings["sync_themes"])
        self.auto_monitor_var = tk.BooleanVar(value=self.settings["auto_start_monitoring"])
        self.min_on_autostart_var = tk.BooleanVar(value=self.settings["start_minimized_on_autostart"])
        self.show_spotify_var = tk.BooleanVar(value=self.settings["show_spotify"])
        self.startup_var = tk.BooleanVar(value=self.startup_enabled)
        self.interval_var = tk.StringVar(value=f'{self.settings["refresh_seconds"]}s')
        self.temp_unit_var = tk.StringVar(value="\u00b0F" if self.settings["temp_unit"] == "F" else "\u00b0C")

        self.tray = WindowsTrayIcon(
            TRAY_TOOLTIP,
            on_command=lambda cmd: self.post("tray", cmd),
            is_running_fn=lambda: self.running or self.starting,
        )
        self._tray_available = self.tray.start()

        # Persist initial settings so monitor-v6.ps1 always has a consistent file if needed.
        if not SETTINGS_FILE.is_file():
            try:
                save_settings(self.settings)
            except Exception:
                pass

        self._render_shell()
        self.root.bind("<Unmap>", self._on_unmap)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh_devices()
        self.root.after(150, self._process_events)
        self.root.after(5000, self._scheduled_device_refresh)

        if autostart_launch and self.settings["start_minimized_on_autostart"] and self._tray_available:
            self.root.after(200, self.hide_to_tray)

    def _pc_theme(self) -> dict:
        key = self.settings["android_theme"] if self.settings["sync_themes"] else self.settings["pc_theme"]
        return self.themes.get(key, self.themes.get("monochrome", FALLBACK_THEMES["monochrome"]))

    def _render_shell(self) -> None:
        """Build (or rebuild on theme switch) the full themed UI while preserving state."""
        t = self._pc_theme()
        for child in self.root.winfo_children():
            child.destroy()

        self.root.configure(bg=t["bg"])

        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "PC.TCombobox",
            fieldbackground=t["card_alt"],
            background=t["ctrl_bg"],
            foreground=t["text"],
            bordercolor=t["border"],
            lightcolor=t["border"],
            darkcolor=t["border"],
            arrowcolor=t["text"],
            padding=4,
        )
        style.map(
            "PC.TCombobox",
            fieldbackground=[("readonly", t["card_alt"])],
            foreground=[("readonly", t["text"])],
            selectbackground=[("readonly", t["card_alt"])],
            selectforeground=[("readonly", t["text"])],
        )

        # Top header bar with burger menu button
        header = tk.Frame(self.root, bg=t["bg"])
        header.pack(fill="x", padx=20, pady=(16, 10))

        self.menu_btn = tk.Button(
            header, text="\u2630", command=self._toggle_drawer,
            bg=t["card_alt"], fg=t["text"], activebackground=t["ctrl_active_bg"],
            activeforeground=t["accent"], relief="flat", bd=0,
            highlightbackground=t["border"], highlightthickness=1,
            font=("Segoe UI", 13, "bold"), width=3, pady=2, cursor="hand2",
        )
        self.menu_btn.pack(side="left", padx=(0, 12))

        title_block = tk.Frame(header, bg=t["bg"])
        title_block.pack(side="left")
        tk.Label(
            title_block, text="PC DASHBOARD", bg=t["bg"], fg=t["text"],
            font=("Segoe UI", 17, "bold"),
        ).pack(anchor="w")
        tk.Label(
            title_block, text="USB-ONLY PC + ANDROID MONITOR", bg=t["bg"],
            fg=t["sub"], font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w")

        self.state_pill = tk.Label(
            header, text=self.pill_text,
            bg=t["accent"] if self._pill_active else t["card_alt"],
            fg=t["accent_text"] if self._pill_active else t["sub"],
            font=("Segoe UI", 8, "bold"), padx=12, pady=5,
            highlightbackground=t["border"], highlightthickness=1,
        )
        self.state_pill.pack(side="right", pady=4)

        tk.Frame(self.root, bg=t["divider"], height=1).pack(fill="x", padx=20, pady=(0, 10))

        # Main content container
        self.body_frame = tk.Frame(self.root, bg=t["bg"])
        self.body_frame.pack(fill="both", expand=True, padx=20, pady=(0, 4))

        # Footer credit
        tk.Label(
            self.root, text="Developed by Auritra Bose  \u00b7  GitHub: Arbose25",
            bg=t["bg"], fg=t["muted"], font=("Segoe UI", 8),
        ).pack(side="bottom", pady=(0, 10))

        self.status_dots = {}
        self.device_combo = None
        self.start_button = None
        self.stop_button = None

        self._show_page(self._current_page, close_drawer=False)

        # Slide-out left burger menu drawer (placed above body when open)
        self.drawer = tk.Frame(
            self.root, bg=t["card"],
            highlightbackground=t["border"], highlightthickness=1,
        )
        tk.Label(
            self.drawer, text="MENU", bg=t["card"], fg=t["muted"],
            font=("Segoe UI", 8, "bold"), anchor="w",
        ).pack(fill="x", padx=16, pady=(14, 8))

        nav_items = [
            ("dashboard", "Dashboard"),
            ("themes", "Themes"),
            ("settings", "Settings"),
            ("about", "About"),
        ]
        for page_id, label in nav_items:
            active = page_id == self._current_page
            btn = tk.Button(
                self.drawer, text=label,
                command=lambda p=page_id: self._show_page(p, close_drawer=True),
                bg=t["ctrl_active_bg"] if active else t["card"],
                fg=t["accent"] if active else t["text"],
                activebackground=t["ctrl_active_bg"], activeforeground=t["accent"],
                relief="flat", bd=0, anchor="w",
                font=("Segoe UI", 10, "bold" if active else "normal"),
                padx=16, pady=9, cursor="hand2",
            )
            btn.pack(fill="x", padx=6, pady=2)

        if self._drawer_open:
            self.drawer.place(x=20, y=66, width=185, height=225)
            self.drawer.lift()

    def _toggle_drawer(self) -> None:
        self._drawer_open = not self._drawer_open
        if self._drawer_open:
            self.drawer.place(x=20, y=66, width=185, height=225)
            self.drawer.lift()
        else:
            self.drawer.place_forget()

    def _show_page(self, page_id: str, close_drawer: bool = True) -> None:
        self._current_page = page_id
        if close_drawer:
            self._drawer_open = False
            if hasattr(self, "drawer"):
                self.drawer.place_forget()
        for child in self.body_frame.winfo_children():
            child.destroy()

        t = self._pc_theme()
        if page_id == "dashboard":
            self._build_dashboard_page(t)
        elif page_id == "themes":
            self._build_themes_page(t)
        elif page_id == "settings":
            self._build_settings_page(t)
        elif page_id == "about":
            self._build_about_page(t)

    def _build_dashboard_page(self, t: dict) -> None:
        # Status card
        panel = tk.Frame(
            self.body_frame, bg=t["card"],
            highlightbackground=t["border"], highlightthickness=1,
        )
        panel.pack(fill="x", pady=(4, 14))

        rows = [
            ("HARDWARE MONITOR", "lhm"),
            ("ANDROID / ADB", "adb"),
            ("PC MONITORING", "monitor"),
            ("ANDROID DASHBOARD", "android"),
        ]
        self.status_dots = {}
        for idx, (label, key) in enumerate(rows):
            if idx > 0:
                tk.Frame(panel, bg=t["divider"], height=1).pack(fill="x", padx=16)
            row = tk.Frame(panel, bg=t["card"])
            row.pack(fill="x", padx=16, pady=10)
            dot = tk.Label(row, text="\u25cf", bg=t["card"], font=("Segoe UI", 9))
            dot.pack(side="left", padx=(0, 10))
            self.status_dots[key] = dot
            self._apply_dot_color(key, self.dot_states.get(key, "idle"), t)
            tk.Label(
                row, text=label, bg=t["card"], fg=t["sub"],
                font=("Segoe UI", 9, "bold"), width=22, anchor="w",
            ).pack(side="left")
            tk.Label(
                row, textvariable=self.status_vars[key], bg=t["card"], fg=t["text"],
                font=("Segoe UI", 10), anchor="w",
            ).pack(side="left", fill="x", expand=True)

        # Device selector card
        device_card = tk.Frame(
            self.body_frame, bg=t["card"],
            highlightbackground=t["border"], highlightthickness=1,
        )
        device_card.pack(fill="x", pady=(0, 16))
        device_row = tk.Frame(device_card, bg=t["card"])
        device_row.pack(fill="x", padx=16, pady=11)
        tk.Label(
            device_row, text="ANDROID DEVICE", bg=t["card"], fg=t["sub"],
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left")
        self.device_combo = ttk.Combobox(
            device_row, state="readonly", style="PC.TCombobox",
            font=("Segoe UI", 9), values=self.devices_list,
        )
        if self.selected_device and self.selected_device in self.devices_list:
            self.device_combo.set(self.selected_device)
        elif self.devices_list:
            self.device_combo.set(self.devices_list[0])
        self.device_combo.bind("<<ComboboxSelected>>", self._on_device_selected)
        self.device_combo.pack(side="left", fill="x", expand=True, padx=14)
        tk.Button(
            device_row, text="Refresh", command=self.refresh_devices,
            bg=t["ctrl_bg"], fg=t["text"], activebackground=t["ctrl_active_bg"],
            activeforeground=t["accent"], relief="flat", bd=0,
            highlightbackground=t["border"], highlightthickness=1,
            font=("Segoe UI", 9), padx=14, pady=5, cursor="hand2",
        ).pack(side="right")

        # Primary Start/Stop buttons
        buttons = tk.Frame(self.body_frame, bg=t["bg"])
        buttons.pack(fill="x", pady=(0, 12))
        self.start_button = tk.Button(
            buttons, text="START ALL", command=self.start_all,
            bg=t["accent"], fg=t["accent_text"],
            activebackground=t["gauge"], activeforeground=t["accent_text"],
            disabledforeground=t["muted"],
            relief="flat", bd=0, font=("Segoe UI", 10, "bold"),
            padx=24, pady=11, cursor="hand2",
            state="disabled" if (self.running or self.starting) else "normal",
        )
        self.start_button.pack(side="left", expand=True, fill="x", padx=(0, 6))

        self.stop_button = tk.Button(
            buttons, text="STOP", command=self.stop_all,
            bg=t["ctrl_bg"], fg=t["text"],
            activebackground=t["ctrl_active_bg"], activeforeground=t["accent"],
            disabledforeground=t["muted"],
            highlightbackground=t["border"], highlightthickness=1,
            relief="flat", bd=0, font=("Segoe UI", 10, "bold"),
            padx=24, pady=11, cursor="hand2",
            state="normal" if self.running else "disabled",
        )
        self.stop_button.pack(side="left", expand=True, fill="x", padx=(6, 0))

        # Utility row (NO Hide to Tray button — minimize handles it automatically)
        bottom = tk.Frame(self.body_frame, bg=t["bg"])
        bottom.pack(fill="x", pady=(0, 12))
        tk.Button(
            bottom, text="Open Android Dashboard", command=self.open_android_dashboard,
            bg=t["card_alt"], fg=t["text"], activebackground=t["ctrl_active_bg"],
            activeforeground=t["accent"], relief="flat", bd=0,
            highlightbackground=t["border"], highlightthickness=1,
            font=("Segoe UI", 9), padx=14, pady=7, cursor="hand2",
        ).pack(side="left")

        tk.Button(
            bottom, text="Open Log", command=self.open_log,
            bg=t["card_alt"], fg=t["sub"], activebackground=t["ctrl_active_bg"],
            activeforeground=t["text"], relief="flat", bd=0,
            highlightbackground=t["border"], highlightthickness=1,
            font=("Segoe UI", 9), padx=14, pady=7, cursor="hand2",
        ).pack(side="right")

        tk.Label(
            self.body_frame, textvariable=self.message_var, bg=t["bg"], fg=t["sub"],
            font=("Segoe UI", 9), wraplength=600,
        ).pack(pady=(6, 0))

    def _build_themes_page(self, t: dict) -> None:
        top = tk.Frame(self.body_frame, bg=t["bg"])
        top.pack(fill="x", pady=(2, 8))
        tk.Label(
            top, text="THEMES", bg=t["bg"], fg=t["text"],
            font=("Segoe UI", 13, "bold"),
        ).pack(side="left")
        tk.Label(
            top, text="Changes apply instantly on PC & Android", bg=t["bg"],
            fg=t["sub"], font=("Segoe UI", 9),
        ).pack(side="right", pady=3)

        # Sync toggle + optional independent PC theme picker
        ctrl_bar = tk.Frame(
            self.body_frame, bg=t["card"],
            highlightbackground=t["border"], highlightthickness=1,
        )
        ctrl_bar.pack(fill="x", pady=(0, 10))
        inner_bar = tk.Frame(ctrl_bar, bg=t["card"])
        inner_bar.pack(fill="x", padx=14, pady=8)

        tk.Checkbutton(
            inner_bar, text="Sync PC app theme with Android dashboard",
            variable=self.sync_themes_var, command=self._on_sync_themes_toggle,
            bg=t["card"], fg=t["text"], selectcolor=t["card_alt"],
            activebackground=t["card"], activeforeground=t["text"],
            font=("Segoe UI", 9), cursor="hand2",
        ).pack(side="left")

        if not self.settings["sync_themes"]:
            pc_wrap = tk.Frame(inner_bar, bg=t["card"])
            pc_wrap.pack(side="right")
            tk.Label(pc_wrap, text="PC Theme:", bg=t["card"], fg=t["sub"], font=("Segoe UI", 9)).pack(side="left", padx=(0, 6))
            key_by_name = {v["name"]: k for k, v in self.themes.items()}
            pc_combo = ttk.Combobox(
                pc_wrap, state="readonly", style="PC.TCombobox",
                values=list(key_by_name.keys()), width=18,
            )
            pc_combo.set(self.themes.get(self.settings["pc_theme"], {}).get("name", "Monochrome"))

            def on_pc_theme(_e):
                chosen = key_by_name.get(pc_combo.get())
                if chosen:
                    self.settings["pc_theme"] = chosen
                    save_settings(self.settings)
                    self._render_shell()

            pc_combo.bind("<<ComboboxSelected>>", on_pc_theme)
            pc_combo.pack(side="left")

        # 2-column grid of all 8 themes
        grid = tk.Frame(self.body_frame, bg=t["bg"])
        grid.pack(fill="both", expand=True)
        grid.columnconfigure(0, weight=1, uniform="tcol")
        grid.columnconfigure(1, weight=1, uniform="tcol")

        active_android = self.settings["android_theme"]
        for idx, (key, info) in enumerate(self.themes.items()):
            r, c = divmod(idx, 2)
            selected = key == active_android
            card = tk.Frame(
                grid, bg=t["card"],
                highlightbackground=t["accent"] if selected else t["border"],
                highlightthickness=2 if selected else 1,
                cursor="hand2",
            )
            card.grid(row=r, column=c, sticky="nsew", padx=(0 if c == 0 else 5, 5 if c == 0 else 0), pady=4)

            row = tk.Frame(card, bg=t["card"], cursor="hand2")
            row.pack(fill="x", padx=12, pady=10)

            swatch = tk.Frame(row, bg=info["bg"], width=36, height=36,
                              highlightbackground=info["border"], highlightthickness=1)
            swatch.pack(side="left", padx=(0, 10))
            swatch.pack_propagate(False)
            dot_color = info["gauge"]
            tk.Frame(swatch, bg=dot_color, width=14, height=14).place(relx=0.5, rely=0.5, anchor="center")

            meta = tk.Frame(row, bg=t["card"], cursor="hand2")
            meta.pack(side="left", fill="x", expand=True)
            title_lbl = tk.Label(
                meta, text=info["name"], bg=t["card"], fg=t["text"],
                font=("Segoe UI", 10, "bold"), anchor="w", cursor="hand2",
            )
            title_lbl.pack(fill="x")
            desc_lbl = tk.Label(
                meta, text=info["description"], bg=t["card"], fg=t["sub"],
                font=("Segoe UI", 8), anchor="w", wraplength=215, justify="left", cursor="hand2",
            )
            desc_lbl.pack(fill="x")

            badge = tk.Label(
                row, text="ACTIVE" if selected else "", bg=t["card"], fg=t["accent"],
                font=("Segoe UI", 7, "bold"),
            )
            badge.pack(side="right", padx=(4, 0))

            for widget in (card, row, swatch, meta, title_lbl, desc_lbl, badge):
                widget.bind("<Button-1>", lambda _e, k=key: self._select_android_theme(k))

    def _build_settings_page(self, t: dict) -> None:
        tk.Label(
            self.body_frame, text="SETTINGS", bg=t["bg"], fg=t["text"],
            font=("Segoe UI", 13, "bold"), anchor="w",
        ).pack(fill="x", pady=(2, 10))

        card = tk.Frame(
            self.body_frame, bg=t["card"],
            highlightbackground=t["border"], highlightthickness=1,
        )
        card.pack(fill="x", pady=(0, 12))

        def add_divider():
            tk.Frame(card, bg=t["divider"], height=1).pack(fill="x", padx=14)

        # Start with Windows (installed version only)
        row_su = tk.Frame(card, bg=t["card"])
        row_su.pack(fill="x", padx=14, pady=9)
        su_text = tk.Frame(row_su, bg=t["card"])
        su_text.pack(side="left", fill="x", expand=True)
        tk.Label(su_text, text="Start with Windows", bg=t["card"], fg=t["text"],
                 font=("Segoe UI", 9, "bold"), anchor="w").pack(fill="x")
        su_hint = (
            "Uses Windows Task Scheduler for seamless launch at sign-in"
            if self.installed
            else "Available in the installed version only (portable build)"
        )
        tk.Label(su_text, text=su_hint, bg=t["card"], fg=t["sub"],
                 font=("Segoe UI", 8), anchor="w").pack(fill="x")
        su_chk = tk.Checkbutton(
            row_su, variable=self.startup_var, command=self._on_startup_toggle,
            bg=t["card"], fg=t["text"], selectcolor=t["card_alt"],
            activebackground=t["card"], activeforeground=t["text"],
            state="normal" if self.installed else "disabled", cursor="hand2",
        )
        su_chk.pack(side="right")

        add_divider()

        def add_toggle(title: str, subtitle: str, var: tk.BooleanVar, cmd):
            r = tk.Frame(card, bg=t["card"])
            r.pack(fill="x", padx=14, pady=8)
            tx = tk.Frame(r, bg=t["card"])
            tx.pack(side="left", fill="x", expand=True)
            tk.Label(tx, text=title, bg=t["card"], fg=t["text"],
                     font=("Segoe UI", 9, "bold"), anchor="w").pack(fill="x")
            tk.Label(tx, text=subtitle, bg=t["card"], fg=t["sub"],
                     font=("Segoe UI", 8), anchor="w").pack(fill="x")
            tk.Checkbutton(
                r, variable=var, command=cmd,
                bg=t["card"], fg=t["text"], selectcolor=t["card_alt"],
                activebackground=t["card"], activeforeground=t["text"],
                cursor="hand2",
            ).pack(side="right")

        add_toggle(
            "Auto-start monitoring on open",
            "Automatically launches monitoring when a USB device is detected",
            self.auto_monitor_var, self._save_ui_settings,
        )
        add_divider()
        add_toggle(
            "Start minimized to tray on Windows startup",
            "Starts quietly in the system tray when launched at logon",
            self.min_on_autostart_var, self._save_ui_settings,
        )
        add_divider()
        add_toggle(
            "Show Spotify Now Playing",
            "Hide the music bar to give hardware metric cards more room",
            self.show_spotify_var, self._save_ui_settings,
        )
        add_divider()

        # Refresh interval + temperature unit row
        row_opts = tk.Frame(card, bg=t["card"])
        row_opts.pack(fill="x", padx=14, pady=10)

        tk.Label(row_opts, text="Refresh interval", bg=t["card"], fg=t["text"],
                 font=("Segoe UI", 9, "bold")).pack(side="left")
        iv_combo = ttk.Combobox(
            row_opts, state="readonly", style="PC.TCombobox",
            values=["2s", "3s", "5s", "10s"], width=6, textvariable=self.interval_var,
        )
        iv_combo.bind("<<ComboboxSelected>>", lambda _e: self._save_ui_settings())
        iv_combo.pack(side="left", padx=(10, 28))

        tk.Label(row_opts, text="Temperature unit", bg=t["card"], fg=t["text"],
                 font=("Segoe UI", 9, "bold")).pack(side="left")
        unit_combo = ttk.Combobox(
            row_opts, state="readonly", style="PC.TCombobox",
            values=["\u00b0C", "\u00b0F"], width=5, textvariable=self.temp_unit_var,
        )
        unit_combo.bind("<<ComboboxSelected>>", lambda _e: self._save_ui_settings())
        unit_combo.pack(side="left", padx=(10, 0))

        # Quick utility actions
        actions = tk.Frame(self.body_frame, bg=t["bg"])
        actions.pack(fill="x", pady=(2, 6))
        tk.Button(
            actions, text="Open App Folder", command=self._open_app_folder,
            bg=t["card_alt"], fg=t["text"], activebackground=t["ctrl_active_bg"],
            activeforeground=t["accent"], relief="flat", bd=0,
            highlightbackground=t["border"], highlightthickness=1,
            font=("Segoe UI", 9), padx=14, pady=7, cursor="hand2",
        ).pack(side="left")
        tk.Button(
            actions, text="Reset Settings to Default", command=self._reset_settings,
            bg=t["card_alt"], fg=t["sub"], activebackground=t["ctrl_active_bg"],
            activeforeground=t["text"], relief="flat", bd=0,
            highlightbackground=t["border"], highlightthickness=1,
            font=("Segoe UI", 9), padx=14, pady=7, cursor="hand2",
        ).pack(side="right")

        tk.Label(
            self.body_frame, textvariable=self.message_var, bg=t["bg"], fg=t["sub"],
            font=("Segoe UI", 8), wraplength=600,
        ).pack(pady=(6, 0))

    def _build_about_page(self, t: dict) -> None:
        tk.Label(
            self.body_frame, text="ABOUT", bg=t["bg"], fg=t["text"],
            font=("Segoe UI", 13, "bold"), anchor="w",
        ).pack(fill="x", pady=(2, 10))

        card = tk.Frame(
            self.body_frame, bg=t["card"],
            highlightbackground=t["border"], highlightthickness=1,
        )
        card.pack(fill="x")

        inner = tk.Frame(card, bg=t["card"])
        inner.pack(fill="x", padx=20, pady=20)

        tk.Label(
            inner, text="PC DASHBOARD", bg=t["card"], fg=t["text"],
            font=("Segoe UI", 18, "bold"), anchor="w",
        ).pack(fill="x")

        build_kind = "Installed Edition" if self.installed else "Portable Edition"
        tk.Label(
            inner, text=f"Version {APP_VERSION}  \u00b7  {build_kind}  \u00b7  USB-Only",
            bg=t["card"], fg=t["sub"], font=("Segoe UI", 9), anchor="w",
        ).pack(fill="x", pady=(2, 12))

        tk.Label(
            inner,
            text=(
                "A lightweight Windows PC hardware monitor designed to turn an Android "
                "phone or tablet (including Android 4.4+) into a dedicated external display "
                "over USB ADB only \u2014 no Wi-Fi, Bluetooth, or LAN required.\n\n"
                "Features dynamic CPU/GPU detection, LibreHardwareMonitor sensor snapshots, "
                "native WinRT Spotify Now Playing with interactive playback controls, "
                "switchable PC and Android themes, and minimal CPU/SSD overhead."
            ),
            bg=t["card"], fg=t["text"], font=("Segoe UI", 9),
            justify="left", anchor="w", wraplength=580,
        ).pack(fill="x", pady=(0, 14))

        tk.Frame(inner, bg=t["divider"], height=1).pack(fill="x", pady=(0, 12))

        tk.Label(
            inner, text="GITHUB REPOSITORY", bg=t["card"], fg=t["muted"],
            font=("Segoe UI", 8, "bold"), anchor="w",
        ).pack(fill="x")
        link = tk.Label(
            inner, text=REPO_URL, bg=t["card"], fg=t["accent"],
            font=("Segoe UI", 9, "underline"), anchor="w", cursor="hand2",
        )
        link.pack(fill="x", pady=(2, 10))
        link.bind("<Button-1>", lambda _e: webbrowser.open(REPO_URL))

        tk.Label(
            inner, text="Developed by Auritra Bose  \u00b7  GitHub: Arbose25",
            bg=t["card"], fg=t["sub"], font=("Segoe UI", 9), anchor="w",
        ).pack(fill="x")

    # ------------------------------------------------------------------
    # SETTINGS & THEME HANDLERS
    # ------------------------------------------------------------------

    def _select_android_theme(self, key: str) -> None:
        if key not in self.themes:
            return
        self.settings["android_theme"] = key
        if self.settings["sync_themes"]:
            self.settings["pc_theme"] = key
        save_settings(self.settings)
        self.message_var.set(f'Theme applied: {self.themes[key]["name"]}.')
        self._render_shell()

    def _on_sync_themes_toggle(self) -> None:
        sync = bool(self.sync_themes_var.get())
        self.settings["sync_themes"] = sync
        if sync:
            self.settings["pc_theme"] = self.settings["android_theme"]
        save_settings(self.settings)
        self._render_shell()

    def _save_ui_settings(self) -> None:
        self.settings["auto_start_monitoring"] = bool(self.auto_monitor_var.get())
        self.settings["start_minimized_on_autostart"] = bool(self.min_on_autostart_var.get())
        self.settings["show_spotify"] = bool(self.show_spotify_var.get())
        raw_iv = self.interval_var.get().rstrip("s")
        try:
            self.settings["refresh_seconds"] = max(2, min(30, int(raw_iv)))
        except ValueError:
            self.settings["refresh_seconds"] = 5
        self.settings["temp_unit"] = "F" if "F" in self.temp_unit_var.get() else "C"
        save_settings(self.settings)
        self.message_var.set("Settings saved and applied.")

    def _on_startup_toggle(self) -> None:
        if not self.installed:
            self.startup_var.set(False)
            return
        desired = bool(self.startup_var.get())
        ok, msg = set_startup_task_enabled(desired)
        if not ok:
            self.startup_var.set(not desired)
            messagebox.showerror("PC Dashboard", msg)
        else:
            self.startup_enabled = desired
            self.message_var.set(msg)

    def _reset_settings(self) -> None:
        self.settings = dict(DEFAULT_SETTINGS)
        self.sync_themes_var.set(self.settings["sync_themes"])
        self.auto_monitor_var.set(self.settings["auto_start_monitoring"])
        self.min_on_autostart_var.set(self.settings["start_minimized_on_autostart"])
        self.show_spotify_var.set(self.settings["show_spotify"])
        self.interval_var.set(f'{self.settings["refresh_seconds"]}s')
        self.temp_unit_var.set("\u00b0C")
        save_settings(self.settings)
        self.message_var.set("Settings reset to defaults.")
        self._render_shell()

    def _open_app_folder(self) -> None:
        try:
            os.startfile(ROOT)
        except Exception as exc:
            messagebox.showerror("PC Dashboard", str(exc))

    def _on_device_selected(self, _e=None) -> None:
        if self.device_combo is not None:
            self.selected_device = self.device_combo.get().strip()

    # ------------------------------------------------------------------
    # STATUS HELPERS & TRAY
    # ------------------------------------------------------------------

    def _apply_dot_color(self, key: str, state: str, t: dict) -> None:
        dot = self.status_dots.get(key)
        if not dot:
            return
        colors = {
            "active": t["accent"],
            "working": t["sub"],
            "idle": t["muted"],
            "warn": t["sub"],
        }
        dot.configure(fg=colors.get(state, t["muted"]))

    def _set_dot(self, key: str, state: str) -> None:
        self.dot_states[key] = state
        self._apply_dot_color(key, state, self._pc_theme())

    def _set_pill(self, text: str, active: bool = False) -> None:
        self.pill_text = text
        self._pill_active = active
        if hasattr(self, "state_pill") and self.state_pill.winfo_exists():
            t = self._pc_theme()
            self.state_pill.configure(
                text=text,
                bg=t["accent"] if active else t["card_alt"],
                fg=t["accent_text"] if active else t["sub"],
            )

    def _on_unmap(self, event) -> None:
        if self._exiting or not self._tray_available:
            return
        if event.widget is self.root and self.root.state() == "iconic" and not self._hidden_to_tray:
            self.root.after(10, self.hide_to_tray)

    def hide_to_tray(self) -> None:
        if not self._tray_available:
            self.root.iconify()
            return
        self._hidden_to_tray = True
        self.root.withdraw()

    def restore_from_tray(self) -> None:
        self._hidden_to_tray = False
        self.root.deiconify()
        self.root.state("normal")
        self.root.lift()
        try:
            self.root.focus_force()
        except Exception:
            pass

    def post(self, kind: str, message: str) -> None:
        self.events.put((kind, message))

    def _process_events(self) -> None:
        try:
            while True:
                kind, message = self.events.get_nowait()
                if kind == "status":
                    key, value = message.split("|", 1)
                    if key in self.status_vars:
                        self.status_vars[key].set(value)
                        low = value.lower()
                        if any(w in low for w in ("running", "connected", "ready", "opened")):
                            self._set_dot(key, "active")
                        elif any(w in low for w in ("starting", "checking", "opening")):
                            self._set_dot(key, "working")
                        else:
                            self._set_dot(key, "idle")
                elif kind == "message":
                    self.message_var.set(message)
                elif kind == "error":
                    self.starting = False
                    if self.start_button and self.start_button.winfo_exists():
                        self.start_button.configure(state="normal")
                    self._set_pill("ERROR", active=False)
                    self._set_dot("monitor", "idle")
                    messagebox.showerror("PC Dashboard", message)
                elif kind == "started":
                    self.starting = False
                    self.running = True
                    if self.start_button and self.start_button.winfo_exists():
                        self.start_button.configure(state="disabled")
                    if self.stop_button and self.stop_button.winfo_exists():
                        self.stop_button.configure(state="normal")
                    self.status_vars["monitor"].set("Running")
                    self.status_vars["android"].set("Dashboard opened")
                    self._set_dot("monitor", "active")
                    self._set_dot("android", "active")
                    self._set_pill("RUNNING", active=True)
                    self.message_var.set("PC monitoring and Android dashboard are running.")
                elif kind == "tray":
                    if message == "show":
                        self.restore_from_tray()
                    elif message == "open_android":
                        self.open_android_dashboard()
                    elif message == "toggle_run":
                        if self.running or self.starting:
                            self.stop_all()
                        else:
                            self.restore_from_tray()
                            self.start_all()
                    elif message == "exit":
                        self.close(confirm=False)
        except queue.Empty:
            pass

        if self.running and self.monitor_proc and self.monitor_proc.poll() is not None:
            self.running = False
            self.status_vars["monitor"].set("Stopped")
            self._set_dot("monitor", "idle")
            self._set_pill("IDLE", active=False)
            if self.stop_button and self.stop_button.winfo_exists():
                self.stop_button.configure(state="disabled")
            if self.start_button and self.start_button.winfo_exists():
                self.start_button.configure(state="normal")
            self.post("message", "The monitoring script stopped. Check monitor.log for details.")
        self.root.after(250, self._process_events)

    # ------------------------------------------------------------------
    # ADB, LHM, AND MONITORING LIFECYCLE
    # ------------------------------------------------------------------

    def refresh_devices(self) -> None:
        if not self.adb.is_file():
            self.status_vars["adb"].set("ADB files missing")
            self._set_dot("adb", "idle")
            self.devices_list = []
            if self.device_combo and self.device_combo.winfo_exists():
                self.device_combo["values"] = []
            self.message_var.set("ADB platform-tools were not found in the application folder.")
            return
        try:
            run_capture([str(self.adb), "start-server"])
            result = run_capture([str(self.adb), "devices"])
            devices = []
            unauthorized = False
            for line in result.stdout.splitlines()[1:]:
                parts = line.strip().split()
                if len(parts) >= 2 and parts[1] == "device":
                    devices.append(parts[0])
                elif len(parts) >= 2 and parts[1] == "unauthorized":
                    unauthorized = True
            self.devices_list = devices
            if self.device_combo and self.device_combo.winfo_exists():
                self.device_combo["values"] = devices
            if devices:
                chosen = self.selected_device if self.selected_device in devices else devices[0]
                self.selected_device = chosen
                if self.device_combo and self.device_combo.winfo_exists():
                    self.device_combo.set(chosen)
                self.status_vars["adb"].set(f"{len(devices)} device(s) ready")
                self._set_dot("adb", "active")
                if not self.running and not self.starting:
                    self._set_pill("READY", active=False)
                self.message_var.set(
                    "Device detected. Monitoring starts automatically."
                    if self.settings["auto_start_monitoring"]
                    else "Device ready. Click START ALL to begin monitoring."
                )
                if self._auto_start_pending:
                    self._auto_start_pending = False
                    self.root.after(800, self.start_all)
            elif unauthorized:
                self.status_vars["adb"].set("USB authorization required")
                self._set_dot("adb", "warn")
                self.message_var.set("Unlock the Android device and accept the USB debugging authorization prompt.")
            else:
                self.status_vars["adb"].set("No device connected")
                self._set_dot("adb", "idle")
        except Exception as exc:
            self.status_vars["adb"].set("ADB error")
            self._set_dot("adb", "idle")
            self.message_var.set(str(exc))

    def _scheduled_device_refresh(self) -> None:
        if not self.running and not self.starting:
            self.refresh_devices()
        self.root.after(5000, self._scheduled_device_refresh)

    def _server_ready(self) -> bool:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{LHM_PORT}/data.json", timeout=2) as response:
                return response.status == 200
        except Exception:
            return False

    def _start_hardware_monitor(self) -> None:
        if self._server_ready():
            self.post("status", "lhm|Already running (port 8085)")
            return

        try:
            existing = run_capture(
                ["tasklist", "/FI", "IMAGENAME eq LibreHardwareMonitor.exe", "/FO", "CSV", "/NH"]
            )
            if "LibreHardwareMonitor.exe" in existing.stdout:
                raise RuntimeError(
                    "LibreHardwareMonitor is already open, but its local sensor server is not responding. "
                    "Close the existing LibreHardwareMonitor window/tray process, then press START ALL again."
                )
        except FileNotFoundError:
            pass

        exe = find_lhm_exe()
        if not exe:
            raise RuntimeError(
                "LibreHardwareMonitor.exe was not found. Keep the LibreHardwareMonitor folder beside PCDashboard.exe."
            )
        configure_lhm(exe)

        self.lhm_proc = subprocess.Popen(
            [str(exe)], cwd=str(exe.parent),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self.owns_lhm = True
        self.post("status", "lhm|Starting LibreHardwareMonitor...")

        deadline = time.time() + 40
        while time.time() < deadline:
            if self.lhm_proc.poll() is not None:
                raise RuntimeError("LibreHardwareMonitor closed before its HTTP sensor server became ready.")
            if self._server_ready():
                self.post("status", "lhm|Running (port 8085)")
                return
            time.sleep(1)
        raise RuntimeError(
            "LibreHardwareMonitor started, but its web server did not respond on port 8085. "
            "Check whether another program is using that port or whether Windows blocked the app."
        )

    def start_all(self) -> None:
        if self.running or self.starting:
            return
        if self.device_combo and self.device_combo.winfo_exists():
            self.selected_device = self.device_combo.get().strip() or self.selected_device
        device = self.selected_device.strip()
        if not device:
            messagebox.showwarning("PC Dashboard", "Connect and authorize an Android device first, then press Refresh.")
            return
        missing = [str(p) for p in (self.monitor_script, self.adb) if not p.is_file()]
        if missing:
            messagebox.showerror("PC Dashboard", "Required files are missing:\n" + "\n".join(missing))
            return
        self.starting = True
        if self.start_button and self.start_button.winfo_exists():
            self.start_button.configure(state="disabled")
        self._set_pill("STARTING", active=False)
        self.message_var.set("Starting hardware monitor and Android dashboard...")
        threading.Thread(target=self._start_worker, args=(device,), daemon=True).start()

    def _start_worker(self, device: str) -> None:
        try:
            self._start_hardware_monitor()
            self.post("status", "adb|Checking Android device...")
            state = run_capture([str(self.adb), "-s", device, "get-state"])
            if state.returncode != 0 or state.stdout.strip() != "device":
                raise RuntimeError("The selected Android device is not authorized or is disconnected.")

            sdk_result = run_capture([
                str(self.adb), "-s", device, "shell", "getprop", "ro.build.version.sdk"
            ], timeout=15)
            try:
                android_api = int(sdk_result.stdout.strip())
            except (ValueError, AttributeError):
                android_api = 19
            if android_api >= 23:
                selected_viewer = self.viewer_apk_modern
                self.viewer_package = "com.pcdashboard.viewer.modern"
            else:
                selected_viewer = self.viewer_apk_legacy
                self.viewer_package = "com.pcdashboard.viewer.legacy"
            if not selected_viewer.is_file():
                selected_viewer = self.viewer_apk

            env = os.environ.copy()
            env["PCDASHBOARD_ROOT"] = str(ROOT)
            env["PCDASHBOARD_ADB"] = str(self.adb)
            env["PCDASHBOARD_DEVICE"] = device

            powershell = shutil.which("powershell.exe")
            if not powershell:
                powershell = str(
                    Path(os.environ.get("SystemRoot", r"C:\Windows"))
                    / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
                )
            if not Path(powershell).is_file():
                raise RuntimeError("Windows PowerShell 5.1 could not be found.")

            log_path = ROOT / "monitor.log"
            try:
                if log_path.exists() and log_path.stat().st_size > 512 * 1024:
                    log_path.write_text("", encoding="utf-8")
            except OSError:
                pass
            self.log_handle = open(log_path, "a", encoding="utf-8", errors="replace")
            before = self.html_file.stat().st_mtime if self.html_file.exists() else 0
            self.monitor_proc = subprocess.Popen(
                [
                    powershell, "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass",
                    "-File", str(self.monitor_script),
                ],
                cwd=str(ROOT), env=env, stdout=self.log_handle,
                stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self.post("status", "monitor|Starting monitoring loop...")

            deadline = time.time() + 25
            while time.time() < deadline:
                if self.monitor_proc.poll() is not None:
                    raise RuntimeError("The monitoring script exited. Open monitor.log for details.")
                if self.html_file.exists() and self.html_file.stat().st_mtime > before:
                    break
                time.sleep(0.5)
            else:
                raise RuntimeError("The dashboard HTML was not generated within 25 seconds. Check monitor.log.")

            push = run_capture([
                str(self.adb), "-s", device, "push",
                str(self.html_file), TABLET_INDEX,
            ], timeout=20)
            if push.returncode != 0:
                raise RuntimeError("Could not transfer index.html to the Android device:\n" + push.stderr)
            self.post("status", "adb|Connected: " + device)
            if not selected_viewer.is_file():
                raise RuntimeError("The Android viewer APK is missing from the application folder.")
            install = run_capture([
                str(self.adb), "-s", device, "install", "-r", str(selected_viewer)
            ], timeout=90)
            install_output = (install.stdout + "\n" + install.stderr).lower()
            if install.returncode != 0 and (
                "inconsistent certificates" in install_output
                or "signatures do not match" in install_output
                or "update incompatible" in install_output
            ):
                run_capture([
                    str(self.adb), "-s", device, "uninstall", self.viewer_package
                ], timeout=30)
                install = run_capture([
                    str(self.adb), "-s", device, "install", str(selected_viewer)
                ], timeout=90)

            if install.returncode != 0 or "success" not in (install.stdout + install.stderr).lower():
                raise RuntimeError(
                    "Could not install the Android USB viewer APK.\n"
                    + install.stdout + "\n" + install.stderr
                )

            opened = run_capture([
                str(self.adb), "-s", device, "shell", "am", "start",
                "-n", self.viewer_package + "/com.pcdashboard.viewer.MainActivity",
            ], timeout=20)
            if opened.returncode != 0 or "error" in (opened.stdout + opened.stderr).lower():
                raise RuntimeError(
                    "Dashboard was transferred, but the Android viewer could not start.\n"
                    + opened.stdout + "\n" + opened.stderr
                )
            self.post("status", "android|Opening Android dashboard...")
            self.post("started", "ok")
        except Exception as exc:
            self.post("error", str(exc))
            self.stop_processes()

    def open_android_dashboard(self) -> None:
        device = self.selected_device.strip()
        if self.device_combo and self.device_combo.winfo_exists():
            device = self.device_combo.get().strip() or device
        if not device:
            messagebox.showinfo("PC Dashboard", "No Android device selected.")
            return
        try:
            if not self.running:
                sdk_result = run_capture([
                    str(self.adb), "-s", device, "shell", "getprop", "ro.build.version.sdk"
                ], timeout=10)
                try:
                    android_api = int(sdk_result.stdout.strip())
                except (ValueError, AttributeError):
                    android_api = 19
                self.viewer_package = (
                    "com.pcdashboard.viewer.modern"
                    if android_api >= 23
                    else "com.pcdashboard.viewer.legacy"
                )
            result = run_capture([
                str(self.adb), "-s", device, "shell", "am", "start",
                "-n", self.viewer_package + "/com.pcdashboard.viewer.MainActivity",
            ], timeout=20)
            if result.returncode != 0:
                messagebox.showerror("PC Dashboard", result.stderr or result.stdout)
        except Exception as exc:
            messagebox.showerror("PC Dashboard", str(exc))

    def open_log(self) -> None:
        path = ROOT / "monitor.log"
        if not path.exists():
            path.write_text("PC Dashboard log will appear here.\n", encoding="utf-8")
        os.startfile(path)

    def stop_processes(self) -> None:
        if self.monitor_proc and self.monitor_proc.poll() is None:
            if os.name == "nt":
                try:
                    run_capture(["taskkill", "/T", "/F", "/PID", str(self.monitor_proc.pid)], timeout=8)
                except Exception:
                    self.monitor_proc.terminate()
            else:
                self.monitor_proc.terminate()
            try:
                self.monitor_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.monitor_proc.kill()
        self.monitor_proc = None

        if self.log_handle:
            try:
                self.log_handle.close()
            except Exception:
                pass
            self.log_handle = None

        if self.owns_lhm and self.lhm_proc and self.lhm_proc.poll() is None:
            self.lhm_proc.terminate()
            try:
                self.lhm_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.lhm_proc.kill()
        self.lhm_proc = None
        self.owns_lhm = False

    def stop_all(self) -> None:
        self.stop_processes()
        self.running = False
        self.starting = False
        if self.start_button and self.start_button.winfo_exists():
            self.start_button.configure(state="normal")
        if self.stop_button and self.stop_button.winfo_exists():
            self.stop_button.configure(state="disabled")
        self.status_vars["monitor"].set("Stopped")
        self.status_vars["android"].set("Stopped")
        self.status_vars["lhm"].set("Stopped")
        self._set_dot("monitor", "idle")
        self._set_dot("android", "idle")
        self._set_dot("lhm", "idle")
        self._set_pill("IDLE", active=False)
        self.message_var.set("PC Dashboard stopped.")

    def close(self, confirm: bool = True) -> None:
        if confirm and (self.running or self.starting):
            if not messagebox.askyesno("PC Dashboard", "Stop monitoring and exit?"):
                return
        self._exiting = True
        self.tray.stop()
        self.stop_processes()
        self.root.destroy()


def acquire_single_instance() -> bool:
    if os.name != "nt":
        return True
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_mutex = kernel32.CreateMutexW
    create_mutex.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    create_mutex.restype = ctypes.c_void_p
    handle = create_mutex(None, True, "Local\\PCDashboardLauncher")
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:
        return False
    global _INSTANCE_MUTEX
    _INSTANCE_MUTEX = handle
    return True


def main() -> None:
    if not acquire_single_instance():
        temp = tk.Tk()
        temp.withdraw()
        messagebox.showinfo("PC Dashboard", "PC Dashboard is already running.")
        temp.destroy()
        return
    autostart_launch = "--autostart" in sys.argv[1:]
    root = tk.Tk()
    DashboardApp(root, autostart_launch=autostart_launch)
    root.mainloop()


if __name__ == "__main__":
    main()
