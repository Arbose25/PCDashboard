from __future__ import annotations

import ctypes
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from ctypes import wintypes
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk


APP_NAME = "PC Dashboard"
LHM_PORT = 8085
TABLET_FOLDER = "/sdcard/PCDashboard"
TABLET_INDEX = TABLET_FOLDER + "/index.html"

# Palette matching the Android monochrome dashboard
BG_APP = "#050505"
BG_CARD = "#0E0E0E"
BG_CARD_ALT = "#141414"
BORDER_SUBTLE = "#262626"
BORDER_STRONG = "#383838"
FG_PRIMARY = "#F5F5F5"
FG_SECONDARY = "#9A9A9A"
FG_MUTED = "#6E6E6E"
ACCENT_WHITE = "#FFFFFF"
BTN_DARK = "#1A1A1A"
BTN_DARK_HOVER = "#2A2A2A"
BTN_PRIMARY_HOVER = "#DCDCDC"


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


ROOT = app_dir()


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
    NIM_MODIFY = 0x00000001
    NIM_DELETE = 0x00000002
    NIF_MESSAGE = 0x00000001
    NIF_ICON = 0x00000002
    NIF_TIP = 0x00000004

    TPM_RETURNCMD = 0x0100
    TPM_NONOTIFY = 0x0080
    TPM_RIGHTBUTTON = 0x0002
    MF_STRING = 0x0000
    MF_GRAYED = 0x0001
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
                ctypes.windll.user32.PostMessageW(hwnd, self.WM_CLOSE, 0, 0)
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
        # 32-bit BGRA pixels (top-down via negative height)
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
                # Rounded dark badge with bright white circular gauge ring
                if abs(x - cx) > 6.8 or abs(y - cy) > 6.8:
                    pixels[y * size + x] = 0x00000000
                elif 4.0 <= dist <= 5.6:
                    # Bright ring arc on top/right/bottom, muted grey on lower-left
                    if not (dx < -0.5 and dy > 0.5):
                        pixels[y * size + x] = 0xFFFFFFFF
                    else:
                        pixels[y * size + x] = 0xFF4A4A4A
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

        # 1-bit mask bitmap (all zero = opaque for pixels with alpha channel)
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


def bind_hover(widget: tk.Button, normal_bg: str, hover_bg: str) -> None:
    def on_enter(_e):
        if str(widget["state"]) != "disabled":
            widget.configure(bg=hover_bg)

    def on_leave(_e):
        widget.configure(bg=normal_bg)

    widget.bind("<Enter>", on_enter)
    widget.bind("<Leave>", on_leave)


class DashboardApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("PC Dashboard")
        self.root.geometry("620x480")
        self.root.minsize(560, 450)
        self.root.configure(bg=BG_APP)
        self.events: queue.Queue[tuple[str, str]] = queue.Queue()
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
        self._auto_start_pending = True
        self._hidden_to_tray = False
        self._exiting = False

        self.tray = WindowsTrayIcon(
            "PC Dashboard — USB Monitor",
            on_command=lambda cmd: self.post("tray", cmd),
            is_running_fn=lambda: self.running or self.starting,
        )
        self._tray_available = self.tray.start()

        self._build_ui()
        self.root.bind("<Unmap>", self._on_unmap)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh_devices()
        self.root.after(150, self._process_events)
        self.root.after(5000, self._scheduled_device_refresh)

    def _build_ui(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "PC.TCombobox",
            fieldbackground=BG_CARD_ALT,
            background=BTN_DARK,
            foreground=FG_PRIMARY,
            bordercolor=BORDER_STRONG,
            lightcolor=BORDER_STRONG,
            darkcolor=BORDER_STRONG,
            arrowcolor=FG_PRIMARY,
            padding=5,
        )
        style.map(
            "PC.TCombobox",
            fieldbackground=[("readonly", BG_CARD_ALT)],
            foreground=[("readonly", FG_PRIMARY)],
            selectbackground=[("readonly", BG_CARD_ALT)],
            selectforeground=[("readonly", FG_PRIMARY)],
        )

        # Header
        header = tk.Frame(self.root, bg=BG_APP)
        header.pack(fill="x", padx=26, pady=(22, 16))

        title_block = tk.Frame(header, bg=BG_APP)
        title_block.pack(side="left")
        tk.Label(
            title_block, text="PC DASHBOARD", bg=BG_APP, fg=FG_PRIMARY,
            font=("Segoe UI", 20, "bold"),
        ).pack(anchor="w")
        tk.Label(
            title_block, text="USB-ONLY PC + ANDROID MONITOR", bg=BG_APP,
            fg=FG_SECONDARY, font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w", pady=(1, 0))

        self.state_pill = tk.Label(
            header, text="IDLE", bg=BG_CARD_ALT, fg=FG_SECONDARY,
            font=("Segoe UI", 8, "bold"), padx=12, pady=5,
            highlightbackground=BORDER_STRONG, highlightthickness=1,
        )
        self.state_pill.pack(side="right", pady=6)

        # Status Panel Card
        panel = tk.Frame(
            self.root, bg=BG_CARD,
            highlightbackground=BORDER_SUBTLE, highlightthickness=1,
        )
        panel.pack(fill="x", padx=26, pady=(0, 14))

        self.status_vars = {
            "lhm": tk.StringVar(value="Not started"),
            "adb": tk.StringVar(value="Checking..."),
            "monitor": tk.StringVar(value="Stopped"),
            "android": tk.StringVar(value="Not opened"),
        }
        self.status_dots: dict[str, tk.Label] = {}

        rows = [
            ("HARDWARE MONITOR", "lhm"),
            ("ANDROID / ADB", "adb"),
            ("PC MONITORING", "monitor"),
            ("ANDROID DASHBOARD", "android"),
        ]
        for index, (label, key) in enumerate(rows):
            if index > 0:
                tk.Frame(panel, bg="#1C1C1C", height=1).pack(fill="x", padx=16)
            row = tk.Frame(panel, bg=BG_CARD)
            row.pack(fill="x", padx=16, pady=10)
            dot = tk.Label(
                row, text="\u25cf", bg=BG_CARD, fg="#4A4A4A",
                font=("Segoe UI", 9),
            )
            dot.pack(side="left", padx=(0, 10))
            self.status_dots[key] = dot
            tk.Label(
                row, text=label, bg=BG_CARD, fg=FG_SECONDARY,
                font=("Segoe UI", 9, "bold"), width=22, anchor="w",
            ).pack(side="left")
            tk.Label(
                row, textvariable=self.status_vars[key], bg=BG_CARD, fg=FG_PRIMARY,
                font=("Segoe UI", 10), anchor="w",
            ).pack(side="left", fill="x", expand=True)

        # Device Selector Card
        device_card = tk.Frame(
            self.root, bg=BG_CARD,
            highlightbackground=BORDER_SUBTLE, highlightthickness=1,
        )
        device_card.pack(fill="x", padx=26, pady=(0, 16))
        device_row = tk.Frame(device_card, bg=BG_CARD)
        device_row.pack(fill="x", padx=16, pady=11)
        tk.Label(
            device_row, text="ANDROID DEVICE", bg=BG_CARD, fg=FG_SECONDARY,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left")
        self.device_combo = ttk.Combobox(
            device_row, state="readonly", style="PC.TCombobox",
            font=("Segoe UI", 9),
        )
        self.device_combo.pack(side="left", fill="x", expand=True, padx=14)
        self.refresh_button = tk.Button(
            device_row, text="Refresh", command=self.refresh_devices,
            bg=BTN_DARK, fg=FG_PRIMARY, activebackground=BTN_DARK_HOVER,
            activeforeground=ACCENT_WHITE, relief="flat", bd=0,
            font=("Segoe UI", 9), padx=14, pady=5, cursor="hand2",
        )
        self.refresh_button.pack(side="right")
        bind_hover(self.refresh_button, BTN_DARK, BTN_DARK_HOVER)

        # Primary Actions
        buttons = tk.Frame(self.root, bg=BG_APP)
        buttons.pack(fill="x", padx=26, pady=(0, 12))
        self.start_button = tk.Button(
            buttons, text="START ALL", command=self.start_all,
            bg=ACCENT_WHITE, fg=BG_APP, activebackground=BTN_PRIMARY_HOVER,
            activeforeground=BG_APP, disabledforeground="#777777",
            relief="flat", bd=0, font=("Segoe UI", 10, "bold"),
            padx=24, pady=11, cursor="hand2",
        )
        self.start_button.pack(side="left", expand=True, fill="x", padx=(0, 6))
        bind_hover(self.start_button, ACCENT_WHITE, BTN_PRIMARY_HOVER)

        self.stop_button = tk.Button(
            buttons, text="STOP", command=self.stop_all, state="disabled",
            bg=BTN_DARK, fg=FG_PRIMARY, activebackground=BTN_DARK_HOVER,
            activeforeground=ACCENT_WHITE, disabledforeground="#555555",
            relief="flat", bd=0, font=("Segoe UI", 10, "bold"),
            padx=24, pady=11, cursor="hand2",
        )
        self.stop_button.pack(side="left", expand=True, fill="x", padx=(6, 0))
        bind_hover(self.stop_button, BTN_DARK, BTN_DARK_HOVER)

        # Utility Actions
        bottom = tk.Frame(self.root, bg=BG_APP)
        bottom.pack(fill="x", padx=26, pady=(0, 10))
        self.open_android_button = tk.Button(
            bottom, text="Open Android Dashboard", command=self.open_android_dashboard,
            bg=BG_CARD_ALT, fg=FG_PRIMARY, activebackground=BTN_DARK_HOVER,
            activeforeground=ACCENT_WHITE, relief="flat", bd=0,
            highlightbackground=BORDER_SUBTLE, highlightthickness=1,
            font=("Segoe UI", 9), padx=14, pady=7, cursor="hand2",
        )
        self.open_android_button.pack(side="left")
        bind_hover(self.open_android_button, BG_CARD_ALT, BTN_DARK_HOVER)

        self.tray_button = tk.Button(
            bottom, text="Hide to Tray", command=self.hide_to_tray,
            bg=BG_CARD_ALT, fg=FG_SECONDARY, activebackground=BTN_DARK_HOVER,
            activeforeground=ACCENT_WHITE, relief="flat", bd=0,
            highlightbackground=BORDER_SUBTLE, highlightthickness=1,
            font=("Segoe UI", 9), padx=12, pady=7, cursor="hand2",
        )
        self.tray_button.pack(side="right", padx=(8, 0))
        bind_hover(self.tray_button, BG_CARD_ALT, BTN_DARK_HOVER)

        self.log_button = tk.Button(
            bottom, text="Open Log", command=self.open_log,
            bg=BG_CARD_ALT, fg=FG_SECONDARY, activebackground=BTN_DARK_HOVER,
            activeforeground=ACCENT_WHITE, relief="flat", bd=0,
            highlightbackground=BORDER_SUBTLE, highlightthickness=1,
            font=("Segoe UI", 9), padx=12, pady=7, cursor="hand2",
        )
        self.log_button.pack(side="right")
        bind_hover(self.log_button, BG_CARD_ALT, BTN_DARK_HOVER)

        # Status message + credit footer
        self.message_var = tk.StringVar(
            value="Connect your Android device with USB debugging enabled."
        )
        tk.Label(
            self.root, textvariable=self.message_var, bg=BG_APP, fg=FG_SECONDARY,
            font=("Segoe UI", 9), wraplength=560,
        ).pack(padx=26, pady=(6, 4))

        tk.Label(
            self.root, text="Developed by Auritra Bose  \u00b7  GitHub: Arbose25",
            bg=BG_APP, fg=FG_MUTED, font=("Segoe UI", 8),
        ).pack(side="bottom", pady=(0, 12))

    def _set_dot(self, key: str, state: str) -> None:
        dot = self.status_dots.get(key)
        if not dot:
            return
        colors = {
            "active": "#FFFFFF",
            "working": "#B0B0B0",
            "idle": "#4A4A4A",
            "warn": "#7A7A7A",
        }
        dot.configure(fg=colors.get(state, "#4A4A4A"))

    def _set_pill(self, text: str, active: bool = False) -> None:
        self.state_pill.configure(
            text=text,
            bg=ACCENT_WHITE if active else BG_CARD_ALT,
            fg=BG_APP if active else FG_SECONDARY,
        )

    def _on_unmap(self, event) -> None:
        if self._exiting or not self._tray_available:
            return
        if event.widget is self.root and self.root.state() == "iconic" and not self._hidden_to_tray:
            # Wait one tick so Windows finishes processing the minimize transition cleanly.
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
                    self.start_button.configure(state="normal")
                    self._set_pill("ERROR", active=False)
                    self._set_dot("monitor", "idle")
                    messagebox.showerror("PC Dashboard", message)
                elif kind == "started":
                    self.starting = False
                    self.running = True
                    self.start_button.configure(state="disabled")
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
            self.stop_button.configure(state="disabled")
            self.start_button.configure(state="normal")
            self.post("message", "The monitoring script stopped. Check monitor.log for details.")
        self.root.after(250, self._process_events)

    def refresh_devices(self) -> None:
        if not self.adb.is_file():
            self.status_vars["adb"].set("ADB files missing")
            self._set_dot("adb", "idle")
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
            self.device_combo["values"] = devices
            if devices:
                current = self.device_combo.get()
                self.device_combo.set(current if current in devices else devices[0])
                self.status_vars["adb"].set(f"{len(devices)} device(s) ready")
                self._set_dot("adb", "active")
                if not self.running and not self.starting:
                    self._set_pill("READY", active=False)
                self.message_var.set("Device detected. Monitoring starts automatically, or click START ALL.")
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
        device = self.device_combo.get().strip()
        if not device:
            messagebox.showwarning("PC Dashboard", "Connect and authorize an Android device first, then press Refresh.")
            return
        missing = [str(p) for p in (self.monitor_script, self.adb) if not p.is_file()]
        if missing:
            messagebox.showerror("PC Dashboard", "Required files are missing:\n" + "\n".join(missing))
            return
        self.starting = True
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
        device = self.device_combo.get().strip()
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
        self.start_button.configure(state="normal")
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
    root = tk.Tk()
    DashboardApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
