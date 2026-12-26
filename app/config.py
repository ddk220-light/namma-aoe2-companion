"""Persistent per-user configuration stored under %APPDATA%\\NammaCompanion."""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import DEFAULT_DISCOVERY_URL, DEFAULT_RELEASES_URL

DEFAULT_PREFS = {
    "can_host": True,
    "auto_join": True,
    "auto_enter_password": True,
    "password_mode": "autotype",   # "autotype" | "clipboard"
    "region": "india",             # "india" | "us"
    "color_prefs": [1, 2, 3, 4, 5, 6, 7, 8],
    "overlay_opacity": 0.65,
    "overlay_corner": "top_right",
    "overlay_pos": None,           # optional [x, y] saved when dragged
    "overlay_hotkey": "Ctrl+Shift+N",
    "screenshots_enabled": True,
}


def app_data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    p = Path(base) / "NammaCompanion"
    p.mkdir(parents=True, exist_ok=True)
    return p


def config_path() -> Path:
    return app_data_dir() / "config.json"


def load_config() -> dict:
    path = config_path()
    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
    prefs = dict(DEFAULT_PREFS)
    if isinstance(data.get("prefs"), dict):
        prefs.update(data["prefs"])
    return {
        "server_url": str(data.get("server_url") or os.environ.get("NAMMA_SERVER_URL") or "").rstrip("/"),
        "discovery_url": str(data.get("discovery_url") or os.environ.get("NAMMA_DISCOVERY_URL") or DEFAULT_DISCOVERY_URL),
        "releases_url": str(data.get("releases_url") or os.environ.get("NAMMA_RELEASES_URL") or DEFAULT_RELEASES_URL),
        "token": str(data.get("token") or ""),
        "device_id": str(data.get("device_id") or ""),
        "user_id": data.get("user_id"),
        "prefs": prefs,
    }


def save_config(cfg: dict) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def clear_pairing(cfg: dict) -> dict:
    cfg = dict(cfg)
    cfg["token"] = ""
    cfg["device_id"] = ""
    cfg["user_id"] = None
    save_config(cfg)
    return cfg
