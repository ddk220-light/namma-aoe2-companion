"""Phase 2 designated-host lobby creation state machine (OCR-driven, DPI- & ultrawide-safe).

Calibrated live against Steam AoE2: DE (including 125% DPI scaling & 2752x1152 ultrawide).
Works on any resolution or aspect ratio by locating UI labels via Windows built-in OCR
inside the AoE2: DE client rectangle and anchoring inputs to observed value labels.
"""
from __future__ import annotations

import logging
import sys
import time
from dataclasses import dataclass

from . import game_state, launcher, screen_ocr

log = logging.getLogger("namma.host_macro")


@dataclass
class HostRequest:
    lobby_name: str
    password: str
    server_region: str = "Central India"  # "Central India" | "Korea Central"
    map_name: str | None = None
    player_count: int = 8


def _focus_aoe2(timeout: float = 20.0) -> bool:
    """Ensure AoE2: DE is running, DPI-aware coords active, and focused."""
    game_state.ensure_dpi_aware()
    win = game_state.get_aoe2_window_info()
    if not win["running"]:
        log.info("AoE2: DE not running — launching via Steam")
        launcher.launch_aoe2_steam()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        win = game_state.get_aoe2_window_info()
        if win["running"] and not win["minimized"]:
            if not win["foreground"] and sys.platform == "win32" and win.get("hwnd"):
                try:
                    import win32con
                    import win32gui
                    win32gui.ShowWindow(win["hwnd"], win32con.SW_RESTORE)
                    win32gui.SetForegroundWindow(win["hwnd"])
                except Exception:
                    pass
            time.sleep(0.25)
            win = game_state.get_aoe2_window_info()
            if win["foreground"]:
                return True
        time.sleep(0.5)
    return False


def _click(x: int, y: int, dry_run: bool = False, label: str = "") -> None:
    if dry_run:
        log.info("[DRY-RUN] Would click (%d, %d) %s", x, y, label)
        return
    import pyautogui
    log.info("Clicking (%d, %d) %s", x, y, label)
    pyautogui.moveTo(x, y, duration=0.12)
    pyautogui.click()


def _replace_field_text(x: int, y: int, value: str, dry_run: bool = False, label: str = "") -> None:
    if dry_run:
        log.info("[DRY-RUN] Would type %r at (%d, %d) %s", value, x, y, label)
        return
    import pyautogui
    _click(x, y, dry_run=False, label=label)
    time.sleep(0.15)
    pyautogui.hotkey("ctrl", "a")
    pyautogui.press("backspace")
    time.sleep(0.08)
    pyautogui.write(value, interval=0.03)


