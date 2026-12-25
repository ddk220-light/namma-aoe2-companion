"""Unit tests for pure companion client helpers."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import discovery, ws_client


def test_ws_url_conversion():
    assert ws_client.http_to_ws_url("https://bot.example.com/") == "wss://bot.example.com/ws/client"
    assert ws_client.http_to_ws_url("http://localhost:8080") == "ws://localhost:8080/ws/client"


def test_discovery_apply():
    cfg = {"server_url": "https://old.example", "releases_url": ""}
    new_cfg, flags = discovery.apply_discovery(cfg, {
        "server_url": "https://new.example/",
        "releases_url": "https://github.com/ddk220-light/namma-aoe2-companion/releases/latest/download",
        "flags": {"auto_type_password_enabled": False},
    })
    assert new_cfg["server_url"] == "https://new.example"
    assert new_cfg["releases_url"].endswith("/download")
    assert flags == {"auto_type_password_enabled": False}
