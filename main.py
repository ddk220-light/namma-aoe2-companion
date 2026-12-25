"""Entrypoint for the NammaPUBobot Windows Companion app.

IMPORTANT: ``updater.run_startup_hook()`` MUST execute before any Qt or
application initialization so Velopack can finish installs and restarts.
"""
from __future__ import annotations

import sys

from app import config, discovery, game_state, logger, updater


def main() -> int:
    # 1. Velopack lifecycle hook (first thing, before Qt).
    updater.run_startup_hook()

    # 2. Logging & global crash capture.
    log = logger.setup_logging()
    cfg = config.load_config()
    reporter = logger.RemoteReporter(
        get_config=lambda: cfg,
        get_context=game_state.system_display_context,
    )

    def _excepthook(exc_type, exc_value, exc_tb):
        log.error("Unhandled exception", exc_info=(exc_type, exc_value, exc_tb))
        reporter.report_async("crash", str(exc_value), level="CRITICAL", exc=exc_value)

    sys.excepthook = _excepthook

    # 3. Host-agnostic discovery fetch (Railway exit without app rebuild).
    if cfg.get("discovery_url"):
        data = discovery.fetch_discovery(cfg["discovery_url"])
        if data:
            cfg, _flags = discovery.apply_discovery(cfg, data)
            config.save_config(cfg)

    # 4. Qt app + semi-transparent overlay.
    from PySide6.QtWidgets import QApplication
    from app.overlay import OverlayWindow

    qt_app = QApplication(sys.argv)
    qt_app.setQuitOnLastWindowClosed(False)
    win = OverlayWindow(qt_app, cfg, reporter)
    win.show()
    return qt_app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
