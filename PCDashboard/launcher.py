from __future__ import annotations

import atexit
import ctypes
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from ctypes import wintypes
from pathlib import Path
import tkinter as tk
from tkinter import colorchooser, messagebox, ttk


APP_NAME = "PcDashboard"
APP_SUBTITLE = "System Monitoring Companion"
APP_VERSION = "1.0.1"
REPO_URL = "https://github.com/Arbose25/PCDashboard"
RELEASES_URL = REPO_URL + "/releases"
TRAY_TOOLTIP = "PcDashboard \u2014 System Monitor"
STARTUP_TASK_NAME = "PCDashboardAutoStart"
REFRESH_EVENT_NAME = "Local\\PCDashboardRefresh"
LHM_PORT = 8085

DEFAULT_SETTINGS = {
    "android_theme": "monochrome",
    "pc_theme": "monochrome",
    "sync_themes": True,
    "refresh_seconds": 5,
    "temp_unit": "C",
    "show_spotify": True,
    "auto_start_monitoring": True,
    "minimize_to_tray": False,
    "start_minimized_on_autostart": False,
    "baobao_enabled": True,
    "usage_warm_pct": 60,
    "usage_hot_pct": 85,
    "temp_warm_c": 65,
    "temp_hot_c": 80,
    "temp_normal_color": "#FFFFFF",
    "temp_warm_color": "#FFB000",
    "temp_hot_color": "#FF3B4E",
    "known_devices": [],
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
ASSETS_DIR = ROOT / "assets"
ICON_ICO = ASSETS_DIR / "pcdashboard.ico"
THEMES_FILE = ROOT / "themes.json"
SETTINGS_FILE = ROOT / "settings.json"
INSTALLED_MARKER = ROOT / ".installed"

# Release any directory handle held by the launcher's own working directory
# so the app folder can always be deleted cleanly once closed.
try:
    os.chdir(tempfile.gettempdir())
except Exception:
    pass


def is_installed_build() -> bool:
    return INSTALLED_MARKER.is_file()


def _hex_to_rgb(hx: str) -> tuple[int, int, int]:
    h = hx.lstrip("#")
    if len(h) != 6:
        return (128, 128, 128)
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except ValueError:
        return (128, 128, 128)


def _hex_to_colorref(hx: str) -> int:
    r, g, b = _hex_to_rgb(hx)
    return r | (g << 8) | (b << 16)


def _blend_hex(c1: str, c2: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    r1, g1, b1 = _hex_to_rgb(c1)
    r2, g2, b2 = _hex_to_rgb(c2)
    r = int(r1 + (r2 - r1) * t)
    g = int(g1 + (g2 - g1) * t)
    b = int(b1 + (b2 - b1) * t)
    return f"#{r:02x}{g:02x}{b:02x}"


def _is_light_hex(hx: str) -> bool:
    r, g, b = _hex_to_rgb(hx)
    return (0.299 * r + 0.587 * g + 0.114 * b) > 155


def _round_rect_points(x1: float, y1: float, x2: float, y2: float, r: float) -> list[float]:
    r = max(1.0, min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    return [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]


def _draw_rounded_rect(canvas: tk.Canvas, x1, y1, x2, y2, r, **kwargs):
    pts = _round_rect_points(x1, y1, x2, y2, r)
    return canvas.create_polygon(pts, smooth=True, splinesteps=8, **kwargs)


def _draw_pill(canvas: tk.Canvas, x1, y1, x2, y2, fill: str, outline: str = "", width: int = 1):
    """Draw a seamless pill shape without internal rectangle/oval seams."""
    h = y2 - y1
    r = h / 2.0
    if outline:
        canvas.create_oval(x1, y1, x1 + h, y2, fill=outline, outline="")
        canvas.create_oval(x2 - h, y1, x2, y2, fill=outline, outline="")
        canvas.create_rectangle(x1 + r, y1, x2 - r, y2, fill=outline, outline="")
        canvas.create_oval(x1 + width, y1 + width, x1 + h - width, y2 - width, fill=fill, outline="")
        canvas.create_oval(x2 - h + width, y1 + width, x2 - width, y2 - width, fill=fill, outline="")
        canvas.create_rectangle(x1 + r, y1 + width, x2 - r, y2 - width, fill=fill, outline="")
    else:
        canvas.create_oval(x1, y1, x1 + h, y2, fill=fill, outline="")
        canvas.create_oval(x2 - h, y1, x2, y2, fill=fill, outline="")
        canvas.create_rectangle(x1 + r, y1, x2 - r, y2, fill=fill, outline="")


def _is_valid_hex(val: str) -> bool:
    s = str(val)
    if len(s) != 7 or not s.startswith("#"):
        return False
    try:
        int(s[1:], 16)
        return True
    except ValueError:
        return False


def apply_dwm_titlebar_theme(root: tk.Tk, bg_hex: str, border_hex: str, text_hex: str) -> None:
    """Blend the native Windows 11 titlebar seamlessly with the active app theme."""
    if os.name != "nt":
        return
    try:
        root.update_idletasks()
        user32 = ctypes.windll.user32
        dwmapi = ctypes.windll.dwmapi
        user32.GetParent.argtypes = [wintypes.HWND]
        user32.GetParent.restype = wintypes.HWND
        dwmapi.DwmSetWindowAttribute.argtypes = [
            wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
        ]
        dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long

        hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
        is_dark = ctypes.c_int(0 if _is_light_hex(bg_hex) else 1)
        caption_col = ctypes.c_uint32(_hex_to_colorref(bg_hex))
        text_col = ctypes.c_uint32(_hex_to_colorref(text_hex))
        border_col = ctypes.c_uint32(_hex_to_colorref(border_hex))

        # DWMWA_USE_IMMERSIVE_DARK_MODE (20, fallback 19 for older Win10 builds)
        res = dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(is_dark), ctypes.sizeof(is_dark))
        if res != 0:
            dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(is_dark), ctypes.sizeof(is_dark))
        # Win11 attributes: BORDER_COLOR (34), CAPTION_COLOR (35), TEXT_COLOR (36)
        dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border_col), ctypes.sizeof(border_col))
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption_col), ctypes.sizeof(caption_col))
        dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text_col), ctypes.sizeof(text_col))
    except Exception:
        pass


def build_window_icon(root: tk.Tk) -> tk.PhotoImage | None:
    """Use the bundled multi-size Windows .ico for taskbar and titlebar; fallback to crisp gauge."""
    if os.name == "nt" and ICON_ICO.is_file():
        try:
            root.iconbitmap(default=str(ICON_ICO))
            return None
        except Exception:
            pass
    try:
        size = 32
        img = tk.PhotoImage(width=size, height=size)
        cx = cy = (size - 1) / 2.0
        rows = []
        for y in range(size):
            row_colors = []
            for x in range(size):
                dx, dy = x - cx, y - cy
                dist = (dx * dx + dy * dy) ** 0.5
                if abs(dx) > 13.5 or abs(dy) > 13.5:
                    row_colors.append("#000000")
                elif 8.4 <= dist <= 11.4:
                    row_colors.append("#FFFFFF" if not (dx < -1.0 and dy > 1.0) else "#3C3C3C")
                elif dist <= 3.1:
                    row_colors.append("#FFFFFF")
                else:
                    row_colors.append("#090909")
            rows.append("{" + " ".join(row_colors) + "}")
        img.put(" ".join(rows))
        root.iconphoto(True, img)
        return img
    except Exception:
        return None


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
    for bkey in (
        "sync_themes", "show_spotify", "auto_start_monitoring",
        "minimize_to_tray", "start_minimized_on_autostart", "baobao_enabled",
    ):
        settings[bkey] = bool(settings[bkey])
    try:
        settings["usage_warm_pct"] = max(10, min(90, int(settings["usage_warm_pct"])))
    except (ValueError, TypeError):
        settings["usage_warm_pct"] = 60
    try:
        settings["usage_hot_pct"] = max(settings["usage_warm_pct"] + 5, min(100, int(settings["usage_hot_pct"])))
    except (ValueError, TypeError):
        settings["usage_hot_pct"] = max(settings["usage_warm_pct"] + 5, 85)
    try:
        settings["temp_warm_c"] = max(35, min(90, int(settings["temp_warm_c"])))
    except (ValueError, TypeError):
        settings["temp_warm_c"] = 65
    try:
        settings["temp_hot_c"] = max(settings["temp_warm_c"] + 5, min(105, int(settings["temp_hot_c"])))
    except (ValueError, TypeError):
        settings["temp_hot_c"] = max(settings["temp_warm_c"] + 5, 80)
    for ckey, default in (
        ("temp_normal_color", "#FFFFFF"),
        ("temp_warm_color", "#FFB000"),
        ("temp_hot_color", "#FF3B4E"),
    ):
        if not _is_valid_hex(settings.get(ckey, "")):
            settings[ckey] = default
    raw_kd = settings.get("known_devices", [])
    settings["known_devices"] = [str(x) for x in raw_kd if isinstance(x, str) and x.strip()] if isinstance(raw_kd, list) else []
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
        kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.OpenEventW.restype = wintypes.HANDLE
        kernel32.SetEvent.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenEventW(0x0002, False, REFRESH_EVENT_NAME)
        if handle:
            kernel32.SetEvent(handle)
            kernel32.CloseHandle(handle)
    except Exception:
        pass


def run_capture(args: list[str], timeout: int = 8, cwd: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        args,
        cwd=cwd or os.environ.get("TEMP") or None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


_JOB_HANDLE = None


def _ensure_kill_job():
    """Create a Win32 Job Object that auto-kills child processes if PcDashboard exits or crashes."""
    global _JOB_HANDLE
    if os.name != "nt":
        return None
    if _JOB_HANDLE is not None:
        return _JOB_HANDLE
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel32.SetInformationJobObject.restype = wintypes.BOOL

        class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
            )]

        class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE (0x2000) | JOB_OBJECT_LIMIT_BREAKAWAY_OK (0x0800)
        info.BasicLimitInformation.LimitFlags = 0x2000 | 0x0800
        if not kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            kernel32.CloseHandle(job)
            return None
        _JOB_HANDLE = job
        return job
    except Exception:
        return None


def _assign_proc_to_job(proc: subprocess.Popen | None) -> None:
    if os.name != "nt" or proc is None:
        return
    job = _ensure_kill_job()
    if not job:
        return
    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.OpenProcess(0x0101, False, proc.pid)  # PROCESS_SET_QUOTA | PROCESS_TERMINATE
        if handle:
            try:
                kernel32.AssignProcessToJobObject(job, handle)
            finally:
                kernel32.CloseHandle(handle)
    except Exception:
        pass


