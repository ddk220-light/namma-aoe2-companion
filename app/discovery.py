"""Host-agnostic server discovery via a small JSON file on GitHub.

Moving off Railway later only requires editing ``companion.json`` — installed
companion apps pick up the new ``server_url`` and remote kill-switch ``flags``
without needing a new release.
"""
from __future__ import annotations

import logging

log = logging.getLogger("namma.discovery")


def fetch_discovery(discovery_url: str, timeout: float = 6.0) -> dict | None:
    if not discovery_url:
        return None
    try:
        import requests
        resp = requests.get(discovery_url, timeout=timeout, headers={"User-Agent": "NammaCompanion/1.0"})
        if resp.status_code != 200:
            log.warning("discovery fetch HTTP %s from %s", resp.status_code, discovery_url)
            return None
        data = resp.json()
        return data if isinstance(data, dict) else None
    except Exception as e:
        log.warning("discovery fetch failed: %s", e)
        return None


def apply_discovery(cfg: dict, data: dict) -> tuple[dict, dict]:
    """Return (updated_cfg, flags) without touching unrelated keys."""
    updated = dict(cfg)
    server_url = (data.get("server_url") or "").strip().rstrip("/")
    if server_url:
        updated["server_url"] = server_url
    releases_url = (data.get("releases_url") or "").strip().rstrip("/")
    if releases_url:
        updated["releases_url"] = releases_url
    flags = data.get("flags") if isinstance(data.get("flags"), dict) else {}
    return updated, flags
