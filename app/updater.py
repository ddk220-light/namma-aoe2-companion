"""Velopack auto-updater integration (GitHub Releases, delta updates, rollback)."""
from __future__ import annotations

import logging
import re

log = logging.getLogger("namma.updater")

_GITHUB_REPO_RE = re.compile(r"^(https://github\.com/[^/]+/[^/]+)", re.IGNORECASE)


def _make_source(velopack, releases_url: str):
    """Use Velopack's HttpSource against releases/latest/download (CDN, zero API rate limit).

    Passing a raw github.com URL or GithubSource hits api.github.com (60 req/hr unauthenticated
    limit -> HTTP 403). HttpSource fetches releases.win.json directly from GitHub's release CDN.
    """
    url = (releases_url or "").strip().rstrip("/")
    m = _GITHUB_REPO_RE.match(url)
    if m and "/releases/" not in url.lower():
        url = m.group(1) + "/releases/latest/download"
    if hasattr(velopack, "HttpSource"):
        log.info("Using Velopack HttpSource(%s)", url)
        return velopack.HttpSource(url)
    return url


def run_startup_hook() -> None:
    """MUST be called before Qt initializes (handles Velopack installs/restarts)."""
    try:
        import velopack
        velopack.App().run()
    except ImportError:
        log.info("velopack not installed; skipping startup hook (dev mode).")
    except Exception as e:
        log.warning("velopack startup hook failed: %s", e)


def check_and_apply_update(releases_url: str, *, is_in_match: bool = False, on_stage=None) -> dict:
    """Check GitHub Releases for a newer version. Never restarts mid-match.

    Returns dict: ``{status: "up_to_date"|"updated"|"deferred"|"skipped"|"error", ...}``
    """
    def _emit(stage: str, detail: str = ""):
        if on_stage:
            try:
                on_stage({"stage": stage, "detail": detail})
            except Exception:
                pass

    if not releases_url:
        return {"status": "skipped", "reason": "no_releases_url"}
    if is_in_match:
        return {"status": "deferred", "reason": "in_match"}
    try:
        import velopack
    except ImportError:
        return {"status": "skipped", "reason": "velopack_not_installed"}

    try:
        _emit("checking", "Checking GitHub Releases…")
        source = _make_source(velopack, releases_url)
        manager = velopack.UpdateManager(source)
        info = manager.check_for_updates()
        if not info:
            return {"status": "up_to_date"}
        target = getattr(info, "TargetFullRelease", None)
        version = getattr(target, "Version", None) if target else str(info)
        log.info("Downloading update %s from %s", version, releases_url)
        _emit("downloading", f"Downloading v{version}…")
        manager.download_updates(info)
        if is_in_match:
            return {"status": "deferred", "version": version}
        _emit("restarting", f"Installing v{version} & restarting…")
        manager.apply_updates_and_restart(info)
        return {"status": "updated", "version": version}
    except Exception as e:
        log.warning("Update check failed: %s", e)
        return {"status": "error", "error": str(e)}