def kill_processes_in_root() -> int:
    """Fast native Win32 sweep (zero PowerShell spawn) killing any exe inside ROOT except self."""
    if os.name != "nt":
        return 0
    killed = 0
    try:
        kernel32 = ctypes.windll.kernel32
        TH32CS_SNAPPROCESS = 0x00000002
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        PROCESS_TERMINATE = 0x0001

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t),
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", wintypes.LONG),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260),
            ]

        kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        kernel32.Process32FirstW.restype = wintypes.BOOL
        kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        kernel32.Process32NextW.restype = wintypes.BOOL
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel32.TerminateProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

        root_prefix = str(ROOT.resolve()).lower().rstrip("\\") + "\\"
        self_pid = os.getpid()

        snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or snap == wintypes.HANDLE(-1).value:
            return 0
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
            buf = ctypes.create_unicode_buffer(1024)
            while ok:
                pid = entry.th32ProcessID
                if pid and pid != self_pid:
                    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_TERMINATE, False, pid)
                    if h:
                        try:
                            size = wintypes.DWORD(len(buf))
                            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                                path_low = buf.value.lower()
                                if path_low.startswith(root_prefix):
                                    if kernel32.TerminateProcess(h, 1):
                                        killed += 1
                        finally:
                            kernel32.CloseHandle(h)
                ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            kernel32.CloseHandle(snap)
    except Exception:
        pass
    return killed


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
        return False, "Windows startup is available in the installed version only (Portable build not supported)."
    exe_path = Path(sys.executable).resolve() if getattr(sys, "frozen", False) else (ROOT / "PCDashboard.exe")
    if enable:
        tr = f'"{exe_path}" --autostart'
        res = run_capture(
            ["schtasks", "/Create", "/TN", STARTUP_TASK_NAME, "/TR", tr, "/SC", "ONLOGON", "/RL", "HIGHEST", "/F"],
            timeout=10,
        )
        if res.returncode != 0:
            return False, (res.stderr or res.stdout or "Failed to create startup task.").strip()
        return True, "PcDashboard will start automatically when Windows starts."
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


# ==============================================================================
# CUSTOM ROUNDED, SOFT-SHADOWED, ANIMATED WIDGETS
# ==============================================================================

class RoundedCard(tk.Canvas):
    """Rounded container card with subtle soft drop shadow."""

    def __init__(self, parent, bg_parent: str, fill: str, border: str, radius: int = 12, pad: int = 12, **kwargs):
        self._bg_parent = bg_parent
        self._fill = fill
        self._border = border
        self._radius = radius
        self._pad = pad
        self._shadow = _blend_hex(bg_parent, "#000000", 0.12 if _is_light_hex(bg_parent) else 0.72)
        super().__init__(parent, bg=bg_parent, highlightthickness=0, bd=0, **kwargs)
        self.inner = tk.Frame(self, bg=fill)
        self._win_id = self.create_window(pad, pad, anchor="nw", window=self.inner)
        self._last_size = (0, 0)
        self._last_req_h = 0
        self.inner.bind("<Configure>", self._sync_height)
        self.bind("<Configure>", self._redraw)

    def _sync_height(self, _e=None) -> None:
        req_h = self.inner.winfo_reqheight() + self._pad * 2 + 5
        if req_h != self._last_req_h:
            self._last_req_h = req_h
            self.configure(height=req_h)

    def _redraw(self, _e=None) -> None:
        w = max(40, self.winfo_width())
        h = max(30, self.winfo_height())
        if (w, h) == self._last_size:
            return
        self._last_size = (w, h)
        self.delete("bg")
        _draw_rounded_rect(self, 2, 4, w - 2, h - 1, self._radius, fill=self._shadow, outline="", tags="bg")
        _draw_rounded_rect(self, 1, 1, w - 3, h - 4, self._radius, fill=self._fill, outline=self._border, width=1, tags="bg")
        self.itemconfigure(self._win_id, width=max(10, w - 4 - self._pad * 2))
        self.coords(self._win_id, 1 + self._pad, 1 + self._pad)
        self.tag_lower("bg")


class RoundedButton(tk.Canvas):
    """Smooth rounded button with soft shadow and clear hover fill + border glow."""

    def __init__(
        self,
        parent,
        text: str,
        command,
        bg_parent: str,
        fill: str,
        hover_fill: str,
        fg: str,
        border: str = "",
        hover_border: str = "",
        radius: int = 10,
        height: int = 36,
        width: int | None = None,
        font=("Segoe UI", 9, "bold"),
        state: str = "normal",
        align: str = "center",
    ):
        self._text = text
        self._command = command
        self._bg_parent = bg_parent
        self._base_fill = fill
        self._hover_fill = hover_fill
        self._fg = fg
        self._border = border
        self._hover_border = hover_border or (
            _blend_hex(border, fg, 0.55) if border else ""
        )
        self._radius = radius
        self._btn_h = height
        self._font = font
        self._state = state
        self._align = align
        self._hover_t = 0.0
        self._anim_job = None
        self._pressed = False
        self._shadow = _blend_hex(bg_parent, "#000000", 0.16 if _is_light_hex(bg_parent) else 0.78)
        self._shadow_id = None
        self._face_id = None
        self._text_id = None
        self._last_geom = (0, 0, False)

        init_w = width if width else max(76, len(text) * 8 + 30)
        super().__init__(
            parent, width=init_w, height=height + 4,
            bg=bg_parent, highlightthickness=0, bd=0,
            cursor="hand2" if state == "normal" else "arrow",
        )
        self.bind("<Configure>", self._draw)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    def set_state(self, state: str) -> None:
        self._state = state
        self.configure(cursor="hand2" if state == "normal" else "arrow")
        if state != "normal":
            self._hover_t = 0.0
            self._pressed = False
        self._draw()

    def _animate_to(self, target: float) -> None:
        if self._anim_job is not None:
            try:
                self.after_cancel(self._anim_job)
            except Exception:
                pass
            self._anim_job = None

        def step():
            diff = target - self._hover_t
            if abs(diff) < 0.04:
                self._hover_t = target
                self._apply_colors()
                self._anim_job = None
                return
            self._hover_t += diff * 0.24
            self._apply_colors()
            self._anim_job = self.after(18, step)

        step()

    def _compute_colors(self) -> tuple[str, str, str]:
        if self._state == "disabled":
            fill = _blend_hex(self._bg_parent, self._base_fill, 0.30)
            fg = _blend_hex(self._bg_parent, self._fg, 0.42)
            outline = _blend_hex(self._bg_parent, self._border, 0.5) if self._border else ""
        else:
            fill = _blend_hex(self._base_fill, self._hover_fill, self._hover_t)
            fg = self._fg
            outline = (
                _blend_hex(self._border, self._hover_border, self._hover_t)
                if self._border
                else ""
            )
        return fill, fg, outline

    def _apply_colors(self) -> None:
        if self._face_id is None or self._text_id is None:
            self._draw()
            return
        fill, fg, outline = self._compute_colors()
        self.itemconfigure(self._face_id, fill=fill, outline=outline)
        self.itemconfigure(self._text_id, fill=fg)

    def _on_enter(self, _e) -> None:
        if self._state == "normal":
            self._animate_to(1.0)

    def _on_leave(self, _e) -> None:
        self._pressed = False
        self._animate_to(0.0)

    def _on_press(self, _e) -> None:
        if self._state == "normal":
            self._pressed = True
            self._draw()

    def _on_release(self, event) -> None:
        was_pressed = self._pressed
        self._pressed = False
        self._draw()
        if was_pressed and self._state == "normal":
            if 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height():
                if self._command:
                    self._command()

    def _draw(self, _e=None) -> None:
        w = max(24, self.winfo_width())
        h = max(24, self.winfo_height())
        dy = 1 if self._pressed else 0
        geom = (w, h, self._pressed and self._state == "normal")
        fill, fg, outline = self._compute_colors()
        if geom == self._last_geom and self._face_id is not None and self._text_id is not None:
            if self._shadow_id is not None:
                self.itemconfigure(
                    self._shadow_id,
                    state="normal" if (not self._pressed and self._state == "normal") else "hidden",
                )
            self.itemconfigure(self._face_id, fill=fill, outline=outline)
            self.itemconfigure(self._text_id, fill=fg)
            return

        self._last_geom = geom
        self.delete("all")
        self._shadow_id = _draw_rounded_rect(self, 2, 3, w - 2, h - 1, self._radius, fill=self._shadow, outline="")
        if self._pressed or self._state != "normal":
            self.itemconfigure(self._shadow_id, state="hidden")
        self._face_id = _draw_rounded_rect(
            self, 1, 1 + dy, w - 2, h - 3 + dy, self._radius,
            fill=fill, outline=outline, width=1 if outline else 0,
        )
        if self._align == "w":
            self._text_id = self.create_text(14, (h - 2) / 2 + dy, text=self._text, fill=fg, font=self._font, anchor="w")
        else:
            self._text_id = self.create_text(w / 2, (h - 2) / 2 + dy, text=self._text, fill=fg, font=self._font, anchor="center")


class ToggleSwitch(tk.Canvas):
    """Polished animated pill toggle switch with seamless border & hover halo."""

    def __init__(
        self,
        parent,
        initial: bool,
        command,
        bg_parent: str,
        off_color: str,
        on_color: str,
        border_off: str = "#3C3C3C",
        knob_off: str = "#C8C8C8",
        knob_on: str = "#000000",
        state: str = "normal",
    ):
        self._value = bool(initial)
        self._pos = 1.0 if self._value else 0.0
        self._command = command
        self._bg_parent = bg_parent
        self._off_color = off_color
        self._on_color = on_color
        self._border_off = border_off
        self._knob_off = knob_off
        self._knob_on = knob_on
        self._state = state
        self._hovered = False
        self._anim_job = None

        super().__init__(
            parent, width=48, height=26, bg=bg_parent,
            highlightthickness=0, bd=0,
            cursor="hand2" if state == "normal" else "arrow",
        )
        self.bind("<Button-1>", self._toggle)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self._draw()

    def get(self) -> bool:
        return self._value

    def set(self, value: bool, animate: bool = True) -> None:
        self._value = bool(value)
        if animate:
            self._animate()
        else:
            self._pos = 1.0 if self._value else 0.0
            self._draw()

    def _on_enter(self, _e) -> None:
        if self._state == "normal":
            self._hovered = True
            self._draw()

    def _on_leave(self, _e) -> None:
        self._hovered = False
        self._draw()

    def _toggle(self, _e=None) -> None:
        if self._state != "normal":
            return
        self._value = not self._value
        self._animate()
        if self._command:
            self._command(self._value)

    def _animate(self) -> None:
        if self._anim_job is not None:
            try:
                self.after_cancel(self._anim_job)
            except Exception:
                pass
            self._anim_job = None
        target = 1.0 if self._value else 0.0

        def step():
            diff = target - self._pos
            if abs(diff) < 0.025:
                self._pos = target
                self._draw()
                self._anim_job = None
                return
            self._pos += diff * 0.18
            self._draw()
            self._anim_job = self.after(16, step)

        step()

    def _draw(self) -> None:
        self.delete("all")
        if self._state != "normal":
            track_col = _blend_hex(self._bg_parent, self._off_color, 0.55)
            outline_col = _blend_hex(self._bg_parent, self._border_off, 0.45)
            knob_col = _blend_hex(self._bg_parent, "#888888", 0.55)
        else:
            base_off = _blend_hex(self._off_color, self._on_color, 0.14) if self._hovered else self._off_color
            base_on = _blend_hex(self._on_color, self._bg_parent, 0.12) if self._hovered else self._on_color
            track_col = _blend_hex(base_off, base_on, self._pos)
            outline_col = _blend_hex(self._border_off, track_col, self._pos)
            knob_col = _blend_hex(self._knob_off, self._knob_on, self._pos)

        # Seamless outer-bordered pill track
        _draw_pill(self, 2, 2, 46, 24, fill=track_col, outline=outline_col, width=1)

        # Soft halo under knob on hover
        kx = 5 + self._pos * 22
        if self._hovered and self._state == "normal":
            halo = _blend_hex(track_col, knob_col, 0.25)
            self.create_oval(kx - 2, 3, kx + 18, 23, fill=halo, outline="")

        # Crisp circular sliding knob
        self.create_oval(kx, 5, kx + 16, 21, fill=knob_col, outline="")


