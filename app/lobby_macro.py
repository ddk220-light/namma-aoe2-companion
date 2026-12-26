"""Phase 2/3 lobby-screen helpers: Game ID read, standard settings preset, Team & Color cycling.

Calibrated live against Steam AoE2: DE (Windowed, 125% DPI, 2752x1152 ultrawide).
Uses OCR headers/labels only — zero hardcoded screen coordinates.
"""
from __future__ import annotations

import logging
import re
import time

from . import game_state, screen_ocr

log = logging.getLogger("namma.lobby_macro")

# Exact standard Namma preset captured from live lobby screenshot.
STANDARD_CHECKBOXES = {
    # Team Settings
    "lock teams": True,
    "team together": False,
    "team positions": False,
    "shared exploration": True,
    "handicap": False,
    # Advanced Settings
    "lock speed": True,
    "allow cheats": False,
    "turbo mode": False,
    "full tech tree": False,
    "empire wars mode": False,
    "sudden death mode": False,
    "regicide mode": False,
    "antiquity mode": False,
    "record game": True,
}

# Exact AoE2: DE player color RGB values measured live on Steam AoE2: DE.
AOE2_COLOR_RGB = {
    1: (93, 129, 233),   # Blue
    2: (238, 3, 2),      # Red
    3: (3, 246, 1),      # Green
    4: (244, 243, 1),    # Yellow
    5: (3, 245, 244),    # Cyan
    6: (239, 153, 236),  # Purple
    7: (159, 157, 157),  # Grey
    8: (231, 135, 2),    # Orange
}

# Exact standard Game Settings dropdowns (order matters: Game Mode & Victory first
# because Victory=Last Man Standing hides Lock Teams and locks Team Positions!).
STANDARD_DROPDOWNS = [
    ("game mode", "Random Map"),
    ("victory", "Standard"),
    ("map size", None),  # dynamically Large (8 player) or Medium (6 player)
    ("ai difficulty", "Standard"),
    ("resources", "Standard"),
    ("population", "200"),
    ("game speed", "Normal"),
    ("reveal map", "Normal"),
    ("starting age", "Standard"),
    ("ending age", "Standard"),
    ("treaty length", "None"),
]

_GAME_ID_RE = re.compile(r"(?:game\s*(?:id|10|i0)?[:\s]*)(\d{7,12})", re.IGNORECASE)


def read_game_id_from_hits(hits: list[screen_ocr.TextHit]) -> int | None:
    """Extract the numeric Game ID from lobby-screen OCR (handles 'Game 10:' OCR quirk)."""
    for h in hits:
        m = _GAME_ID_RE.search(h.text or "")
        if m:
            return int(m.group(1))
    return None


def _grab_region_rgb(left: int, top: int, width: int, height: int):
    import mss
    from PIL import Image
    with mss.mss() as sct:
        raw = sct.grab({"left": left, "top": top, "width": width, "height": height})
        return Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")


