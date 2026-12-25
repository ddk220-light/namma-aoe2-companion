"""Velopack auto-updater integration (GitHub Releases, delta updates, rollback)."""
from __future__ import annotations

import logging

log = logging.getLogger("namma.updater")


def run_startup_hook() -> None:
    """MUST be called before Qt initializes (handles Velopack installs/restarts)."""
    try:
        import velopack
        velopack.App().run()
    except ImportError:
        log.info("velopack not installed; skipping startup hook (dev mode).")
    except Exception as e:
        log.warning("velopack startup hook failed: %s", e)


def check_and_apply_update(releases_url: str, *, is_in_match: bool = False) -> dict:
    """Check GitHub Releases for a newer version. Never restarts mid-match.

    Returns dict: ``{status: "up_to_date"|"updated"|"deferred"|"skipped"|"error", ...}``
    """
    if not releases_url:
        return {"status": "skipped", "reason": "no_releases_url"}
    if is_in_match:
        return {"status": "deferred", "reason": "in_match"}
    try:
        import velopack
    except ImportError:
        return {"status": "skipped", "reason": "velopack_not_installed"}

    try:
        manager = velopack.UpdateManager(releases_url)
        info = manager.check_for_updates()
        if not info:
            return {"status": "up_to_date"}
        target = getattr(info, "TargetFullRelease", None)
        version = getattr(target, "Version", None) if target else str(info)
        log.info("Downloading update %s from %s", version, releases_url)
        manager.download_updates(info)
        if is_in_match:
            return {"status": "deferred", "version": version}
        manager.apply_updates_and_restart(info)
        return {"status": "updated", "version": version}
    except Exception as e:
        log.warning("Update check failed: %s", e)
        return {"status": "error", "error": str(e)}