class RoundedSlider(tk.Canvas):
    """Soft custom rounded slider with colored active track and smooth thumb knob."""

    def __init__(
        self,
        parent,
        min_val: int,
        max_val: int,
        initial: int,
        bg_parent: str,
        track_color: str,
        fill_color: str,
        thumb_color: str,
        on_change=None,
        on_release=None,
        height: int = 26,
    ):
        self._min = float(min_val)
        self._max = float(max_val)
        self._val = float(max(min_val, min(max_val, initial)))
        self._bg_parent = bg_parent
        self._track_color = track_color
        self._fill_color = fill_color
        self._thumb_color = thumb_color
        self._on_change = on_change
        self._on_release = on_release
        self._hovered = False
        self._dragging = False
        self._pad_x = 10

        super().__init__(
            parent, height=height, bg=bg_parent,
            highlightthickness=0, bd=0, cursor="hand2",
        )
        self.bind("<Configure>", lambda _e: self._draw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_rel)

    def get(self) -> int:
        return int(round(self._val))

    def set(self, value: float, notify: bool = False) -> None:
        self._val = float(max(self._min, min(self._max, value)))
        self._draw()
        if notify and self._on_change:
            self._on_change(self.get())

    def _x_to_val(self, x: float) -> float:
        w = max(40, self.winfo_width())
        usable = max(1, w - self._pad_x * 2)
        ratio = max(0.0, min(1.0, (x - self._pad_x) / usable))
        return self._min + ratio * (self._max - self._min)

    def _on_enter(self, _e) -> None:
        self._hovered = True
        self._draw()

    def _on_leave(self, _e) -> None:
        self._hovered = False
        self._draw()

    def _on_press(self, event) -> None:
        self._dragging = True
        self.set(self._x_to_val(event.x), notify=True)

    def _on_drag(self, event) -> None:
        if self._dragging:
            self.set(self._x_to_val(event.x), notify=True)

    def _on_rel(self, _event) -> None:
        if self._dragging:
            self._dragging = False
            self._draw()
            if self._on_release:
                self._on_release(self.get())

    def _draw(self) -> None:
        w = max(40, self.winfo_width())
        h = max(20, self.winfo_height())
        cy = h / 2.0
        self.delete("all")
        x1 = self._pad_x
        x2 = w - self._pad_x
        ratio = (self._val - self._min) / max(1.0, (self._max - self._min))
        kx = x1 + ratio * (x2 - x1)

        # Track pill
        _draw_pill(self, x1, cy - 3.5, x2, cy + 3.5, fill=self._track_color)
        # Active filled pill
        if kx > x1 + 4:
            _draw_pill(self, x1, cy - 3.5, kx, cy + 3.5, fill=self._fill_color)

        # Soft outer glow when hovering/dragging
        if self._hovered or self._dragging:
            halo = _blend_hex(self._bg_parent, self._fill_color, 0.32)
            self.create_oval(kx - 11, cy - 11, kx + 11, cy + 11, fill=halo, outline="")

        # Thumb knob with subtle border ring
        self.create_oval(kx - 7.5, cy - 7.5, kx + 7.5, cy + 7.5, fill=self._thumb_color, outline=self._fill_color, width=2)


class ThemeSwatch(tk.Canvas):
    """Polished mini-dashboard preview icon for each theme card."""

    def __init__(self, parent, bg_parent: str, info: dict):
        super().__init__(parent, width=56, height=40, bg=bg_parent, highlightthickness=0, bd=0)
        bg = info["bg"]
        card = info["card"]
        border = info["border"]
        gauge = info["gauge"]
        track = info["track"]
        text_col = info["text"]
        sub_col = info["sub"]

        _draw_rounded_rect(self, 1, 1, 55, 39, 8, fill=bg, outline=border, width=1)
        _draw_rounded_rect(self, 5, 6, 51, 34, 5, fill=card, outline=border, width=1)
        self.create_oval(9, 10, 29, 30, outline=track, width=3)
        if info.get("dynamic_temp"):
            self.create_arc(9, 10, 29, 30, start=90, extent=-100, style="arc", outline="#FFFFFF", width=3)
            self.create_arc(9, 10, 29, 30, start=-10, extent=-90, style="arc", outline="#FFB000", width=3)
            self.create_arc(9, 10, 29, 30, start=-100, extent=-70, style="arc", outline="#FF3B4E", width=3)
        else:
            self.create_arc(9, 10, 29, 30, start=90, extent=-240, style="arc", outline=gauge, width=3)
        self.create_line(34, 15, 47, 15, fill=text_col, width=2, capstyle="round")
        self.create_line(34, 21, 44, 21, fill=gauge, width=2, capstyle="round")
        self.create_line(34, 26, 46, 26, fill=sub_col, width=1, capstyle="round")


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
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        size = 16

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        class ICONINFO(ctypes.Structure):
            _fields_ = [
                ("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD),
                ("yHotspot", wintypes.DWORD), ("hbmMask", wintypes.HBITMAP),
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

        bits_ptr = ctypes.c_void_p()
        gdi32.CreateDIBSection.restype = wintypes.HBITMAP
        gdi32.CreateDIBSection.argtypes = [
            wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
        ]
        gdi32.CreateBitmap.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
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
                ("cbSize", wintypes.UINT), ("style", wintypes.UINT),
                ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE),
                ("hbrBackground", wintypes.HBRUSH), ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", wintypes.HICON),
            ]

        class NOTIFYICONDATAW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND),
                ("uID", wintypes.UINT), ("uFlags", wintypes.UINT),
                ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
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
                user32.AppendMenuW(menu, self.MF_STRING, self.CMD_SHOW, "Open PcDashboard")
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
        self._hicon = None
        if ICON_ICO.is_file():
            try:
                user32.LoadImageW.argtypes = [
                    wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                    ctypes.c_int, ctypes.c_int, wintypes.UINT,
                ]
                user32.LoadImageW.restype = wintypes.HICON
                self._hicon = user32.LoadImageW(None, str(ICON_ICO), 1, 16, 16, 0x0010)  # IMAGE_ICON, LR_LOADFROMFILE
            except Exception:
                self._hicon = None
        if not self._hicon:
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


# ==============================================================================
# MAIN APPLICATION
# ==============================================================================

