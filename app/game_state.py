"""Steam AoE2: DE window, display-mode, replay-activity, and safe capture helpers."""
from __future__ import annotations

import io
import os
import sys
import time
from pathlib import Path

AOE2_EXE_NAME = "AoE2DE_s.exe"
AOE2_WINDOW_TITLES = ("Age of Empires II: Definitive Edition",)
MAX_SCREENSHOT_BYTES = 250 * 1024  # ~250 KB target for diagnostics
RECORD_ACTIVE_SECONDS = 60

_dpi_initialized = False


def ensure_dpi_aware() -> None:
    """Make Win32 rects, mss capture, OCR boxes, and pyautogui clicks share one coordinate space."""
    global _dpi_initialized
    if _dpi_initialized or sys.platform != "win32":
        return
    _dpi_initialized = True
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
    except Exception:
        try:
            import ctypes
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def find_savegame_dirs() -> list[Path]:
    """Return candidate Steam AoE2: DE savegame directories for the current user."""
    roots = [
        Path.home() / "Games" / "Age of Empires 2 DE",
    ]
    userprofile = os.environ.get("USERPROFILE")
    if userprofile:
        roots.append(Path(userprofile) / "Games" / "Age of Empires 2 DE")
    seen = []
    for root in roots:
        if not root.exists():
            continue
        for sub in root.iterdir():
            sg = sub / "savegame"
            if sg.is_dir() and sg not in seen:
                seen.append(sg)
    return seen


def is_record_file_active(max_age_seconds: int = RECORD_ACTIVE_SECONDS) -> bool:
    """True when the newest .aoe2record file was modified within ``max_age_seconds``.

    AoE2: DE flushes the active match replay continuously during gameplay, so
    this reliably catches ranked/custom matches the bot doesn't know about.
    """
    now = time.time()
    for sg in find_savegame_dirs():
        try:
            for rec in sg.glob("*.aoe2record"):
                try:
                    if (now - rec.stat().st_mtime) <= max_age_seconds:
                        return True
                except OSError:
                    continue
        except OSError:
            continue
    return False


def get_aoe2_window_info() -> dict:
    """Return best-effort snapshot of AoE2: DE window state on Windows."""
    info = {
        "running": False,
        "foreground": False,
        "minimized": False,
        "hwnd": None,
        "client_rect": None,  # (left, top, width, height) in screen pixels
        "display_mode": "unknown",
    }
    if sys.platform != "win32":
        return info
    ensure_dpi_aware()
    try:
        import win32gui
        import win32process
        import win32api
        import win32con
    except ImportError:
        return info

    fg_hwnd = win32gui.GetForegroundWindow()
    matched = []

    def _enum(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        title = win32gui.GetWindowText(hwnd) or ""
        if any(t.lower() == title.lower() for t in AOE2_WINDOW_TITLES):
            matched.append(hwnd)

    try:
        win32gui.EnumWindows(_enum, None)
    except Exception:
        return info

    if not matched:
        return info

    hwnd = matched[0]
    info["running"] = True
    info["hwnd"] = hwnd
    info["foreground"] = (hwnd == fg_hwnd)
    info["minimized"] = bool(win32gui.IsIconic(hwnd))
    if info["minimized"]:
        return info

    try:
        left, top, right, bottom = win32gui.GetClientRect(hwnd)
        sx, sy = win32gui.ClientToScreen(hwnd, (left, top))
        ex, ey = win32gui.ClientToScreen(hwnd, (right, bottom))
        w, h = max(0, ex - sx), max(0, ey - sy)
        info["client_rect"] = (sx, sy, w, h)

        style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
        has_caption = bool(style & win32con.WS_CAPTION)
        mon = win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST)
        mon_rect = win32api.GetMonitorInfo(mon)["Monitor"]
        mw = mon_rect[2] - mon_rect[0]
        mh = mon_rect[3] - mon_rect[1]
        if has_caption:
            info["display_mode"] = "windowed"
        elif w >= mw and h >= mh:
            info["display_mode"] = "borderless_or_fullscreen"
        else:
            info["display_mode"] = "borderless"
    except Exception:
        pass
    return info


def capture_aoe2_client_jpeg(max_bytes: int = MAX_SCREENSHOT_BYTES) -> bytes | None:
    """Capture ONLY the AoE2: DE client area, ONLY when AoE2 is the foreground window.

    Never captures taskbar, browser tabs, or other apps.
    """
    win = get_aoe2_window_info()
    if not win["running"] or not win["foreground"] or win["minimized"]:
        return None
    rect = win.get("client_rect")
    if not rect or rect[2] < 200 or rect[3] < 200:
        return None

    try:
        import mss
        from PIL import Image
    except ImportError:
        return None

    left, top, width, height = rect
    try:
        with mss.mss() as sct:
            raw = sct.grab({"left": left, "top": top, "width": width, "height": height})
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        # Downscale wide captures for compact diagnostics while keeping UI readable.
        if img.width > 1280:
            ratio = 1280 / img.width
            img = img.resize((1280, max(1, int(img.height * ratio))))
        for quality in (75, 60, 45):
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality, optimize=True)
            data = buf.getvalue()
            if len(data) <= max_bytes:
                return data
        return None
    except Exception:
        return None


def system_display_context() -> dict:
    ctx = {"aoe2": get_aoe2_window_info()}
    ctx["aoe2"].pop("hwnd", None)
    ctx["record_active"] = is_record_file_active()
    if sys.platform == "win32":
        try:
            import ctypes
            user32 = ctypes.windll.user32
            ctx["screen"] = f"{user32.GetSystemMetrics(0)}x{user32.GetSystemMetrics(1)}"
            ctx["monitor_count"] = user32.GetSystemMetrics(80)
            try:
                ctx["dpi"] = user32.GetDpiForSystem()
            except Exception:
                pass
        except Exception:
            pass
    return ctx
