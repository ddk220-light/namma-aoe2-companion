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


def auto_enter_password(password: str, timeout: float = 60.0) -> tuple[bool, str]:
    """Wait for AoE2: DE's password prompt via WinOCR, enter the password, and confirm.

    Safe across any resolution/ultrawide/DPI: locates the modal text and OK/Confirm
    button via WinOCR, never types blindly, and aborts immediately if already in lobby.
    """
    if sys.platform != "win32":
        return False, "autotype_windows_only"
    if not password:
        return False, "empty_password"
    try:
        import pyautogui
        import win32con
        import win32gui
        from . import game_state, screen_ocr
    except ImportError as e:
        return False, f"missing_dep:{e}"

    game_state.ensure_dpi_aware()
    deadline = time.monotonic() + timeout
    time.sleep(1.5)

    while time.monotonic() < deadline:
        info = game_state.get_aoe2_window_info()
        if not info["running"] or info["minimized"]:
            time.sleep(0.6)
            continue
        if not info["foreground"] and info.get("hwnd"):
            try:
                win32gui.ShowWindow(info["hwnd"], win32con.SW_RESTORE)
                win32gui.SetForegroundWindow(info["hwnd"])
                time.sleep(0.25)
            except Exception:
                pass
            info = game_state.get_aoe2_window_info()
            if not info["foreground"]:
                time.sleep(0.5)
                continue

        hits, rect = screen_ocr.ocr_aoe2_screen()
        if not hits or not rect:
            time.sleep(0.6)
            continue

        # Already inside the lobby? Stop immediately — no password needed.
        if screen_ocr.find_text(hits, "leave lobby", "i'm ready", "game settings"):
            log.info("Already in lobby screen; skipping password entry.")
            return True, "already_in_lobby"

        # Ignore Create Lobby modal ("Set Password") and Lobby Browser filter checkbox.
        if screen_ocr.find_text(hits, "set password", "lobby name"):
            time.sleep(0.8)
            continue

        pw_hit = screen_ocr.find_text(hits, "enter password", "lobby password", "password")
        ok_hit = screen_ocr.find_text(hits, "confirm", "join", "ok", exact=True)
        cancel_hit = screen_ocr.find_text(hits, "cancel", exact=True)

        # Confirm this is a modal dialog (has Password + OK/Confirm/Cancel button nearby).
        if pw_hit and (ok_hit or cancel_hit):
            # Ignore Lobby Browser top filter bar ("Password" next to "Full Lobbies").
            if screen_ocr.find_text(hits, "full lobbies") and not screen_ocr.find_text(hits, "enter password"):
                time.sleep(0.6)
                continue

            btn_y = ok_hit.cy if ok_hit else cancel_hit.cy
            # Input box sits vertically between the Password title/label and OK/Cancel buttons,
            # centered horizontally on the modal (or directly right of the Password label).
            if btn_y > pw_hit.cy + 30:
                input_x = pw_hit.cx
                input_y = (pw_hit.cy + btn_y) // 2
            else:
                input_x = pw_hit.right + 100
                input_y = pw_hit.cy

            log.info(
                "Password modal detected (%r); clicking input (%d,%d) and submitting.",
                pw_hit.text, input_x, input_y,
            )
            try:
                pyautogui.click(input_x, input_y)
                time.sleep(0.15)
                pyautogui.hotkey("ctrl", "a")
                pyautogui.press("backspace")
                time.sleep(0.08)
                pyautogui.write(password, interval=0.04)
                time.sleep(0.15)
                if ok_hit:
                    pyautogui.click(ok_hit.cx, ok_hit.cy)
                else:
                    pyautogui.press("enter")
                time.sleep(1.5)
                # Verify modal closed.
                after_hits, _ = screen_ocr.ocr_aoe2_screen()
                if not screen_ocr.find_text(after_hits, "enter password"):
                    return True, "submitted"
            except Exception as e:
                return False, str(e)

        time.sleep(0.6)

    return False, "password_modal_not_detected_timeout"


# Backwards-compatible alias
experimental_autotype_password = auto_enter_password
