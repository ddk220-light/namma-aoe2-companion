"""Steam AoE2: DE launcher, lobby deep-link join, and password handling."""
from __future__ import annotations

import logging
import os
import sys
import time
import webbrowser

log = logging.getLogger("namma.launcher")


def launch_aoe2_protocol(game_id: int) -> bool:
    """Open ``aoe2de://0/<game_id>`` on Windows (Steam AoE2: DE)."""
    url = f"aoe2de://0/{int(game_id)}"
    log.info("Opening %s", url)
    try:
        if sys.platform == "win32":
            os.startfile(url)  # noqa: S606
        else:
            webbrowser.open(url)
        return True
    except Exception as e:
        log.error("Failed to open %s: %s", url, e)
        return False


def launch_aoe2_steam() -> bool:
    """Pre-launch Steam AoE2: DE (AppID 813780)."""
    url = "steam://rungameid/813780"
    try:
        if sys.platform == "win32":
            os.startfile(url)  # noqa: S606
        else:
            webbrowser.open(url)
        return True
    except Exception as e:
        log.error("Failed to launch Steam AoE2: %s", e)
        return False


def copy_to_clipboard(text: str, app=None) -> bool:
    """Copy text to the Windows clipboard (uses Qt clipboard when available)."""
    if not text:
        return False
    try:
        if app is not None:
            app.clipboard().setText(text)
            return True
    except Exception as e:
        log.warning("Qt clipboard copy failed: %s", e)
    if sys.platform == "win32":
        try:
            import win32clipboard
            win32clipboard.OpenClipboard()
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(text)
            win32clipboard.CloseClipboard()
            return True
        except Exception as e:
            log.warning("win32 clipboard copy failed: %s", e)
    return False


def experimental_autotype_password(password: str, delay_seconds: float = 5.0) -> tuple[bool, str]:
    """Best-effort experimental password typing (gated by remote kill switch)."""
    if sys.platform != "win32":
        return False, "autotype_windows_only"
    if not password:
        return False, "empty_password"
    try:
        import pyautogui
        from .game_state import get_aoe2_window_info
    except ImportError as e:
        return False, f"missing_dep:{e}"

    deadline = time.monotonic() + delay_seconds + 20.0
    time.sleep(delay_seconds)
    while time.monotonic() < deadline:
        info = get_aoe2_window_info()
        if info["running"] and info["foreground"] and not info["minimized"]:
            try:
                pyautogui.write(password, interval=0.04)
                pyautogui.press("enter")
                return True, "typed"
            except Exception as e:
                return False, str(e)
        time.sleep(0.5)
    return False, "aoe2_not_foreground_timeout"
