"""Background WebSocket client connecting to NammaPUBobot /ws/client."""
from __future__ import annotations

import asyncio
import json
import logging
import platform
import threading
import time

from . import APP_VERSION, PROTOCOL_VERSION

log = logging.getLogger("namma.ws")


def http_to_ws_url(server_url: str) -> str:
    base = (server_url or "").strip().rstrip("/")
    if base.startswith("https://"):
        return "wss://" + base[len("https://"):] + "/ws/client"
    if base.startswith("http://"):
        return "ws://" + base[len("http://"):] + "/ws/client"
    return base + "/ws/client"


def pair_with_server(server_url: str, code: str) -> tuple[bool, dict | str]:
    base = (server_url or "").strip().rstrip("/")
    clean_code = "".join(ch for ch in str(code or "") if ch.isalnum()).upper()
    if not base:
        log.warning("pair_with_server called with empty server_url")
        return False, "Server URL is not configured yet."
    if not clean_code:
        log.warning("pair_with_server called with empty pairing code")
        return False, "Please enter your 6-character pairing code from /link_pc."
    url = f"{base}/api/client/pair"
    log.info("Pairing request -> %s (code_len=%d)", url, len(clean_code))
    try:
        import requests
        resp = requests.post(
            url,
            json={
                "code": clean_code,
                "device_name": platform.node() or "Windows PC",
                "app_version": APP_VERSION,
            },
            timeout=10.0,
            headers={"User-Agent": f"NammaCompanion/{APP_VERSION}"},
        )
        ct = resp.headers.get("content-type", "")
        data = resp.json() if "json" in ct.lower() else {}
        if resp.status_code != 200:
            err = data.get("error") or f"HTTP {resp.status_code}"
            log.warning("Pairing failed: status=%s error=%s", resp.status_code, err)
            return False, err
        if not data.get("token"):
            log.warning("Pairing returned 200 without token: keys=%s", list(data.keys()))
            return False, "Server returned no device token."
        log.info("Pairing succeeded: device_id=%s user_id=%s", data.get("device_id"), data.get("user_id"))
        return True, data
    except Exception as e:
        log.exception("Pairing exception: %s", e)
        return False, str(e)


class CompanionWSClient:
    """Runs an asyncio WebSocket loop in a daemon thread with exponential backoff."""

    def __init__(self, get_config, on_event, on_status):
        self._get_config = get_config
        self._on_event = on_event
        self._on_status = on_status
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ws = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run_thread, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._loop and self._ws:
            try:
                asyncio.run_coroutine_threadsafe(self._ws.close(), self._loop)
            except Exception:
                pass

    def send_prefs(self, prefs: dict) -> None:
        if not self._loop or not self._ws:
            return
        payload = json.dumps({"type": "prefs", "prefs": prefs})
        try:
            asyncio.run_coroutine_threadsafe(self._ws.send(payload), self._loop)
        except Exception:
            pass

    def send_json(self, obj: dict) -> None:
        if not self._loop or not self._ws:
            return
        try:
            asyncio.run_coroutine_threadsafe(self._ws.send(json.dumps(obj)), self._loop)
        except Exception:
            pass

    def _run_thread(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._loop_forever())
        finally:
            self._loop.close()

    async def _loop_forever(self) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            cfg = self._get_config()
            server_url = (cfg.get("server_url") or "").strip()
            token = (cfg.get("token") or "").strip()
            if not server_url or not token:
                self._on_status("unpaired")
                await asyncio.sleep(2.0)
                continue

            ws_url = http_to_ws_url(server_url)
            self._on_status("connecting")
            try:
                import websockets
                async with websockets.connect(ws_url, ping_interval=25, ping_timeout=20) as ws:
                    self._ws = ws
                    hello = {
                        "type": "hello",
                        "token": token,
                        "app_version": APP_VERSION,
                        "protocol_version": PROTOCOL_VERSION,
                        "device_name": platform.node() or "Windows PC",
                        "prefs": cfg.get("prefs") or {},
                    }
                    await ws.send(json.dumps(hello))
                    backoff = 1.0
                    async for raw in ws:
                        if self._stop.is_set():
                            break
                        try:
                            msg = json.loads(raw)
                        except ValueError:
                            continue
                        if not isinstance(msg, dict):
                            continue
                        if msg.get("type") == "welcome":
                            self._on_status("connected")
                        elif msg.get("type") == "unlinked":
                            self._on_status("unpaired")
                        self._on_event(msg)
            except Exception as e:
                log.warning("WS disconnected (%s); retrying in %.1fs", e, backoff)
                self._on_status("offline")
                await asyncio.sleep(backoff)
                backoff = min(30.0, backoff * 2.0)
            finally:
                self._ws = None
                if not self._stop.is_set():
                    time.sleep(0.1)