def _is_checkbox_checked(label_hit: screen_ocr.TextHit) -> bool:
    """Detect AoE2: DE's bright-red checkmark just to the left of a checkbox label."""
    box_size = max(14, label_hit.h)
    bx = max(0, label_hit.x - box_size - 10)
    by = max(0, label_hit.cy - box_size // 2)
    img = _grab_region_rgb(bx, by, box_size, box_size)
    pixels = list(img.getdata())
    red_hits = sum(1 for (r, g, b) in pixels if r >= 150 and g <= 75 and b <= 75)
    return red_hits >= max(3, int(len(pixels) * 0.03))


def _checkbox_click_point(label_hit: screen_ocr.TextHit) -> tuple[int, int]:
    box_size = max(14, label_hit.h)
    return label_hit.x - box_size // 2 - 8, label_hit.cy


def _classify_color_box(cx: int, cy: int) -> int | None:
    """Classify the AoE2 player color (1..8) from the square centered at (cx, cy)."""
    img = _grab_region_rgb(cx - 8, cy - 8, 16, 16)
    pixels = list(img.getdata())
    # Ignore pure dark border / white digit pixels.
    saturated = [(r, g, b) for (r, g, b) in pixels if max(r, g, b) > 70 and not (r > 235 and g > 235 and b > 235)]
    if not saturated:
        return None
    avg_r = sum(p[0] for p in saturated) / len(saturated)
    avg_g = sum(p[1] for p in saturated) / len(saturated)
    avg_b = sum(p[2] for p in saturated) / len(saturated)
    best_id = None
    best_dist = float("inf")
    for cid, (tr, tg, tb) in AOE2_COLOR_RGB.items():
        d = (avg_r - tr) ** 2 + (avg_g - tg) ** 2 + (avg_b - tb) ** 2
        if d < best_dist:
            best_dist = d
            best_id = cid
    # Reject neutral tan/beige '?' state (~(200, 180, 165)).
    if best_dist > 5500:
        return None
    return best_id


def _dismiss_recommended_popup() -> bool:
    """Click 'NO' if AoE2 shows 'Would you like to use the recommended settings?'."""
    import pyautogui
    hits, _ = screen_ocr.ocr_aoe2_screen()
    if screen_ocr.find_text(hits, "recommended", "are you sure you want to leave"):
        no_btn = screen_ocr.find_text(hits, "no", exact=True)
        if no_btn:
            pyautogui.click(no_btn.cx, no_btn.cy)
            time.sleep(0.35)
            return True
    return False


def enforce_standard_dropdowns(*, player_count: int = 8, dry_run: bool = False) -> dict[str, str]:
    """Ensure every Game Settings dropdown matches the Namma standard preset."""
    import pyautogui

    hits, rect = screen_ocr.ocr_aoe2_screen()
    if not rect:
        return {"_error": "no_client_rect"}

    # Move mouse away to dismiss any lingering tooltips.
    pyautogui.moveTo(rect[0] + 60, rect[1] + 60, duration=0.05)
    time.sleep(0.2)

    # Anchor dropdown column X from known right-hand value labels (e.g. 'Random Map', 'Normal', 'Standard').
    val_anchors = []
    for pat in ("random map", "large (8", "medium (6", "standard", "normal", "[none]", "definitive set"):
        h = screen_ocr.find_text(hits, pat)
        if h and h.x > rect[0] + int(rect[2] * 0.65):
            val_anchors.append(h.x)
    dd_x = (min(val_anchors) + 45) if val_anchors else (rect[0] + int(rect[2] * 0.77))

    actions: dict[str, str] = {}
    for label_key, fixed_target in STANDARD_DROPDOWNS:
        target = fixed_target if fixed_target is not None else map_size_label_for_players(player_count)
        hits, _ = screen_ocr.ocr_aoe2_screen()
        # Handle OCR quirk where "AI Difficulty:" reads as "AI Dimculty:".
        patterns = ("ai difficulty", "ai dimculty") if label_key == "ai difficulty" else (label_key,)
        lbl = screen_ocr.find_text(hits, *patterns)
        if not lbl:
            actions[label_key] = "not_found"
            continue

        # Check current value already shown on this row.
        row_vals = [h for h in hits if abs(h.cy - lbl.cy) <= 14 and h.x > lbl.right + 10]
        cur_txt = " ".join(h.text for h in row_vals).strip()
        if screen_ocr._compact(target) in screen_ocr._compact(cur_txt):
            actions[label_key] = "ok"
            continue

        if dry_run:
            actions[label_key] = f"would_set({cur_txt!r}->{target!r})"
            continue

        pyautogui.click(dd_x, lbl.cy)
        time.sleep(0.35)
        picked = False
        for attempt in range(6):
            dd_hits, _ = screen_ocr.ocr_aoe2_screen()
            # Only look strictly BELOW the dropdown trigger so we never click
            # another row's "Standard" / "Normal" label above it.
            candidates = [h for h in dd_hits if abs(h.x - (dd_x - 45)) < 140 and h.cy > lbl.cy + 14]
            opt = screen_ocr.find_text(candidates, target)
            if opt:
                pyautogui.click(opt.cx, opt.cy)
                time.sleep(0.3)
                _dismiss_recommended_popup()
                actions[label_key] = f"set({target})"
                picked = True
                break
            if attempt < 5:
                pyautogui.moveTo(dd_x, lbl.cy + 40, duration=0.04)
                pyautogui.scroll(-200 if attempt < 3 else 200)
                time.sleep(0.28)
        if not picked:
            pyautogui.click(rect[0] + 60, rect[1] + 60)
            time.sleep(0.2)
            actions[label_key] = f"opt_not_found({target})"
    return actions


def map_size_label_for_players(player_count: int) -> str:
    """Return standard map size label for the lobby player count."""
    if int(player_count) <= 6:
        return "Medium (6 player)"
    return "Large (8 player)"


def select_map(map_name: str, *, dry_run: bool = False) -> tuple[bool, str]:
    """Open the Select Location modal, search ``map_name``, pick it, and click Apply."""
    import pyautogui

    target = (map_name or "Land Nomad").strip()
    hits, rect = screen_ocr.ocr_aoe2_screen()
    if not rect:
        return False, "no_client_rect"

    # If we aren't already in the Select Location modal, open it via Location:.
    if not screen_ocr.find_text(hits, "select location"):
        loc_lbl = screen_ocr.find_text(hits, "location")
        if not loc_lbl:
            return False, "location_label_not_found"
        # Check if already set to the requested map.
        row_vals = [h for h in hits if abs(h.cy - loc_lbl.cy) <= 14 and h.x > loc_lbl.right + 10]
        cur_txt = " ".join(h.text for h in row_vals).strip()
        if screen_ocr._compact(target) in screen_ocr._compact(cur_txt):
            return True, "already_set"
        if dry_run:
            return True, f"would_select({cur_txt!r}->{target!r})"
        pyautogui.click(loc_lbl.right + 120, loc_lbl.cy)
        time.sleep(0.6)
        hits, _ = screen_ocr.ocr_aoe2_screen()
        if not screen_ocr.find_text(hits, "select location"):
            return False, "select_location_modal_not_opened"

    if dry_run:
        return True, f"would_search_and_apply({target!r})"

    search_lbl = screen_ocr.find_text(hits, "search")
    if not search_lbl:
        return False, "search_box_not_found"
    pyautogui.click(search_lbl.right + 110, search_lbl.cy)
    time.sleep(0.15)
    pyautogui.hotkey("ctrl", "a")
    pyautogui.press("backspace")
    time.sleep(0.08)
    pyautogui.write(target, interval=0.03)
    time.sleep(0.5)

    # Pick exact map card below Search row and left of right-side category panel.
    hits2, _ = screen_ocr.ocr_aoe2_screen()
    cards = [
        h for h in hits2
        if h.cy > search_lbl.cy + 40 and h.x < rect[0] + int(rect[2] * 0.70)
    ]
    map_hit = screen_ocr.find_text(cards, target, exact=True) or screen_ocr.find_text(cards, target)
    if not map_hit:
        cancel = screen_ocr.find_text(hits2, "cancel")
        if cancel:
            pyautogui.click(cancel.cx, cancel.cy)
        return False, f"map_not_found({target})"

    # Click slightly above the label to hit the map thumbnail card cleanly.
    pyautogui.click(map_hit.cx, map_hit.cy - 40)
    time.sleep(0.25)
    apply_btn = screen_ocr.find_text(hits2, "apply")
    if not apply_btn:
        return False, "apply_button_not_found"
    pyautogui.click(apply_btn.cx, apply_btn.cy)
    time.sleep(0.4)
    return True, f"selected({map_hit.text})"


def enforce_standard_checkboxes(*, dry_run: bool = False) -> dict[str, str]:
    """Verify every Team & Advanced Settings checkbox matches ``STANDARD_CHECKBOXES``."""
    import pyautogui

    hits, _ = screen_ocr.ocr_aoe2_screen()
    actions: dict[str, str] = {}
    for label, want_checked in STANDARD_CHECKBOXES.items():
        h = screen_ocr.find_text(hits, label)
        if not h:
            actions[label] = "not_found"
            continue
        is_checked = _is_checkbox_checked(h)
        if is_checked == want_checked:
            actions[label] = "ok"
            continue
        cx, cy = _checkbox_click_point(h)
        if dry_run:
            actions[label] = f"would_toggle({is_checked}->{want_checked})"
        else:
            pyautogui.click(cx, cy)
            time.sleep(0.15)
            actions[label] = f"toggled({is_checked}->{want_checked})"
    return actions


def set_row_team_and_color(
    *,
    target_team: int | None = None,
    target_color: int | None = None,
    row_index: int = 0,
    dry_run: bool = False,
) -> dict:
    """Set Team (1..4) and Color (1..8) on a lobby row using OCR header anchors.

    ``row_index=0`` is the first (host) player row.
    """
    import pyautogui

    hits, rect = screen_ocr.ocr_aoe2_screen()
    if not rect:
        return {"ok": False, "error": "no_client_rect"}
    team_hdr = screen_ocr.find_text(hits, "team")
    player_hdr = screen_ocr.find_text(hits, "player")
    rand_lbl = screen_ocr.find_text(hits, "random")
    if not team_hdr or not player_hdr or not rand_lbl:
        return {"ok": False, "error": "lobby_headers_not_found"}

    # Derive row spacing dynamically from adjacent 'Open' rows if visible.
    open_ys = sorted(h.cy for h in hits if screen_ocr._compact(h.text) == "open")
    row_dy = (open_ys[1] - open_ys[0]) if len(open_ys) >= 2 else max(34, int(rect[3] * 0.03))
    row_y = rand_lbl.cy + row_index * row_dy
    team_x = team_hdr.cx
    color_x = player_hdr.x + 8
    result = {"ok": True, "row_y": row_y, "team_x": team_x, "color_x": color_x}

    if target_color is not None and 1 <= int(target_color) <= 8:
        cur = _classify_color_box(color_x, row_y)
        if dry_run:
            result["color"] = f"would_cycle_from_{cur}_to_{target_color}"
        else:
            for _ in range(10):
                cur = _classify_color_box(color_x, row_y)
                if cur == int(target_color):
                    break
                pyautogui.click(color_x, row_y)
                time.sleep(0.18)
            result["color"] = _classify_color_box(color_x, row_y)

    if target_team is not None and 1 <= int(target_team) <= 4:
        if dry_run:
            result["team"] = f"would_click_to_{target_team}"
        else:
            for _ in range(8):
                # Read just the tiny Team box via OCR to avoid re-scanning the whole screen.
                hits_now, _ = screen_ocr.ocr_aoe2_screen()
                box_hits = [h for h in hits_now if abs(h.cx - team_x) <= 22 and abs(h.cy - row_y) <= 18]
                txt = "".join(h.text for h in box_hits).strip()
                if txt == str(int(target_team)):
                    break
                pyautogui.click(team_x, row_y)
                time.sleep(0.18)
            result["team"] = target_team

    return result