class DashboardApp:
    SIDEBAR_W = 198

    def __init__(self, root: tk.Tk, autostart_launch: bool = False):
        self.root = root
        self.root.title(APP_NAME)
        self.root.geometry("760x580")
        self.root.minsize(680, 520)
        self._win_icon = build_window_icon(self.root)
        self.events: queue.Queue[tuple[str, str]] = queue.Queue()

        self.themes = load_themes()
        self.settings = load_settings(self.themes)
        self.installed = is_installed_build()
        self.startup_enabled = False

        self.adb = ROOT / "platform-tools" / "adb.exe"
        self.monitor_script = ROOT / "monitor-v6.ps1"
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
        self._sidebar_open = False
        self._sidebar_x = -self.SIDEBAR_W
        self._sidebar_anim_job = None
        self._current_page = "dashboard"
        self._pill_active = False
        self._prompted_devices: set[str] = set()
        self._apk_installing = False
        self._apk_status_var = tk.StringVar(value="Select an APK version to install over USB.")
        self._device_info_cache: dict[str, tuple[int, str]] = {}
        self._device_model_cache: dict[str, str] = {}
        self._device_display_to_serial: dict[str, str] = {}
        self._adb_server_started = False
        self._refresh_in_flight = False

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

        self.interval_var = tk.StringVar(value=f'{self.settings["refresh_seconds"]}s')
        self.temp_unit_var = tk.StringVar(value="\u00b0F" if self.settings["temp_unit"] == "F" else "\u00b0C")

        self.tray = WindowsTrayIcon(
            TRAY_TOOLTIP,
            on_command=lambda cmd: self.post("tray", cmd),
            is_running_fn=lambda: self.running or self.starting,
        )
        self._tray_available = self.tray.start()

        if not SETTINGS_FILE.is_file():
            try:
                save_settings(self.settings)
            except Exception:
                pass

        self._render_shell()
        self.root.bind("<Unmap>", self._on_unmap)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        atexit.register(lambda: self.stop_processes(kill_adb=True))
        if self.installed:
            threading.Thread(target=self._check_startup_async, daemon=True).start()
        self.root.after(150, self._process_events)
        self.root.after(100, self.refresh_devices)
        self.root.after(10000, self._scheduled_device_refresh)

        if autostart_launch and self.settings["start_minimized_on_autostart"] and self._tray_available:
            self.root.after(200, self.hide_to_tray)

    def _pc_theme(self) -> dict:
        key = self.settings["android_theme"] if self.settings["sync_themes"] else self.settings["pc_theme"]
        return self.themes.get(key, self.themes.get("monochrome", FALLBACK_THEMES["monochrome"]))

    def _hover_fill_for(self, base: str, t: dict) -> str:
        # Clearly noticeable contrast shift on hover for both dark & light themes
        target = "#000000" if _is_light_hex(base) else "#FFFFFF"
        return _blend_hex(base, target, 0.16)

    def _render_shell(self) -> None:
        t = self._pc_theme()
        for child in self.root.winfo_children():
            child.destroy()

        self.root.configure(bg=t["bg"])
        apply_dwm_titlebar_theme(self.root, t["bg"], t["border"], t["text"])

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

        # Fixed main workspace (NEVER resizes during sidebar slide -> zero glitches!)
        self.main_area = tk.Frame(self.root, bg=t["bg"])
        self.main_area.pack(fill="both", expand=True)

        header = tk.Frame(self.main_area, bg=t["bg"])
        header.pack(fill="x", padx=20, pady=(14, 10))

        menu_btn = RoundedButton(
            header, text="\u2630", command=self._toggle_sidebar,
            bg_parent=t["bg"], fill=t["card_alt"],
            hover_fill=self._hover_fill_for(t["card_alt"], t),
            fg=t["text"], border=t["border"], hover_border=t["accent"],
            radius=10, width=42, height=36,
            font=("Segoe UI", 12, "bold"),
        )
        menu_btn.pack(side="left", padx=(0, 12))

        title_block = tk.Frame(header, bg=t["bg"])
        title_block.pack(side="left")
        tk.Label(
            title_block, text=APP_NAME, bg=t["bg"], fg=t["text"],
            font=("Segoe UI", 17, "bold"),
        ).pack(anchor="w")
        tk.Label(
            title_block, text=APP_SUBTITLE, bg=t["bg"],
            fg=t["sub"], font=("Segoe UI", 8, "bold"),
        ).pack(anchor="w")

        self.pill_canvas = tk.Canvas(header, width=92, height=28, bg=t["bg"], highlightthickness=0, bd=0)
        self.pill_canvas.pack(side="right", pady=6)
        self._draw_pill()

        tk.Frame(self.main_area, bg=t["divider"], height=1).pack(fill="x", padx=20, pady=(0, 10))

        self.body_frame = tk.Frame(self.main_area, bg=t["bg"])
        self.body_frame.pack(fill="both", expand=True, padx=20, pady=(0, 4))

        tk.Label(
            self.main_area, text="Developed by Auritra Bose  \u00b7  GitHub: Arbose25",
            bg=t["bg"], fg=t["muted"], font=("Segoe UI", 8),
        ).pack(side="bottom", pady=(0, 10))

        # Overlay drawer (slides via place() from x=-SIDEBAR_W to x=0 -> zero body glitching!)
        self.sidebar_panel = tk.Frame(
            self.root, bg=t["card"],
            highlightbackground=t["border"], highlightthickness=0,
        )
        self.sidebar_border = tk.Frame(self.sidebar_panel, bg=t["border"], width=1)
        self.sidebar_border.pack(side="right", fill="y")
        self.sidebar_inner = tk.Frame(self.sidebar_panel, bg=t["card"])
        self.sidebar_inner.pack(side="left", fill="both", expand=True)

        self.sidebar_x_pos = 0 if self._sidebar_open else -self.SIDEBAR_W
        self._sidebar_x = self.sidebar_x_pos
        if self._sidebar_open:
            self.sidebar_panel.place(x=0, y=0, relheight=1.0, width=self.SIDEBAR_W)
            self.sidebar_panel.lift()

        self.status_dots = {}
        self.device_combo = None
        self.start_button = None
        self.stop_button = None
        self._show_page(self._current_page, close_sidebar=False)

    def _build_sidebar_contents(self, t: dict) -> None:
        for c in self.sidebar_inner.winfo_children():
            c.destroy()

        top = tk.Frame(self.sidebar_inner, bg=t["card"])
        top.pack(fill="x", padx=12, pady=(16, 16))
        tk.Label(
            top, text=APP_NAME, bg=t["card"], fg=t["text"],
            font=("Segoe UI", 14, "bold"), anchor="w",
        ).pack(side="left", fill="x", expand=True)
        RoundedButton(
            top, text="\u2715", command=self._toggle_sidebar,
            bg_parent=t["card"], fill=t["card_alt"],
            hover_fill=self._hover_fill_for(t["card_alt"], t),
            fg=t["sub"], border=t["border"], hover_border=t["accent"],
            radius=8, width=30, height=28, font=("Segoe UI", 9, "bold"),
        ).pack(side="right")

        nav_wrap = tk.Frame(self.sidebar_inner, bg=t["card"])
        nav_wrap.pack(fill="x", padx=10)

        nav_items = [
            ("dashboard", "Dashboard"),
            ("themes", "Themes"),
            ("install_apk", "Install APK"),
            ("settings", "Settings"),
            ("about", "About"),
        ]
        for page_id, label in nav_items:
            active = page_id == self._current_page
            base_bg = t["accent"] if active else t["card_alt"]
            btn = RoundedButton(
                nav_wrap, text=label,
                command=lambda p=page_id: self._show_page(p, close_sidebar=True),
                bg_parent=t["card"],
                fill=base_bg,
                hover_fill=self._hover_fill_for(base_bg, t),
                fg=t["accent_text"] if active else t["text"],
                border="" if active else t["border"],
                hover_border=t["accent"],
                radius=10, width=172, height=38,
                font=("Segoe UI", 9, "bold" if active else "normal"),
                align="w",
            )
            btn.pack(fill="x", pady=3)

        tk.Frame(self.sidebar_inner, bg=t["divider"], height=1).pack(fill="x", padx=12, pady=12)

        upd_wrap = tk.Frame(self.sidebar_inner, bg=t["card"])
        upd_wrap.pack(fill="x", padx=10)
        RoundedButton(
            upd_wrap, text="Check for Updates",
            command=lambda: webbrowser.open(RELEASES_URL),
            bg_parent=t["card"],
            fill=t["card_alt"], hover_fill=self._hover_fill_for(t["card_alt"], t),
            fg=t["text"], border=t["border"], hover_border=t["accent"],
            radius=10, width=172, height=36,
            font=("Segoe UI", 9), align="w",
        ).pack(fill="x", pady=2)

    def _toggle_sidebar(self) -> None:
        self._sidebar_open = not self._sidebar_open
        if self._sidebar_open:
            self.sidebar_panel.lift()
        self._animate_sidebar(0 if self._sidebar_open else -self.SIDEBAR_W)

    def _animate_sidebar(self, target_x: int) -> None:
        if self._sidebar_anim_job is not None:
            try:
                self.root.after_cancel(self._sidebar_anim_job)
            except Exception:
                pass
            self._sidebar_anim_job = None

        def step():
            diff = target_x - self._sidebar_x
            if abs(diff) <= 2:
                self._sidebar_x = target_x
                if target_x <= -self.SIDEBAR_W:
                    self.sidebar_panel.place_forget()
                else:
                    self.sidebar_panel.place(x=self._sidebar_x, y=0, relheight=1.0, width=self.SIDEBAR_W)
                    self.sidebar_panel.lift()
                self._sidebar_anim_job = None
                return
            delta = int(diff * 0.18)
            if delta == 0:
                delta = 2 if diff > 0 else -2
            self._sidebar_x += delta
            self.sidebar_panel.place(x=self._sidebar_x, y=0, relheight=1.0, width=self.SIDEBAR_W)
            self.sidebar_panel.lift()
            self._sidebar_anim_job = self.root.after(16, step)

        step()

    def _show_page(self, page_id: str, close_sidebar: bool = False) -> None:
        self._current_page = page_id
        t = self._pc_theme()
        self._build_sidebar_contents(t)
        if close_sidebar and self._sidebar_open:
            self._sidebar_open = False
            self._animate_sidebar(-self.SIDEBAR_W)
        for child in self.body_frame.winfo_children():
            child.destroy()

        if page_id == "dashboard":
            self._build_dashboard_page(t)
        elif page_id == "themes":
            self._build_themes_page(t)
        elif page_id == "install_apk":
            self._build_install_apk_page(t)
        elif page_id == "settings":
            self._build_settings_page(t)
        elif page_id == "about":
            self._build_about_page(t)

        # Keep sidebar above newly built page if currently open
        if self._sidebar_open:
            self.sidebar_panel.lift()

    def _draw_pill(self) -> None:
        if not hasattr(self, "pill_canvas") or not self.pill_canvas.winfo_exists():
            return
        t = self._pc_theme()
        c = self.pill_canvas
        c.delete("all")
        fill = t["accent"] if self._pill_active else t["card_alt"]
        fg = t["accent_text"] if self._pill_active else t["sub"]
        outline = "" if self._pill_active else t["border"]
        _draw_pill(c, 1, 1, 91, 27, fill=fill, outline=outline, width=1)
        c.create_text(46, 14, text=self.pill_text, fill=fg, font=("Segoe UI", 8, "bold"))

    # ------------------------------------------------------------------
    # PAGES
    # ------------------------------------------------------------------

    def _build_dashboard_page(self, t: dict) -> None:
        card = RoundedCard(self.body_frame, t["bg"], t["card"], t["border"], radius=14, pad=14)
        card.pack(fill="x", pady=(2, 12))
        panel = card.inner

        rows = [
            ("HARDWARE MONITOR", "lhm"),
            ("ANDROID / ADB", "adb"),
            ("PC MONITORING", "monitor"),
            ("ANDROID DASHBOARD", "android"),
        ]
        self.status_dots = {}
        for idx, (label, key) in enumerate(rows):
            if idx > 0:
                tk.Frame(panel, bg=t["divider"], height=1).pack(fill="x", pady=2)
            row = tk.Frame(panel, bg=t["card"])
            row.pack(fill="x", pady=7)
            dot = tk.Label(row, text="\u25cf", bg=t["card"], font=("Segoe UI", 9))
            dot.pack(side="left", padx=(2, 10))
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

        dev_card = RoundedCard(self.body_frame, t["bg"], t["card"], t["border"], radius=14, pad=12)
        dev_card.pack(fill="x", pady=(0, 14))
        dev_row = dev_card.inner
        tk.Label(
            dev_row, text="ANDROID DEVICE", bg=t["card"], fg=t["sub"],
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left", padx=(2, 0))
        disp_values = [self._format_device_label(d) for d in self.devices_list]
        self.device_combo = ttk.Combobox(
            dev_row, state="readonly", style="PC.TCombobox",
            font=("Segoe UI", 9), values=disp_values,
        )
        if self.selected_device and self.selected_device in self.devices_list:
            self.device_combo.set(self._format_device_label(self.selected_device))
        elif self.devices_list:
            self.device_combo.set(self._format_device_label(self.devices_list[0]))
        self.device_combo.bind("<<ComboboxSelected>>", self._on_device_selected)
        self.device_combo.pack(side="left", fill="x", expand=True, padx=14)
        RoundedButton(
            dev_row, text="Refresh", command=self.refresh_devices,
            bg_parent=t["card"], fill=t["ctrl_bg"],
            hover_fill=self._hover_fill_for(t["ctrl_bg"], t),
            fg=t["text"], border=t["border"], hover_border=t["accent"],
            radius=9, width=88, height=32, font=("Segoe UI", 9),
        ).pack(side="right")

        btn_row = tk.Frame(self.body_frame, bg=t["bg"])
        btn_row.pack(fill="x", pady=(0, 12))
        btn_row.columnconfigure(0, weight=1)
        btn_row.columnconfigure(1, weight=1)

        self.start_button = RoundedButton(
            btn_row, text="START ALL", command=self.start_all,
            bg_parent=t["bg"], fill=t["accent"],
            hover_fill=self._hover_fill_for(t["accent"], t),
            fg=t["accent_text"], radius=12, height=44,
            font=("Segoe UI", 10, "bold"),
            state="disabled" if (self.running or self.starting) else "normal",
        )
        self.start_button.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        self.stop_button = RoundedButton(
            btn_row, text="STOP", command=self.stop_all,
            bg_parent=t["bg"], fill=t["ctrl_bg"],
            hover_fill=self._hover_fill_for(t["ctrl_bg"], t),
            fg=t["text"], border=t["border"], hover_border=t["accent"],
            radius=12, height=44, font=("Segoe UI", 10, "bold"),
            state="normal" if self.running else "disabled",
        )
        self.stop_button.grid(row=0, column=1, sticky="ew", padx=(6, 0))

        util_row = tk.Frame(self.body_frame, bg=t["bg"])
        util_row.pack(fill="x", pady=(0, 8))
        RoundedButton(
            util_row, text="Open Android Dashboard", command=self.open_android_dashboard,
            bg_parent=t["bg"], fill=t["card_alt"],
            hover_fill=self._hover_fill_for(t["card_alt"], t),
            fg=t["text"], border=t["border"], hover_border=t["accent"],
            radius=10, width=212, height=36, font=("Segoe UI", 9, "bold"),
        ).pack(side="left")

        tk.Label(
            self.body_frame, textvariable=self.message_var, bg=t["bg"], fg=t["sub"],
            font=("Segoe UI", 9), wraplength=620,
        ).pack(pady=(10, 0))

    def _build_themes_page(self, t: dict) -> None:
        canvas = tk.Canvas(self.body_frame, bg=t["bg"], highlightthickness=0, bd=0)
        scrollbar = ttk.Scrollbar(self.body_frame, orient="vertical", command=canvas.yview)
        scroll_inner = tk.Frame(canvas, bg=t["bg"])
        win_id = canvas.create_window((0, 0), window=scroll_inner, anchor="nw")

        scroll_inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win_id, width=e.width))
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        def _on_wheel(e):
            canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")

        canvas.bind_all("<MouseWheel>", _on_wheel)
        canvas.bind("<Destroy>", lambda _e: canvas.unbind_all("<MouseWheel>"))

        top = tk.Frame(scroll_inner, bg=t["bg"])
        top.pack(fill="x", pady=(0, 8))
        tk.Label(top, text="THEMES", bg=t["bg"], fg=t["text"], font=("Segoe UI", 13, "bold")).pack(side="left")
        tk.Label(top, text="Live-syncs to Android & PC", bg=t["bg"], fg=t["sub"], font=("Segoe UI", 9)).pack(side="right", pady=3)

        sync_card = RoundedCard(scroll_inner, t["bg"], t["card"], t["border"], radius=12, pad=10)
        sync_card.pack(fill="x", pady=(0, 10))
        sr = sync_card.inner
        tk.Label(
            sr, text="Sync PC app theme with Android dashboard", bg=t["card"],
            fg=t["text"], font=("Segoe UI", 9, "bold"),
        ).pack(side="left", padx=(4, 0))
        ToggleSwitch(
            sr, initial=self.settings["sync_themes"],
            command=self._on_sync_themes_toggle,
            bg_parent=t["card"], off_color=t["track"], on_color=t["accent"],
            border_off=t["border"], knob_off=t["sub"], knob_on=t["accent_text"],
        ).pack(side="right", padx=2)

        if not self.settings["sync_themes"]:
            pc_card = RoundedCard(scroll_inner, t["bg"], t["card"], t["border"], radius=12, pad=10)
            pc_card.pack(fill="x", pady=(0, 10))
            pr = pc_card.inner
            tk.Label(pr, text="PC App Theme", bg=t["card"], fg=t["text"], font=("Segoe UI", 9, "bold")).pack(side="left", padx=(4, 0))
            key_by_name = {v["name"]: k for k, v in self.themes.items()}
            pc_combo = ttk.Combobox(pr, state="readonly", style="PC.TCombobox", values=list(key_by_name.keys()), width=20)
            pc_combo.set(self.themes.get(self.settings["pc_theme"], {}).get("name", "Monochrome"))

            def on_pc_theme(_e):
                chosen = key_by_name.get(pc_combo.get())
                if chosen:
                    self.settings["pc_theme"] = chosen
                    save_settings(self.settings)
                    self._render_shell()

            pc_combo.bind("<<ComboboxSelected>>", on_pc_theme)
            pc_combo.pack(side="right")

        grid = tk.Frame(scroll_inner, bg=t["bg"])
        grid.pack(fill="x")
        grid.columnconfigure(0, weight=1, uniform="tcol")
        grid.columnconfigure(1, weight=1, uniform="tcol")

        active_android = self.settings["android_theme"]
        for idx, (key, info) in enumerate(self.themes.items()):
            r, c = divmod(idx, 2)
            selected = key == active_android
            card = RoundedCard(
                grid, t["bg"], t["card"],
                t["accent"] if selected else t["border"],
                radius=12, pad=9,
            )
            card.grid(row=r, column=c, sticky="nsew", padx=(0 if c == 0 else 5, 5 if c == 0 else 0), pady=4)
            row = card.inner
            row.configure(cursor="hand2")

            swatch = ThemeSwatch(row, t["card"], info)
            swatch.pack(side="left", padx=(0, 10))
            swatch.configure(cursor="hand2")

            meta = tk.Frame(row, bg=t["card"], cursor="hand2")
            meta.pack(side="left", fill="x", expand=True)
            title_lbl = tk.Label(meta, text=info["name"], bg=t["card"], fg=t["text"],
                                 font=("Segoe UI", 9, "bold"), anchor="w", cursor="hand2")
            title_lbl.pack(fill="x")
            desc_lbl = tk.Label(meta, text=info["description"], bg=t["card"], fg=t["sub"],
                                font=("Segoe UI", 8), anchor="w", wraplength=185, justify="left", cursor="hand2")
            desc_lbl.pack(fill="x")

            badge = tk.Label(row, text="ACTIVE" if selected else "", bg=t["card"], fg=t["accent"],
                             font=("Segoe UI", 7, "bold"), cursor="hand2")
            badge.pack(side="right", padx=(4, 2))

            for w in (card, row, swatch, meta, title_lbl, desc_lbl, badge):
                w.bind("<Button-1>", lambda _e, k=key: self._select_android_theme(k))

        # Dynamic Temp-Aware custom threshold sliders (Usage above Temp!) & colors
        dyn_card = RoundedCard(scroll_inner, t["bg"], t["card"], t["border"], radius=12, pad=12)
        dyn_card.pack(fill="x", pady=(10, 8))
        dc = dyn_card.inner

        tk.Label(
            dc, text="DYNAMIC TEMP-AWARE SETTINGS", bg=t["card"], fg=t["text"],
            font=("Segoe UI", 9, "bold"), anchor="w",
        ).pack(fill="x")
        tk.Label(
            dc, text="Separate thresholds for CPU/GPU usage (%) and temperature (\u00b0C), using shared Normal / Medium / Redline colors.",
            bg=t["card"], fg=t["sub"], font=("Segoe UI", 8), anchor="w",
        ).pack(fill="x", pady=(1, 8))

        # --- Usage sliders (TOP) ---
        u_warm_row = tk.Frame(dc, bg=t["card"])
        u_warm_row.pack(fill="x", pady=3)
        u_warm_lbl = tk.Label(u_warm_row, text=f'Usage medium: {self.settings["usage_warm_pct"]}%',
                              bg=t["card"], fg=t["text"], font=("Segoe UI", 9), width=19, anchor="w")
        u_warm_lbl.pack(side="left")

        u_hot_row = tk.Frame(dc, bg=t["card"])
        u_hot_row.pack(fill="x", pady=3)
        u_hot_lbl = tk.Label(u_hot_row, text=f'Usage redline: {self.settings["usage_hot_pct"]}%',
                             bg=t["card"], fg=t["text"], font=("Segoe UI", 9), width=19, anchor="w")
        u_hot_lbl.pack(side="left")

        def on_uw_change(v):
            u_warm_lbl.configure(text=f"Usage medium: {v}%")
            if u_hot_slider.get() < v + 5:
                u_hot_slider.set(min(100, v + 5))
                u_hot_lbl.configure(text=f"Usage redline: {u_hot_slider.get()}%")

        def on_uh_change(v):
            min_h = u_warm_slider.get() + 5
            if v < min_h:
                v = min_h
                u_hot_slider.set(v)
            u_hot_lbl.configure(text=f"Usage redline: {v}%")

        def commit_usage(_v=None):
            self.settings["usage_warm_pct"] = u_warm_slider.get()
            self.settings["usage_hot_pct"] = max(self.settings["usage_warm_pct"] + 5, u_hot_slider.get())
            save_settings(self.settings)

        u_warm_slider = RoundedSlider(
            u_warm_row, 10, 90, self.settings["usage_warm_pct"],
            t["card"], t["track"], self.settings["temp_warm_color"], t["text"],
            on_change=on_uw_change, on_release=commit_usage,
        )
        u_warm_slider.pack(side="left", fill="x", expand=True, padx=8)

        u_hot_slider = RoundedSlider(
            u_hot_row, 15, 100, self.settings["usage_hot_pct"],
            t["card"], t["track"], self.settings["temp_hot_color"], t["text"],
            on_change=on_uh_change, on_release=commit_usage,
        )
        u_hot_slider.pack(side="left", fill="x", expand=True, padx=8)

        tk.Frame(dc, bg=t["divider"], height=1).pack(fill="x", pady=6)

        # --- Temp sliders (BELOW usage sliders) ---
        warm_row = tk.Frame(dc, bg=t["card"])
        warm_row.pack(fill="x", pady=3)
        warm_val_lbl = tk.Label(warm_row, text=f'Temp medium: {self.settings["temp_warm_c"]}\u00b0C',
                                bg=t["card"], fg=t["text"], font=("Segoe UI", 9), width=19, anchor="w")
        warm_val_lbl.pack(side="left")

        hot_row = tk.Frame(dc, bg=t["card"])
        hot_row.pack(fill="x", pady=3)
        hot_val_lbl = tk.Label(hot_row, text=f'Temp redline: {self.settings["temp_hot_c"]}\u00b0C',
                               bg=t["card"], fg=t["text"], font=("Segoe UI", 9), width=19, anchor="w")
        hot_val_lbl.pack(side="left")

        def on_warm_change(v):
            warm_val_lbl.configure(text=f"Temp medium: {v}\u00b0C")
            if hot_slider.get() < v + 5:
                hot_slider.set(min(105, v + 5))
                hot_val_lbl.configure(text=f"Temp redline: {hot_slider.get()}\u00b0C")

        def on_hot_change(v):
            min_h = warm_slider.get() + 5
            if v < min_h:
                v = min_h
                hot_slider.set(v)
            hot_val_lbl.configure(text=f"Temp redline: {v}\u00b0C")

        def commit_temp(_v=None):
            self.settings["temp_warm_c"] = warm_slider.get()
            self.settings["temp_hot_c"] = max(self.settings["temp_warm_c"] + 5, hot_slider.get())
            save_settings(self.settings)

        warm_slider = RoundedSlider(
            warm_row, 35, 90, self.settings["temp_warm_c"],
            t["card"], t["track"], self.settings["temp_warm_color"], t["text"],
            on_change=on_warm_change, on_release=commit_temp,
        )
        warm_slider.pack(side="left", fill="x", expand=True, padx=8)

        hot_slider = RoundedSlider(
            hot_row, 40, 105, self.settings["temp_hot_c"],
            t["card"], t["track"], self.settings["temp_hot_color"], t["text"],
            on_change=on_hot_change, on_release=commit_temp,
        )
        hot_slider.pack(side="left", fill="x", expand=True, padx=8)

        # Color pickers for Normal / Medium / Redline
        col_row = tk.Frame(dc, bg=t["card"])
        col_row.pack(fill="x", pady=(10, 2))
        for label, key in (
            ("Normal", "temp_normal_color"),
            ("Medium", "temp_warm_color"),
            ("Redline", "temp_hot_color"),
        ):
            hx = self.settings[key]
            fg = "#000000" if _is_light_hex(hx) else "#FFFFFF"
            RoundedButton(
                col_row, text=f"{label}  {hx}",
                command=lambda k=key, lb=label: self._pick_temp_color(k, lb),
                bg_parent=t["card"], fill=hx,
                hover_fill=_blend_hex(hx, "#000000" if _is_light_hex(hx) else "#FFFFFF", 0.18),
                fg=fg, border=t["border"], hover_border=t["accent"],
                radius=8, width=148, height=30, font=("Segoe UI", 8, "bold"),
            ).pack(side="left", padx=(0, 8))

        dog_card = RoundedCard(scroll_inner, t["bg"], t["card"], t["border"], radius=12, pad=12)
        dog_card.pack(fill="x", pady=(2, 10))
        dr = dog_card.inner
        dt = tk.Frame(dr, bg=t["card"])
        dt.pack(side="left", fill="x", expand=True)
        tk.Label(dt, text="Turn Baobao On/Off", bg=t["card"], fg=t["text"],
                 font=("Segoe UI", 9, "bold"), anchor="w").pack(fill="x")
        tk.Label(
            dt, text="Shows monochrome Baobao companion inside CPU & GPU cards in Dynamic Temp-Aware theme.",
            bg=t["card"], fg=t["sub"], font=("Segoe UI", 8), anchor="w",
        ).pack(fill="x")
        ToggleSwitch(
            dr, initial=self.settings["baobao_enabled"],
            command=self._on_baobao_toggle,
            bg_parent=t["card"], off_color=t["track"], on_color=t["accent"],
            border_off=t["border"], knob_off=t["sub"], knob_on=t["accent_text"],
        ).pack(side="right", padx=2)

    def _build_settings_page(self, t: dict) -> None:
        tk.Label(
            self.body_frame, text="SETTINGS", bg=t["bg"], fg=t["text"],
            font=("Segoe UI", 13, "bold"), anchor="w",
        ).pack(fill="x", pady=(2, 8))

        card = RoundedCard(self.body_frame, t["bg"], t["card"], t["border"], radius=14, pad=12)
        card.pack(fill="x", pady=(0, 12))
        inner = card.inner

        def add_div():
            tk.Frame(inner, bg=t["divider"], height=1).pack(fill="x", pady=2)

        def add_switch_row(title: str, subtitle: str, initial: bool, cmd, enabled: bool = True):
            r = tk.Frame(inner, bg=t["card"])
            r.pack(fill="x", pady=6)
            tx = tk.Frame(r, bg=t["card"])
            tx.pack(side="left", fill="x", expand=True)
            tk.Label(tx, text=title, bg=t["card"], fg=t["text"], font=("Segoe UI", 9, "bold"), anchor="w").pack(fill="x")
            tk.Label(tx, text=subtitle, bg=t["card"], fg=t["sub"], font=("Segoe UI", 8), anchor="w").pack(fill="x")
            sw = ToggleSwitch(
                r, initial=initial, command=cmd,
                bg_parent=t["card"], off_color=t["track"], on_color=t["accent"],
                border_off=t["border"], knob_off=t["sub"], knob_on=t["accent_text"],
                state="normal" if enabled else "disabled",
            )
            sw.pack(side="right", padx=2)
            return sw

        su_hint = (
            "Uses Windows Task Scheduler for seamless launch at sign-in"
            if self.installed
            else "Available in the installed version only (Portable build not supported)"
        )
        self.startup_switch = add_switch_row(
            "Start with Windows", su_hint,
            self.startup_enabled, self._on_startup_toggle, enabled=self.installed,
        )
        add_div()
        add_switch_row(
            "Minimize to system tray",
            "When on, minimize hides straight to tray; when off, minimizes to taskbar",
            self.settings["minimize_to_tray"],
            lambda v: self._set_setting("minimize_to_tray", v),
        )
        add_div()
        add_switch_row(
            "Auto-start monitoring on open",
            "Automatically starts monitoring when a USB device is detected",
            self.settings["auto_start_monitoring"],
            lambda v: self._set_setting("auto_start_monitoring", v),
        )
        add_div()
        add_switch_row(
            "Start minimized to tray on Windows startup",
            "Starts quietly in the system tray when launched at logon",
            self.settings["start_minimized_on_autostart"],
            lambda v: self._set_setting("start_minimized_on_autostart", v),
        )
        add_div()
        add_switch_row(
            "Show Spotify Now Playing",
            "Hide the music bar to give hardware metric cards more room",
            self.settings["show_spotify"],
            lambda v: self._set_setting("show_spotify", v),
        )
        add_div()

        row_opts = tk.Frame(inner, bg=t["card"])
        row_opts.pack(fill="x", pady=8)
        tk.Label(row_opts, text="Refresh interval", bg=t["card"], fg=t["text"],
                 font=("Segoe UI", 9, "bold")).pack(side="left")
        iv_combo = ttk.Combobox(
            row_opts, state="readonly", style="PC.TCombobox",
            values=["2s", "3s", "5s", "10s"], width=6, textvariable=self.interval_var,
        )
        iv_combo.bind("<<ComboboxSelected>>", lambda _e: self._save_dropdown_settings())
        iv_combo.pack(side="left", padx=(10, 28))

        tk.Label(row_opts, text="Temperature unit", bg=t["card"], fg=t["text"],
                 font=("Segoe UI", 9, "bold")).pack(side="left")
        unit_combo = ttk.Combobox(
            row_opts, state="readonly", style="PC.TCombobox",
            values=["\u00b0C", "\u00b0F"], width=5, textvariable=self.temp_unit_var,
        )
        unit_combo.bind("<<ComboboxSelected>>", lambda _e: self._save_dropdown_settings())
        unit_combo.pack(side="left", padx=(10, 0))

        actions = tk.Frame(self.body_frame, bg=t["bg"])
        actions.pack(fill="x", pady=(2, 6))
        RoundedButton(
            actions, text="Open Log", command=self.open_log,
            bg_parent=t["bg"], fill=t["card_alt"],
            hover_fill=self._hover_fill_for(t["card_alt"], t),
            fg=t["text"], border=t["border"], hover_border=t["accent"],
            radius=10, width=120, height=34, font=("Segoe UI", 9),
        ).pack(side="left", padx=(0, 8))
        RoundedButton(
            actions, text="Open App Folder", command=self._open_app_folder,
            bg_parent=t["bg"], fill=t["card_alt"],
            hover_fill=self._hover_fill_for(t["card_alt"], t),
            fg=t["text"], border=t["border"], hover_border=t["accent"],
            radius=10, width=148, height=34, font=("Segoe UI", 9),
        ).pack(side="left")
        RoundedButton(
            actions, text="Reset Settings", command=self._reset_settings,
            bg_parent=t["bg"], fill=t["card_alt"],
            hover_fill=self._hover_fill_for(t["card_alt"], t),
            fg=t["sub"], border=t["border"], hover_border=t["accent"],
            radius=10, width=136, height=34, font=("Segoe UI", 9),
        ).pack(side="right")

        tk.Label(
            self.body_frame, textvariable=self.message_var, bg=t["bg"], fg=t["sub"],
            font=("Segoe UI", 8), wraplength=600,
        ).pack(pady=(6, 0))

    def _build_install_apk_page(self, t: dict) -> None:
        tk.Label(
            self.body_frame, text="INSTALL APK", bg=t["bg"], fg=t["text"],
            font=("Segoe UI", 13, "bold"), anchor="w",
        ).pack(fill="x", pady=(2, 8))

        # Device header card
        dev_card = RoundedCard(self.body_frame, t["bg"], t["card"], t["border"], radius=14, pad=12)
        dev_card.pack(fill="x", pady=(0, 12))
        dr = dev_card.inner
        tk.Label(dr, text="TARGET DEVICE", bg=t["card"], fg=t["sub"], font=("Segoe UI", 9, "bold")).pack(side="left", padx=(2, 10))
        dev_label = self._format_device_label(self.selected_device) if self.selected_device else "No device connected"
        if self.selected_device and self.selected_device in self._device_info_cache:
            api, ver = self._device_info_cache[self.selected_device]
            dev_label = f"{self._format_device_label(self.selected_device)}  (Android {ver}, API {api})"
        tk.Label(dr, text=dev_label, bg=t["card"], fg=t["text"], font=("Segoe UI", 9)).pack(side="left", fill="x", expand=True)
        RoundedButton(
            dr, text="Refresh", command=self.refresh_devices,
            bg_parent=t["card"], fill=t["ctrl_bg"], hover_fill=self._hover_fill_for(t["ctrl_bg"], t),
            fg=t["text"], border=t["border"], hover_border=t["accent"],
            radius=9, width=84, height=30, font=("Segoe UI", 9),
        ).pack(side="right")

        recommended = None
        if self.selected_device in self._device_info_cache:
            recommended = "modern" if self._device_info_cache[self.selected_device][0] >= 23 else "legacy"

        def add_variant_card(variant: str, title: str, subtitle: str, apk_path: Path):
            is_rec = recommended == variant
            card = RoundedCard(
                self.body_frame, t["bg"], t["card"],
                t["accent"] if is_rec else t["border"], radius=14, pad=14,
            )
            card.pack(fill="x", pady=(0, 10))
            row = card.inner
            meta = tk.Frame(row, bg=t["card"])
            meta.pack(side="left", fill="x", expand=True)

            hdr = tk.Frame(meta, bg=t["card"])
            hdr.pack(fill="x")
            tk.Label(hdr, text=title, bg=t["card"], fg=t["text"], font=("Segoe UI", 11, "bold")).pack(side="left")
            if is_rec:
                tk.Label(hdr, text="  RECOMMENDED", bg=t["card"], fg=t["accent"], font=("Segoe UI", 8, "bold")).pack(side="left")
            tk.Label(meta, text=subtitle, bg=t["card"], fg=t["sub"], font=("Segoe UI", 8), anchor="w").pack(fill="x", pady=(2, 0))
            exists_text = f"Package: {apk_path.name}" if apk_path.is_file() else f"Missing: {apk_path.name}"
            tk.Label(meta, text=exists_text, bg=t["card"], fg=t["muted"], font=("Segoe UI", 8), anchor="w").pack(fill="x", pady=(2, 0))

            RoundedButton(
                row, text="Install",
                command=lambda v=variant: self._install_apk_async(self.selected_device, v),
                bg_parent=t["card"],
                fill=t["accent"] if is_rec else t["ctrl_bg"],
                hover_fill=self._hover_fill_for(t["accent"] if is_rec else t["ctrl_bg"], t),
                fg=t["accent_text"] if is_rec else t["text"],
                border="" if is_rec else t["border"],
                hover_border=t["accent"],
                radius=10, width=110, height=36, font=("Segoe UI", 9, "bold"),
                state="normal" if (self.selected_device and apk_path.is_file() and not self._apk_installing) else "disabled",
            ).pack(side="right", padx=(10, 0))

        add_variant_card(
            "modern",
            "Android 6+ (Modern)",
            "For Android 6.0 and newer phones & tablets (API 23+). Supports auto-rotate landscape.",
            self.viewer_apk_modern,
        )
        add_variant_card(
            "legacy",
            "Android 4.4–5.x (Legacy)",
            "Optimized for older Android 4.4 KitKat & 5.x tablets (API 19–22). Supports auto-rotate landscape.",
            self.viewer_apk_legacy,
        )

        tk.Label(
            self.body_frame, textvariable=self._apk_status_var, bg=t["bg"], fg=t["sub"],
            font=("Segoe UI", 9), wraplength=580, justify="left", anchor="w",
        ).pack(fill="x", pady=(8, 0))

    def _get_device_model(self, device: str) -> str:
        if not device:
            return ""
        if device in self._device_model_cache:
            return self._device_model_cache[device]
        model = ""
        try:
            res = run_capture([str(self.adb), "-s", device, "shell", "getprop", "ro.product.model"], timeout=6)
            raw = res.stdout.strip()
            if raw and "error" not in raw.lower() and "unauthorized" not in raw.lower():
                model = raw
        except Exception:
            pass
        if model:
            self._device_model_cache[device] = model
        return model

    def _format_device_label(self, device: str) -> str:
        if not device:
            return ""
        model = self._device_model_cache.get(device, "")
        label = f"{model} [{device}]" if model else f"[{device}]"
        self._device_display_to_serial[label] = device
        return label

    def _resolve_selected_serial(self) -> str:
        if self.device_combo and self.device_combo.winfo_exists():
            raw = self.device_combo.get().strip()
            if raw in self._device_display_to_serial:
                return self._device_display_to_serial[raw]
            if "[" in raw and raw.endswith("]"):
                return raw.rsplit("[", 1)[1][:-1].strip()
            if raw:
                return raw
        return self.selected_device.strip()

    def _query_device_info(self, device: str) -> tuple[int, str]:
        if device in self._device_info_cache:
            return self._device_info_cache[device]
        api = 19
        ver = "4.4+"
        try:
            sdk_res = run_capture([str(self.adb), "-s", device, "shell", "getprop", "ro.build.version.sdk"], timeout=8)
            api = int(sdk_res.stdout.strip())
        except Exception:
            pass
        try:
            ver_res = run_capture([str(self.adb), "-s", device, "shell", "getprop", "ro.build.version.release"], timeout=8)
            if ver_res.stdout.strip():
                ver = ver_res.stdout.strip()
        except Exception:
            pass
        self._device_info_cache[device] = (api, ver)
        return (api, ver)

    def _mark_device_known(self, device: str) -> None:
        if device and device not in self.settings["known_devices"]:
            self.settings["known_devices"].append(device)
            save_settings(self.settings)

    def _check_startup_async(self) -> None:
        enabled = get_startup_task_enabled()
        self.post("startup_state", "1" if enabled else "0")

    def _post_popup_with_info(self, device: str) -> None:
        self._query_device_info(device)
        self._get_device_model(device)
        self.post("new_device", device)

    def _show_install_apk_popup(self, device: str) -> None:
        if self._exiting or not device or device in self._prompted_devices:
            return
        if device not in self._device_info_cache:
            # Query device API/model off the UI thread first so the popup never stalls Tk.
            threading.Thread(target=self._post_popup_with_info, args=(device,), daemon=True).start()
            return
        self._prompted_devices.add(device)
        api, ver = self._device_info_cache[device]
        recommended = "modern" if api >= 23 else "legacy"
        t = self._pc_theme()

        dlg = tk.Toplevel(self.root)
        dlg.title("New Android Device Detected")
        dlg.configure(bg=t["bg"])
        dlg.resizable(False, False)
        dlg.transient(self.root)
        dlg.grab_set()
        apply_dwm_titlebar_theme(dlg, t["bg"], t["border"], t["text"])

        w, h = 440, 290
        self.root.update_idletasks()
        px = self.root.winfo_x() + (self.root.winfo_width() - w) // 2
        py = self.root.winfo_y() + (self.root.winfo_height() - h) // 2
        dlg.geometry(f"{w}x{h}+{max(0, px)}+{max(0, py)}")

        wrap = tk.Frame(dlg, bg=t["bg"])
        wrap.pack(fill="both", expand=True, padx=20, pady=18)

        tk.Label(wrap, text="NEW DEVICE DETECTED", bg=t["bg"], fg=t["accent"], font=("Segoe UI", 9, "bold"), anchor="w").pack(fill="x")
        tk.Label(wrap, text=f"{self._format_device_label(device)}  (Android {ver}, API {api})", bg=t["bg"], fg=t["text"], font=("Segoe UI", 11, "bold"), anchor="w", wraplength=395).pack(fill="x", pady=(2, 6))
        tk.Label(
            wrap,
            text="Which PcDashboard viewer APK would you like to install? You can always install or switch versions later from Menu \u2192 Install APK.",
            bg=t["bg"], fg=t["sub"], font=("Segoe UI", 9), wraplength=395, justify="left", anchor="w",
        ).pack(fill="x", pady=(0, 14))

        def choose(variant: str) -> None:
            dlg.destroy()
            self._mark_device_known(device)
            self._install_apk_async(device, variant, launch_after=True)

        def skip() -> None:
            dlg.destroy()
            self._mark_device_known(device)
            self.message_var.set("APK install skipped. You can install anytime from Menu \u2192 Install APK.")

        m_label = "Install Android 6+ (Modern)" + ("  \u2022  Recommended" if recommended == "modern" else "")
        l_label = "Install Android 4.4\u20135.x (Legacy)" + ("  \u2022  Recommended" if recommended == "legacy" else "")

        RoundedButton(
            wrap, text=m_label, command=lambda: choose("modern"),
            bg_parent=t["bg"],
            fill=t["accent"] if recommended == "modern" else t["card_alt"],
            hover_fill=self._hover_fill_for(t["accent"] if recommended == "modern" else t["card_alt"], t),
            fg=t["accent_text"] if recommended == "modern" else t["text"],
            border="" if recommended == "modern" else t["border"],
            hover_border=t["accent"],
            radius=10, height=38, font=("Segoe UI", 9, "bold"),
        ).pack(fill="x", pady=(0, 8))

        RoundedButton(
            wrap, text=l_label, command=lambda: choose("legacy"),
            bg_parent=t["bg"],
            fill=t["accent"] if recommended == "legacy" else t["card_alt"],
            hover_fill=self._hover_fill_for(t["accent"] if recommended == "legacy" else t["card_alt"], t),
            fg=t["accent_text"] if recommended == "legacy" else t["text"],
            border="" if recommended == "legacy" else t["border"],
            hover_border=t["accent"],
            radius=10, height=38, font=("Segoe UI", 9, "bold"),
        ).pack(fill="x", pady=(0, 8))

        RoundedButton(
            wrap, text="Skip for now", command=skip,
            bg_parent=t["bg"], fill=t["card"],
            hover_fill=self._hover_fill_for(t["card"], t),
            fg=t["sub"], border=t["border"], hover_border=t["accent"],
            radius=10, height=32, font=("Segoe UI", 9),
        ).pack(fill="x")

        dlg.protocol("WM_DELETE_WINDOW", skip)

    def _install_apk_async(self, device: str, variant: str, launch_after: bool = False) -> None:
        if not device or self._apk_installing:
            return
        apk_path = self.viewer_apk_modern if variant == "modern" else self.viewer_apk_legacy
        pkg_name = "com.pcdashboard.viewer.modern" if variant == "modern" else "com.pcdashboard.viewer.legacy"
        if not apk_path.is_file():
            messagebox.showerror(APP_NAME, f"APK file not found:\n{apk_path}")
            return
        self._apk_installing = True
        self._apk_status_var.set(f"Installing {apk_path.name} on {device}...")
        self.message_var.set(f"Installing {apk_path.name}...")
        if self._current_page == "install_apk":
            self._show_page("install_apk")

        def worker():
            try:
                install = run_capture([str(self.adb), "-s", device, "install", "-r", str(apk_path)], timeout=90)
                out_low = (install.stdout + "\n" + install.stderr).lower()
                if install.returncode != 0 and (
                    "inconsistent certificates" in out_low
                    or "signatures do not match" in out_low
                    or "update incompatible" in out_low
                ):
                    run_capture([str(self.adb), "-s", device, "uninstall", pkg_name], timeout=30)
                    install = run_capture([str(self.adb), "-s", device, "install", str(apk_path)], timeout=90)
                if install.returncode != 0 or "success" not in (install.stdout + "\n" + install.stderr).lower():
                    raise RuntimeError((install.stdout + "\n" + install.stderr).strip() or "APK installation failed.")
                self.viewer_package = pkg_name
                self._mark_device_known(device)
                if launch_after:
                    run_capture([
                        str(self.adb), "-s", device, "shell", "am", "start",
                        "-n", f"{pkg_name}/com.pcdashboard.viewer.MainActivity",
                    ], timeout=15)
                self.post("apk_done", f"OK|Installed {apk_path.name} on {self._format_device_label(device)}.")
            except Exception as exc:
                self.post("apk_done", f"ERR|{exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _build_about_page(self, t: dict) -> None:
        tk.Label(
            self.body_frame, text="ABOUT", bg=t["bg"], fg=t["text"],
            font=("Segoe UI", 13, "bold"), anchor="w",
        ).pack(fill="x", pady=(2, 8))

        card = RoundedCard(self.body_frame, t["bg"], t["card"], t["border"], radius=14, pad=18)
        card.pack(fill="x")
        inner = card.inner

        tk.Label(inner, text=APP_NAME, bg=t["card"], fg=t["text"], font=("Segoe UI", 19, "bold"), anchor="w").pack(fill="x")
        build_kind = "Installed Edition" if self.installed else "Portable Edition"
        tk.Label(
            inner, text=f"{APP_SUBTITLE}  \u00b7  v{APP_VERSION}  \u00b7  {build_kind}",
            bg=t["card"], fg=t["sub"], font=("Segoe UI", 9), anchor="w",
        ).pack(fill="x", pady=(2, 12))

        tk.Label(
            inner,
            text=(
                "PcDashboard is a lightweight Windows PC monitoring companion designed to "
                "turn an Android phone or tablet (including Android 4.4+) into a dedicated "
                "external display over USB ADB only \u2014 no Wi-Fi, Bluetooth, or LAN required.\n\n"
                "Features dynamic CPU/GPU detection, LibreHardwareMonitor sensor snapshots, "
                "native WinRT Spotify Now Playing with interactive playback controls, "
                "8 customizable themes with the Baobao Dynamic Temp-Aware companion, "
                "and minimal CPU/SSD overhead."
            ),
            bg=t["card"], fg=t["text"], font=("Segoe UI", 9),
            justify="left", anchor="w", wraplength=560,
        ).pack(fill="x", pady=(0, 14))

        tk.Frame(inner, bg=t["divider"], height=1).pack(fill="x", pady=(0, 12))

        tk.Label(inner, text="GITHUB REPOSITORY", bg=t["card"], fg=t["muted"],
                 font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x")
        link = tk.Label(inner, text=REPO_URL, bg=t["card"], fg=t["accent"],
                        font=("Segoe UI", 9, "underline"), anchor="w", cursor="hand2")
        link.pack(fill="x", pady=(2, 10))
        link.bind("<Button-1>", lambda _e: webbrowser.open(REPO_URL))

        RoundedButton(
            inner, text="Check for Updates",
            command=lambda: webbrowser.open(RELEASES_URL),
            bg_parent=t["card"], fill=t["ctrl_bg"],
            hover_fill=self._hover_fill_for(t["ctrl_bg"], t),
            fg=t["text"], border=t["border"], hover_border=t["accent"],
            radius=10, width=165, height=34, font=("Segoe UI", 9, "bold"),
        ).pack(anchor="w", pady=(0, 10))

        tk.Label(inner, text="Developed by Auritra Bose  \u00b7  GitHub: Arbose25",
                 bg=t["card"], fg=t["sub"], font=("Segoe UI", 9), anchor="w").pack(fill="x")

    # ------------------------------------------------------------------
    # SETTINGS & THEME HANDLERS
    # ------------------------------------------------------------------

    def _set_setting(self, key: str, value) -> None:
        self.settings[key] = value
        save_settings(self.settings)
        self.message_var.set("Settings saved and applied.")

    def _select_android_theme(self, key: str) -> None:
        if key not in self.themes:
            return
        self.settings["android_theme"] = key
        if self.settings["sync_themes"]:
            self.settings["pc_theme"] = key
        save_settings(self.settings)
        self.message_var.set(f'Theme applied: {self.themes[key]["name"]}.')
        self._render_shell()

    def _on_sync_themes_toggle(self, sync: bool) -> None:
        self.settings["sync_themes"] = bool(sync)
        if sync:
            self.settings["pc_theme"] = self.settings["android_theme"]
        save_settings(self.settings)
        self._render_shell()

    def _on_baobao_toggle(self, enabled: bool) -> None:
        self.settings["baobao_enabled"] = bool(enabled)
        save_settings(self.settings)
        self.message_var.set("Baobao companion " + ("enabled." if enabled else "disabled."))

    def _pick_temp_color(self, key: str, label: str) -> None:
        chosen = colorchooser.askcolor(color=self.settings[key], title=f"Select {label} Color")
        if chosen and chosen[1]:
            self.settings[key] = chosen[1].upper()
            save_settings(self.settings)
            self._render_shell()

    def _save_dropdown_settings(self) -> None:
        raw_iv = self.interval_var.get().rstrip("s")
        try:
            self.settings["refresh_seconds"] = max(2, min(30, int(raw_iv)))
        except ValueError:
            self.settings["refresh_seconds"] = 5
        self.settings["temp_unit"] = "F" if "F" in self.temp_unit_var.get() else "C"
        save_settings(self.settings)
        self.message_var.set("Settings saved and applied.")

    def _on_startup_toggle(self, desired: bool) -> None:
        if not self.installed:
            return
        ok, msg = set_startup_task_enabled(desired)
        if not ok:
            if hasattr(self, "startup_switch"):
                self.startup_switch.set(not desired)
            messagebox.showerror(APP_NAME, msg)
        else:
            self.startup_enabled = desired
            self.message_var.set(msg)

    def _reset_settings(self) -> None:
        self.settings = dict(DEFAULT_SETTINGS)
        self.interval_var.set(f'{self.settings["refresh_seconds"]}s')
        self.temp_unit_var.set("\u00b0C")
        save_settings(self.settings)
        self.message_var.set("Settings reset to defaults.")
        self._render_shell()

    def _open_app_folder(self) -> None:
        try:
            os.startfile(ROOT)
        except Exception as exc:
            messagebox.showerror(APP_NAME, str(exc))

    def _on_device_selected(self, _e=None) -> None:
        if self.device_combo is not None:
            self.selected_device = self._resolve_selected_serial()

    # ------------------------------------------------------------------
    # STATUS HELPERS & TRAY
    # ------------------------------------------------------------------

    def _apply_dot_color(self, key: str, state: str, t: dict) -> None:
        dot = self.status_dots.get(key)
        if not dot:
            return
        colors = {"active": t["accent"], "working": t["sub"], "idle": t["muted"], "warn": t["sub"]}
        dot.configure(fg=colors.get(state, t["muted"]))

    def _set_dot(self, key: str, state: str) -> None:
        self.dot_states[key] = state
        self._apply_dot_color(key, state, self._pc_theme())

    def _set_pill(self, text: str, active: bool = False) -> None:
        self.pill_text = text
        self._pill_active = active
        self._draw_pill()

    def _on_unmap(self, event) -> None:
        if self._exiting or not self._tray_available:
            return
        if not self.settings.get("minimize_to_tray", False):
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
                        self.start_button.set_state("normal")
                    self._set_pill("ERROR", active=False)
                    self._set_dot("monitor", "idle")
                    messagebox.showerror(APP_NAME, message)
                elif kind == "started":
                    self.starting = False
                    self.running = True
                    if self.start_button and self.start_button.winfo_exists():
                        self.start_button.set_state("disabled")
                    if self.stop_button and self.stop_button.winfo_exists():
                        self.stop_button.set_state("normal")
                    self.status_vars["monitor"].set("Running")
                    self.status_vars["android"].set("Dashboard opened")
                    self._set_dot("monitor", "active")
                    self._set_dot("android", "active")
                    self._set_pill("RUNNING", active=True)
                    self.message_var.set("PC monitoring and Android dashboard are running.")
                elif kind == "apk_done":
                    self._apk_installing = False
                    status_tag, detail = message.split("|", 1)
                    self._apk_status_var.set(detail)
                    self.message_var.set(detail)
                    if status_tag == "ERR":
                        messagebox.showerror(APP_NAME, detail)
                    if self._current_page == "install_apk":
                        self._show_page("install_apk")
                elif kind == "startup_state":
                    self.startup_enabled = (message == "1")
                    if self._current_page == "settings" and hasattr(self, "startup_switch"):
                        try:
                            self.startup_switch.set(self.startup_enabled, animate=False)
                        except Exception:
                            pass
                elif kind == "devices_result":
                    self._refresh_in_flight = False
                    self._apply_devices_result(message)
                elif kind == "open_android_err":
                    messagebox.showerror(APP_NAME, message)
                elif kind == "new_device":
                    self._show_install_apk_popup(message)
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
                self.stop_button.set_state("disabled")
            if self.start_button and self.start_button.winfo_exists():
                self.start_button.set_state("normal")
            self.post("message", "The monitoring script stopped. Check monitor.log for details.")
        # Slow polling down while hidden to tray to minimize idle CPU usage.
        self.root.after(1200 if self._hidden_to_tray else 400, self._process_events)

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
        if self._refresh_in_flight:
            return
        self._refresh_in_flight = True
        threading.Thread(target=self._refresh_devices_worker, daemon=True).start()

    def _refresh_devices_worker(self) -> None:
        try:
            if not self._adb_server_started:
                run_capture([str(self.adb), "start-server"])
                self._adb_server_started = True
            result = run_capture([str(self.adb), "devices"])
            if result.returncode != 0:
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
            for d in devices:
                self._get_device_model(d)
            payload = json.dumps({"ok": True, "devices": devices, "unauthorized": unauthorized})
        except Exception as exc:
            payload = json.dumps({"ok": False, "error": str(exc)})
        self.post("devices_result", payload)

    def _apply_devices_result(self, payload: str) -> None:
        try:
            info = json.loads(payload)
        except Exception:
            return
        if not info.get("ok"):
            self.status_vars["adb"].set("ADB error")
            self._set_dot("adb", "idle")
            self.message_var.set(str(info.get("error", "ADB error")))
            return
        devices = info.get("devices", [])
        unauthorized = bool(info.get("unauthorized"))
        self.devices_list = devices
        disp_values = [self._format_device_label(d) for d in devices]
        if self.device_combo and self.device_combo.winfo_exists():
            self.device_combo["values"] = disp_values
        if devices:
            chosen = self.selected_device if self.selected_device in devices else devices[0]
            self.selected_device = chosen
            if self.device_combo and self.device_combo.winfo_exists():
                self.device_combo.set(self._format_device_label(chosen))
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
                if chosen not in self.settings.get("known_devices", []) and chosen not in self._prompted_devices:
                    self.root.after(250, lambda d=chosen: self.post("new_device", d))
                else:
                    self.root.after(500, self.start_all)
            elif chosen not in self.settings.get("known_devices", []) and chosen not in self._prompted_devices:
                self.root.after(250, lambda d=chosen: self.post("new_device", d))
        elif unauthorized:
            self.status_vars["adb"].set("USB authorization required")
            self._set_dot("adb", "warn")
            self.message_var.set("Unlock the Android device and accept the USB debugging authorization prompt.")
        else:
            self.status_vars["adb"].set("No device connected")
            self._set_dot("adb", "idle")
        if self._current_page == "install_apk":
            self._show_page("install_apk")

    def _scheduled_device_refresh(self) -> None:
        if not self.running and not self.starting and not self._hidden_to_tray:
            self.refresh_devices()
        self.root.after(10000, self._scheduled_device_refresh)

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
        _assign_proc_to_job(self.lhm_proc)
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

    def _select_viewer_apk(self, device: str) -> tuple[Path, str]:
        android_api, _ = self._query_device_info(device)
        if android_api >= 23:
            return self.viewer_apk_modern, "com.pcdashboard.viewer.modern"
        return self.viewer_apk_legacy, "com.pcdashboard.viewer.legacy"

    def start_all(self) -> None:
        if self.running or self.starting:
            return
        self.selected_device = self._resolve_selected_serial()
        device = self.selected_device.strip()
        if not device:
            messagebox.showwarning(APP_NAME, "Connect and authorize an Android device first, then press Refresh.")
            return
        missing = [str(p) for p in (self.monitor_script, self.adb) if not p.is_file()]
        if missing:
            messagebox.showerror(APP_NAME, "Required files are missing:\n" + "\n".join(missing))
            return
        self.starting = True
        if self.start_button and self.start_button.winfo_exists():
            self.start_button.set_state("disabled")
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

            selected_viewer, self.viewer_package = self._select_viewer_apk(device)
            if not selected_viewer.is_file():
                raise RuntimeError(f"Missing Android viewer APK: {selected_viewer.name}")

            # Ensure the viewer APK is installed first so its permission-free external files dir exists.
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

            remote_dir = f"/sdcard/Android/data/{self.viewer_package}/files/PCDashboard"
            run_capture([str(self.adb), "-s", device, "shell", "mkdir", "-p", remote_dir], timeout=10)

            env = os.environ.copy()
            env["PCDASHBOARD_ROOT"] = str(ROOT)
            env["PCDASHBOARD_ADB"] = str(self.adb)
            env["PCDASHBOARD_DEVICE"] = device
            env["PCDASHBOARD_ANDROID_PKG"] = self.viewer_package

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
                cwd=os.environ.get("TEMP") or None, env=env, stdout=self.log_handle,
                stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            _assign_proc_to_job(self.monitor_proc)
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
                str(self.html_file), f"{remote_dir}/index.html",
            ], timeout=20)
            if push.returncode != 0:
                raise RuntimeError("Could not transfer index.html to the Android device:\n" + push.stderr)
            self.post("status", "adb|Connected: " + self._format_device_label(device))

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
            self.stop_processes(kill_adb=False)

    def open_android_dashboard(self) -> None:
        device = self._resolve_selected_serial()
        if not device:
            messagebox.showinfo(APP_NAME, "No Android device selected.")
            return

        def worker():
            try:
                if not self.running:
                    _, pkg = self._select_viewer_apk(device)
                    self.viewer_package = pkg
                result = run_capture([
                    str(self.adb), "-s", device, "shell", "am", "start",
                    "-n", self.viewer_package + "/com.pcdashboard.viewer.MainActivity",
                ], timeout=20)
                if result.returncode != 0:
                    self.post("open_android_err", result.stderr or result.stdout)
            except Exception as exc:
                self.post("open_android_err", str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def open_log(self) -> None:
        path = ROOT / "monitor.log"
        if not path.exists():
            path.write_text(f"{APP_NAME} log will appear here.\n", encoding="utf-8")
        os.startfile(path)

    def stop_processes(self, kill_adb: bool = True) -> None:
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

        if self.lhm_proc and self.lhm_proc.poll() is None and self.owns_lhm:
            # Try graceful close first so LibreHardwareMonitor unloads its WinRing0 kernel driver cleanly.
            if os.name == "nt":
                try:
                    run_capture(["taskkill", "/T", "/PID", str(self.lhm_proc.pid)], timeout=4)
                    self.lhm_proc.wait(timeout=2.5)
                except Exception:
                    try:
                        run_capture(["taskkill", "/T", "/F", "/PID", str(self.lhm_proc.pid)], timeout=6)
                    except Exception:
                        self.lhm_proc.terminate()
            else:
                self.lhm_proc.terminate()
            try:
                self.lhm_proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.lhm_proc.kill()
        self.lhm_proc = None
        self.owns_lhm = False

        if kill_adb:
            self._adb_server_started = False
            if self.adb.is_file():
                try:
                    run_capture([str(self.adb), "kill-server"], timeout=5)
                except Exception:
                    pass
            kill_processes_in_root()
            time.sleep(0.2)
            # Final sweep catches any racing adb.exe or child helper spawning during shutdown.
            kill_processes_in_root()

    def stop_all(self) -> None:
        self.stop_processes(kill_adb=True)
        self.running = False
        self.starting = False
        if self.start_button and self.start_button.winfo_exists():
            self.start_button.set_state("normal")
        if self.stop_button and self.stop_button.winfo_exists():
            self.stop_button.set_state("disabled")
        self.status_vars["monitor"].set("Stopped")
        self.status_vars["android"].set("Stopped")
        self.status_vars["lhm"].set("Stopped")
        self._set_dot("monitor", "idle")
        self._set_dot("android", "idle")
        self._set_dot("lhm", "idle")
        self._set_pill("IDLE", active=False)
        self.message_var.set(f"{APP_NAME} stopped.")

    def close(self, confirm: bool = True) -> None:
        if confirm and (self.running or self.starting):
            if not messagebox.askyesno(APP_NAME, "Stop monitoring and exit?"):
                return
        self._exiting = True
        self.tray.stop()
        self.stop_processes(kill_adb=True)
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
        messagebox.showinfo(APP_NAME, f"{APP_NAME} is already running.")
        temp.destroy()
        return
    autostart_launch = "--autostart" in sys.argv[1:]
    root = tk.Tk()
    DashboardApp(root, autostart_launch=autostart_launch)
    root.mainloop()


if __name__ == "__main__":
    main()
