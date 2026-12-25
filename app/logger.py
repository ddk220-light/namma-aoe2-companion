"""Rotating local log file + structured remote error reporter."""
from __future__ import annotations

import base64
import logging
import platform
import re
import threading
import time
import traceback
from collections import deque
from logging.handlers import RotatingFileHandler

import requests

from . import APP_VERSION
from .config import app_data_dir

_TOKEN_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9_\-\.]+", re.IGNORECASE)
_KV_SECRET_RE = re.compile(r'("(?:token|password|pairing_code|device_token)"\s*:\s*")[^"]*(")', re.IGNORECASE)

RATE_LIMIT_MAX = 30
RATE_LIMIT_WINDOW = 3600


def log_dir():
    p = app_data_dir() / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p


def log_file():
    return log_dir() / "companion.log"


def scrub(text: str, extra_secrets=()) -> str:
    if not text:
        return ""
    s = str(text)
    s = _TOKEN_RE.sub(r"\1[REDACTED]", s)
    s = _KV_SECRET_RE.sub(r"\1[REDACTED]\2", s)
    for secret in extra_secrets:
        if secret and len(secret) >= 4:
            s = s.replace(secret, "[REDACTED]")
    return s


def setup_logging() -> logging.Logger:
    root = logging.getLogger("namma")
    if root.handlers:
        return root
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    fh = RotatingFileHandler(log_file(), maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(fh)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    root.addHandler(sh)
    return root


class RemoteReporter:
    """Uploads structured error/diagnostic events to POST /api/client/logs."""

    def __init__(self, get_config, get_context):
        self._get_config = get_config
        self._get_context = get_context
        self._sent_times: deque[float] = deque()
        self._lock = threading.Lock()
        self.screenshots_allowed = True

    def _can_send(self) -> bool:
        now = time.monotonic()
        with self._lock:
            while self._sent_times and now - self._sent_times[0] > RATE_LIMIT_WINDOW:
                self._sent_times.popleft()
            if len(self._sent_times) >= RATE_LIMIT_MAX:
                return False
            self._sent_times.append(now)
            return True

    def report_async(self, event: str, message: str, level: str = "ERROR",
                     exc: BaseException | None = None, screenshot_bytes: bytes | None = None,
                     extra_context: dict | None = None) -> None:
        tb_str = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)) if exc else ""
        t = threading.Thread(
            target=self._send,
            args=(event, message, level, tb_str, screenshot_bytes, extra_context),
            daemon=True,
        )
        t.start()

    def send_diagnostics_bundle(self) -> None:
        try:
            lines = log_file().read_text(encoding="utf-8", errors="replace").splitlines()[-500:]
            tail = "\n".join(lines)
        except OSError as e:
            tail = f"(could not read local log: {e})"
        self.report_async("manual_diagnostics", "User requested diagnostic bundle.", level="INFO",
                          extra_context={"log_tail": tail[-3500:]})

    def _send(self, event: str, message: str, level: str, tb_str: str,
              screenshot_bytes: bytes | None, extra_context: dict | None) -> None:
        cfg = self._get_config()
        server_url = (cfg.get("server_url") or "").rstrip("/")
        token = cfg.get("token") or ""
        if not server_url or not token:
            return
        if not self._can_send():
            return

        ctx = {
            "os": platform.platform(),
            "python": platform.python_version(),
        }
        try:
            ctx.update(self._get_context() or {})
        except Exception:
            pass
        if extra_context:
            ctx.update(extra_context)

        allow_shot = bool(self.screenshots_allowed and (cfg.get("prefs") or {}).get("screenshots_enabled", True))
        payload = {
            "app_version": APP_VERSION,
            "level": level,
            "event": event,
            "message": scrub(message, (token,)),
            "traceback": scrub(tb_str, (token,)),
            "context": ctx,
        }
        if screenshot_bytes and allow_shot:
            payload["screenshot_b64"] = base64.b64encode(screenshot_bytes).decode("ascii")

        try:
            requests.post(
                f"{server_url}/api/client/logs",
                json=payload,
                headers={"Authorization": f"Bearer {token}", "User-Agent": f"NammaCompanion/{APP_VERSION}"},
                timeout=8.0,
            )
        except Exception as e:
            logging.getLogger("namma.reporter").warning("log upload failed: %s", e)
