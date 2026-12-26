"""Entrypoint for the NammaPUBobot Windows Companion app.

v0.2.7: Temporarily disabled by admin. Runs in completely dormant tray-only mode
(no overlay, no WebSocket, no AoE2 window polling, no mouse/keyboard automation)
and only checks GitHub Releases periodically so a fixed version can auto-update
cleanly later.
"""
from __future__ import annotations

import sys
import threading

from app import APP_VERSION, config, discovery, logger, updater


def main() -> int:
    # 1. Velopack lifecycle hook (first thing, before Qt).
    updater.run_startup_hook()

    log = logger.setup_logging()
    cfg = config.load_config()
    log.info("NammaCompanion v%s starting in DISABLED/dormant tray-only mode.", APP_VERSION)

    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
    from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

    qt_app = QApplication(sys.argv)
    qt_app.setQuitOnLastWindowClosed(False)

    pm = QPixmap(32, 32)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#1e2124"))
    p.setPen(QColor("#8e9297"))
    p.drawRoundedRect(2, 2, 28, 28, 7, 7)
    p.setBrush(QColor("#8e9297"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(10, 10, 12, 12)
    p.end()

    tray = QSystemTrayIcon(QIcon(pm))
    tray.setToolTip(f"NammaCompanion v{APP_VERSION} — Disabled (paused)")

    def _check_updates():
        def _work():
            try:
                if cfg.get("discovery_url"):
                    d = discovery.fetch_discovery(cfg["discovery_url"])
                    if d:
                        new_cfg, _ = discovery.apply_discovery(cfg, d)
                        cfg.update(new_cfg)
                        config.save_config(cfg)
                updater.check_and_apply_update(cfg.get("releases_url") or "", is_in_match=False)
            except Exception as e:
                log.warning("Dormant update check failed: %s", e)
        threading.Thread(target=_work, daemon=True).start()

    menu = QMenu()
    a_info = QAction(f"Paused / Disabled (v{APP_VERSION})", menu)
    a_info.setEnabled(False)
    a_upd = QAction("Check for Updates", menu)
    a_upd.triggered.connect(_check_updates)
    a_quit = QAction("Quit", menu)
    a_quit.triggered.connect(qt_app.quit)
    menu.addAction(a_info)
    menu.addAction(a_upd)
    menu.addSeparator()
    menu.addAction(a_quit)
    tray.setContextMenu(menu)
    tray.show()

    timer = QTimer()
    timer.timeout.connect(_check_updates)
    timer.start(30 * 60 * 1000)
    QTimer.singleShot(5000, _check_updates)

    return qt_app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
