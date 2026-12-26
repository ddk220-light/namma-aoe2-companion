"""Local Phase 2 calibration & verification script (no build / no release needed).

Usage:
    # Print every OCR text label found on the currently open AoE2: DE window (no clicks):
    python test_host_local.py --ocr-only

    # Dry-run the host macro (logs where it WOULD click without clicking):
    python test_host_local.py --dry-run --name namma-test --password tw --region "Korea Central"

    # Actually run the host macro locally:
    python test_host_local.py --create --name namma-test --password tw --region "Central India"
"""
from __future__ import annotations

import argparse
import logging

from app import game_state, host_macro, screen_ocr

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ocr-only", action="store_true", help="Print all OCR labels found in AoE2: DE")
    ap.add_argument("--dry-run", action="store_true", help="Log intended clicks without clicking")
    ap.add_argument("--create", action="store_true", help="Actually execute the host lobby macro")
    ap.add_argument("--name", default="namma-test")
    ap.add_argument("--password", default="tw")
    ap.add_argument("--region", default="Central India")
    args = ap.parse_args()

    win = game_state.get_aoe2_window_info()
    print(f"AoE2 window: {win}")

    if args.ocr_only or (not args.dry_run and not args.create):
        hits, rect = screen_ocr.ocr_aoe2_screen()
        print(f"Client rect: {rect} | OCR labels found: {len(hits)}")
        for h in hits:
            print(f"  ({h.cx:4d}, {h.cy:4d}) [{h.w:3d}x{h.h:2d}]  {h.text!r}")
        return

    req = host_macro.HostRequest(
        lobby_name=args.name,
        password=args.password,
        server_region=args.region,
    )
    ok, detail, shot = host_macro.create_lobby(req, dry_run=not args.create)
    print(f"Result: ok={ok} detail={detail} screenshot_bytes={len(shot) if shot else 0}")


if __name__ == "__main__":
    main()