def _find_value_column_x(hits: list[screen_ocr.TextHit], client_rect: tuple[int, int, int, int]) -> int:
    """Anchor the Create Lobby input column X from observed right-side values."""
    anchors = []
    for pat in ("default", "none", "unranked", "public", "definitive set"):
        h = screen_ocr.find_text(hits, pat)
        if h:
            anchors.append(h.x)
    if anchors:
        # Click slightly right of the value text's left edge, comfortably inside the box.
        return int(sorted(anchors)[len(anchors) // 2]) + 45
    sx, _sy, cw, _ch = client_rect
    return sx + int(cw * 0.54)


def _find_host_game_point(hits: list[screen_ocr.TextHit]) -> tuple[int, int] | None:
    """Locate 'HOST GAME' on the Multiplayer modal (with RESTORE GAME/CANCEL offset fallback)."""
    host_btn = screen_ocr.find_text(hits, "host game")
    if host_btn:
        return host_btn.cx, host_btn.cy
    restore = screen_ocr.find_text(hits, "restore game")
    cancel = screen_ocr.find_text(hits, "cancel")
    if restore and cancel and cancel.cy > restore.cy:
        dy = cancel.cy - restore.cy
        return restore.cx, restore.cy - int(round(dy * 1.1))
    return None


def _wait_for_any(patterns: tuple[str, ...], timeout: float = 12.0, poll: float = 0.7):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        hits, rect = screen_ocr.ocr_aoe2_screen()
        found = screen_ocr.find_text(hits, *patterns)
        if found:
            return found, hits, rect
        time.sleep(poll)
    return None, [], None


def _select_server_region(dd_x: int, dd_y: int, server_region: str, *, dry_run: bool = False) -> bool:
    """Open Server dropdown and select ``server_region`` (space-insensitive, scrolls if needed)."""
    _click(dd_x, dd_y, dry_run=dry_run, label=f"Server dropdown ({server_region})")
    if dry_run:
        return True
    import pyautogui

    time.sleep(0.45)
    target = server_region.replace(" ", "").lower()

    for attempt in range(8):
        hits, _ = screen_ocr.ocr_aoe2_screen()
        # Only inspect hits BELOW the dropdown trigger so we don't match Connection Quality list.
        below = [h for h in hits if h.cy > dd_y + 10 and abs(h.x - dd_x) < 220]
        opt = screen_ocr.find_text(below, target)
        if opt:
            _click(opt.cx, opt.cy, label=f"Server={opt.text}")
            time.sleep(0.25)
            return True
        if attempt < 7:
            pyautogui.moveTo(dd_x, dd_y + 55, duration=0.05)
            pyautogui.scroll(-240)
            time.sleep(0.35)
    log.warning("Server option %r not found in dropdown after scrolling", server_region)
    pyautogui.press("escape")
    return False


def create_lobby(req: HostRequest, *, dry_run: bool = False) -> tuple[bool, str, bytes | None]:
    """Run the full host-lobby macro. Returns ``(ok, detail, optional_aoe2_screenshot)``."""
    if sys.platform != "win32":
        return False, "host_macro_windows_only", None

    if not _focus_aoe2(timeout=20.0):
        return False, "aoe2_not_running_or_not_focused", None

    hits, rect = screen_ocr.ocr_aoe2_screen()
    if not rect:
        return False, "no_client_rect", None

    # Step 1: Reach the Create Lobby modal from Main Menu or Multiplayer modal.
    on_host_modal = screen_ocr.find_text(hits, "lobby name")
    if not on_host_modal:
        host_pt = _find_host_game_point(hits)
        if not host_pt:
            mp_btn = screen_ocr.find_text(hits, "multiplayer")
            if not mp_btn:
                shot = game_state.capture_aoe2_client_jpeg()
                return False, "step1_menu_not_recognized", shot
            _click(mp_btn.cx, mp_btn.cy, dry_run=dry_run, label="Multiplayer")
            if not dry_run:
                deadline = time.monotonic() + 12.0
                while time.monotonic() < deadline and not host_pt:
                    time.sleep(0.7)
                    hits, rect = screen_ocr.ocr_aoe2_screen()
                    host_pt = _find_host_game_point(hits)
                if not host_pt:
                    shot = game_state.capture_aoe2_client_jpeg()
                    return False, "step2_multiplayer_modal_not_found", shot

        if host_pt:
            _click(host_pt[0], host_pt[1], dry_run=dry_run, label="Host Game")
            if not dry_run:
                on_host_modal, hits, rect = _wait_for_any(("lobby name",), timeout=10.0)
                if not on_host_modal:
                    shot = game_state.capture_aoe2_client_jpeg()
                    return False, "step3_host_modal_not_found", shot

    if dry_run:
        log.info("[DRY-RUN] Detected %d OCR labels on screen (rect=%s)", len(hits), rect)
        return True, f"dry_run_ok ({len(hits)} labels)", None

    # Step 2: Fill Lobby Name & Password in the aligned value column.
    value_x = _find_value_column_x(hits, rect)
    name_lbl = screen_ocr.find_text(hits, "lobby name")
    if name_lbl:
        _replace_field_text(value_x, name_lbl.cy, req.lobby_name, label="Lobby Name")

    pw_lbl = screen_ocr.find_text(hits, "set password", "password")
    if pw_lbl and req.password:
        _replace_field_text(value_x, pw_lbl.cy, req.password, label="Set Password")

    # Step 3: Select dynamic Server region ("centralindia" or "koreacentral").
    srv_lbl = screen_ocr.find_text(hits, "server")
    if srv_lbl and req.server_region:
        _select_server_region(value_x, srv_lbl.cy, req.server_region)

    # Step 4: Click Create Lobby.
    hits, rect = screen_ocr.ocr_aoe2_screen()
    create_btn = screen_ocr.find_text(hits, "create lobby")
    if not create_btn:
        shot = game_state.capture_aoe2_client_jpeg()
        return False, "step4_create_button_not_found", shot
    _click(create_btn.cx, create_btn.cy, label="Create Lobby")
    return True, "created", None
