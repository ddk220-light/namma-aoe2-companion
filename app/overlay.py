"""PySide6 semi-transparent overlay, first-run pairing wizard, and system tray."""
from __future__ import annotations

import logging
import sys
import threading

from PySide6.QtCore import QObject, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QSystemTrayIcon,
    QMenu,
    QWidget,
)

from . import APP_VERSION
from . import config as cfg_mod
from . import discovery, game_state, host_macro, launcher, updater, ws_client

log = logging.getLogger("namma.overlay")

COLOR_NAMES = {
    1: "Blue (1)",
    2: "Red (2)",
    3: "Green (3)",
    4: "Yellow (4)",
    5: "Cyan (5)",
    6: "Purple (6)",
    7: "Grey (7)",
    8: "Orange (8)",
}

STATUS_DOT = {
    "connected": ("#27b75e", "Connected"),
    "connecting": ("#f0ad4e", "Connecting…"),
    "offline": ("#d9534f", "Offline"),
    "unpaired": ("#8e9297", "Not paired"),
}


def _make_tray_icon(hex_color: str = "#27b75e") -> QIcon:
    pm = QPixmap(32, 32)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#1e2124"))
    p.setPen(QColor(hex_color))
    p.drawRoundedRect(2, 2, 28, 28, 7, 7)
    p.setBrush(QColor(hex_color))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(10, 10, 12, 12)
    p.end()
    return QIcon(pm)


def _apply_win32_overlay_flags(hwnd: int, click_through: bool, exclude_capture: bool = True) -> None:
    if sys.platform != "win32" or not hwnd:
        return
    try:
        import ctypes
        import win32con
        import win32gui

        ex = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        if click_through:
            ex |= win32con.WS_EX_TRANSPARENT | win32con.WS_EX_LAYERED
        else:
            ex &= ~win32con.WS_EX_TRANSPARENT
        win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE, ex)
        if exclude_capture:
            # WDA_EXCLUDEFROMCAPTURE = 0x11 — hides overlay from diagnostic screenshots.
            ctypes.windll.user32.SetWindowDisplayAffinity(int(hwnd), 0x11)
    except Exception:
        pass


class Bridge(QObject):
    ws_event = Signal(dict)
    ws_status = Signal(str)
    update_stage = Signal(dict)
    update_result = Signal(dict)


class PairingDialog(QDialog):
    """First-run wizard to link this PC using the 6-char /link_pc code."""

    def __init__(self, cfg: dict, on_paired, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.on_paired = on_paired
        self.setWindowTitle("Pair NammaPUBobot Companion")
        self.setMinimumWidth(420)
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)

        layout = QVBoxLayout(self)
        intro = QLabel(
            "<b>Welcome!</b> Run <code>/link_pc</code> in Discord to get a 6-character code "
            "(valid for 10 min).<br><br>"
            "<i>Tip:</i> In AoE2: DE (Steam), set Display Mode to <b>Full Desktop / Borderless</b> "
            "so the overlay can appear cleanly over menus."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        self.server_input = QLineEdit(cfg.get("server_url") or "")
        self.server_input.setPlaceholderText("https://your-bot-url (auto-filled when discovery is set)")
        self.code_input = QLineEdit()
        self.code_input.setPlaceholderText("e.g. AB3K9Q")
        self.code_input.setMaxLength(12)
        form.addRow("Bot Server URL:", self.server_input)
        form.addRow("Pairing Code:", self.code_input)
        layout.addLayout(form)

        self.status_lbl = QLabel("")
        self.status_lbl.setWordWrap(True)
        layout.addWidget(self.status_lbl)

        btns = QHBoxLayout()
        self.pair_btn = QPushButton("Pair PC")
        self.pair_btn.setDefault(True)
        self.pair_btn.clicked.connect(self._do_pair)
        self.code_input.returnPressed.connect(self._do_pair)
        close_btn = QPushButton("Later")
        close_btn.clicked.connect(self.reject)
        btns.addStretch()
        btns.addWidget(close_btn)
        btns.addWidget(self.pair_btn)
        layout.addLayout(btns)

    def _do_pair(self):
        server = self.server_input.text().strip().rstrip("/")
        code = "".join(ch for ch in self.code_input.text() if ch.isalnum()).upper()
        if not server or not code:
            self.status_lbl.setStyleSheet("color: #d9534f;")
            self.status_lbl.setText("Please enter both the server URL and your pairing code.")
            return
        self.code_input.setText(code)
        self.pair_btn.setEnabled(False)
        self.status_lbl.setStyleSheet("color: #e8e8e8;")
        self.status_lbl.setText("Pairing…")
        QApplication.processEvents()
        ok, res = ws_client.pair_with_server(server, code)
        self.pair_btn.setEnabled(True)
        if not ok:
            self.status_lbl.setStyleSheet("color: #d9534f;")
            self.status_lbl.setText(f"Pairing failed: {res}")
            return
        self.on_paired(server, res)
        self.accept()


class OverlayWindow(QWidget):
    """Semi-transparent always-on-top badge that expands on click/hover."""

    def __init__(self, app: QApplication, cfg: dict, reporter):
        super().__init__()
        self.app = app
        self.cfg = cfg
        self.reporter = reporter
        self.bridge = Bridge()
        self.flags = {
            "overlay_enabled": True,
            "auto_join_enabled": True,
            "auto_type_password_enabled": True,
            "screenshots_enabled": True,
        }
        self.status = "unpaired"
        self.expanded = False
        self.in_bot_match = False
        self._click_through = True
        self._pending_join = None
        self._manual_hidden = False
        self._drag_offset = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._build_ui()
        self._apply_opacity()
        self._position()

        # System tray
        self.tray = QSystemTrayIcon(_make_tray_icon("#8e9297"), self)
        self.tray.setToolTip(f"NammaCompanion v{APP_VERSION}")
        self._build_tray_menu()
        self.tray.show()

        # Signals
        self.bridge.ws_event.connect(self._handle_ws_event)
        self.bridge.ws_status.connect(self._handle_ws_status)
        self.bridge.update_stage.connect(self._handle_update_stage)
        self.bridge.update_result.connect(self._handle_update_result)

        # Hover / click-through / auto-hide pollers
        self._hover_timer = QTimer(self)
        self._hover_timer.timeout.connect(self._poll_hover)
        self._hover_timer.start(50)

        self._state_timer = QTimer(self)
        self._state_timer.timeout.connect(self._poll_game_state)
        self._state_timer.start(2500)

        self._update_timer = QTimer(self)
        self._update_timer.timeout.connect(self._check_updates_async)
        self._update_timer.start(30 * 60 * 1000)

        # WS client
        self.ws = ws_client.CompanionWSClient(
            get_config=lambda: self.cfg,
            on_event=self.bridge.ws_event.emit,
            on_status=self.bridge.ws_status.emit,
        )
        self.ws.start()

        self._manual_update_check = False
        # Initial update check & pairing prompt
        QTimer.singleShot(4000, self._check_updates_async)
        if not self.cfg.get("token"):
            QTimer.singleShot(800, self.open_pairing_dialog)

    # ── UI ───────────────────────────────────────────────────────────────
    def _build_ui(self):
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(0, 0, 0, 0)

        self.card = QWidget(self)
        self.card.setObjectName("card")
        self.card.setStyleSheet(
            "#card { background-color: rgba(24, 27, 32, 220); "
            "border: 1px solid rgba(255,255,255,40); border-radius: 10px; color: #f0f0f0; }"
            "QLabel { color: #f0f0f0; font-size: 12px; }"
            "QCheckBox { color: #e8e8e8; font-size: 12px; }"
            "QPushButton { background: #2f3540; color: #fff; border: 1px solid #454d5c; "
            "border-radius: 6px; padding: 4px 8px; font-size: 11px; }"
            "QPushButton:hover { background: #3d4554; }"
            "QComboBox { background: #2f3540; color: #fff; border: 1px solid #454d5c; border-radius: 4px; padding: 2px; }"
        )
        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(10, 7, 10, 7)
        card_layout.setSpacing(6)

        # Collapsed header badge (drag anywhere on header to move)
        header = QHBoxLayout()
        self.dot_lbl = QLabel("●")
        self.dot_lbl.setStyleSheet("color: #8e9297; font-size: 13px;")
        self.status_lbl = QLabel("Namma · Not paired")
        self.status_lbl.setToolTip("Drag to move overlay")
        self.toggle_btn = QPushButton("⚙")
        self.toggle_btn.setFixedWidth(26)
        self.toggle_btn.setToolTip("Settings")
        self.toggle_btn.clicked.connect(self._toggle_expanded)
        self.hide_top_btn = QPushButton("Hide")
        self.hide_top_btn.setToolTip("Hide overlay (re-open from system tray)")
        self.hide_top_btn.setStyleSheet(
            "QPushButton { background: #5a2a2a; color: #fff; border: 1px solid #8c4040; "
            "border-radius: 6px; padding: 3px 8px; font-size: 11px; font-weight: bold; }"
            "QPushButton:hover { background: #7a3535; }"
        )
        self.hide_top_btn.clicked.connect(self._hide_from_overlay)
        header.addWidget(self.dot_lbl)
        header.addWidget(self.status_lbl)
        header.addStretch()
        header.addWidget(self.toggle_btn)
        header.addWidget(self.hide_top_btn)
        card_layout.addLayout(header)

        # Expandable settings drawer
        self.drawer = QWidget(self.card)
        d_layout = QVBoxLayout(self.drawer)
        d_layout.setContentsMargins(2, 4, 2, 2)
        d_layout.setSpacing(5)

        prefs = self.cfg["prefs"]
        self.cb_host = QCheckBox("Allow me to be host")
        self.cb_host.setChecked(bool(prefs.get("can_host")))
        self.cb_host.toggled.connect(self._save_prefs)

        self.cb_autojoin = QCheckBox("Auto-launch & join lobby")
        self.cb_autojoin.setChecked(bool(prefs.get("auto_join", True)))
        self.cb_autojoin.toggled.connect(self._save_prefs)

        self.cb_autopw = QCheckBox("Auto-enter lobby password")
        self.cb_autopw.setChecked(bool(prefs.get("auto_enter_password", True)))
        self.cb_autopw.toggled.connect(self._save_prefs)

        self.cb_shots = QCheckBox("Attach AoE2-only error screenshots")
        self.cb_shots.setChecked(bool(prefs.get("screenshots_enabled", True)))
        self.cb_shots.toggled.connect(self._save_prefs)

        reg_row = QHBoxLayout()
        reg_row.addWidget(QLabel("Region:"))
        self.region_combo = QComboBox()
        self.region_combo.addItem("India", "india")
        self.region_combo.addItem("US", "us")
        ridx = self.region_combo.findData(prefs.get("region", "india"))
        self.region_combo.setCurrentIndex(max(0, ridx))
        self.region_combo.currentIndexChanged.connect(self._save_prefs)
        reg_row.addWidget(self.region_combo)

        col_row = QHBoxLayout()
        col_row.addWidget(QLabel("Color 1st:"))
        self.color_combo = QComboBox()
        for cid, cname in COLOR_NAMES.items():
            self.color_combo.addItem(cname, cid)
        prefs_colors = prefs.get("color_prefs") or [1, 2]
        self.color_combo.setCurrentIndex(max(0, self.color_combo.findData(prefs_colors[0])))
        self.color_combo.currentIndexChanged.connect(self._save_prefs)
        col_row.addWidget(self.color_combo)

        col2_row = QHBoxLayout()
        col2_row.addWidget(QLabel("Color 2nd:"))
        self.color2_combo = QComboBox()
        for cid, cname in COLOR_NAMES.items():
            self.color2_combo.addItem(cname, cid)
        fav2 = prefs_colors[1] if len(prefs_colors) > 1 else 2
        self.color2_combo.setCurrentIndex(max(0, self.color2_combo.findData(fav2)))
        self.color2_combo.currentIndexChanged.connect(self._save_prefs)
        col2_row.addWidget(self.color2_combo)

        corner_row = QHBoxLayout()
        corner_row.addWidget(QLabel("Corner:"))
        self.corner_combo = QComboBox()
        for label, key in [
            ("Top right", "top_right"),
            ("Top left", "top_left"),
            ("Bottom right", "bottom_right"),
            ("Bottom left", "bottom_left"),
        ]:
            self.corner_combo.addItem(label, key)
        self.corner_combo.setCurrentIndex(max(0, self.corner_combo.findData(prefs.get("overlay_corner", "top_right"))))
        self.corner_combo.currentIndexChanged.connect(self._on_corner_changed)
        corner_row.addWidget(self.corner_combo)

        op_row = QHBoxLayout()
        op_row.addWidget(QLabel("Opacity:"))
        self.op_slider = QSlider(Qt.Orientation.Horizontal)
        self.op_slider.setRange(35, 100)
        self.op_slider.setValue(int(float(prefs.get("overlay_opacity", 0.65)) * 100))
        self.op_slider.valueChanged.connect(self._save_prefs)
        op_row.addWidget(self.op_slider)

        btn_row = QHBoxLayout()
        self.upd_btn = QPushButton("Check update")
        self.upd_btn.clicked.connect(lambda: self._check_updates_async(manual=True))
        diag_btn = QPushButton("Send logs")
        diag_btn.clicked.connect(self.reporter.send_diagnostics_bundle)
        pair_btn = QPushButton("Pair PC")
        pair_btn.clicked.connect(self.open_pairing_dialog)
        btn_row.addWidget(self.upd_btn)
        btn_row.addWidget(diag_btn)
        btn_row.addWidget(pair_btn)

        self.update_status_lbl = QLabel("")
        self.update_status_lbl.setWordWrap(True)
        self.update_status_lbl.setStyleSheet("color: #9aa0a6; font-size: 11px;")
        self.update_status_lbl.setVisible(False)

        self.hide_drawer_btn = QPushButton("Hide Overlay")
        self.hide_drawer_btn.setStyleSheet(
            "QPushButton { background: #6e2d2d; color: #fff; border: 1px solid #a04444; "
            "border-radius: 6px; padding: 6px 10px; font-size: 12px; font-weight: bold; }"
            "QPushButton:hover { background: #8a3838; }"
        )
        self.hide_drawer_btn.clicked.connect(self._hide_from_overlay)

        ver_lbl = QLabel(f"v{APP_VERSION} · Drag header to move")
        ver_lbl.setStyleSheet("color: #9aa0a6; font-size: 10px;")

        for w in (self.cb_host, self.cb_autojoin, self.cb_autopw, self.cb_shots):
            d_layout.addWidget(w)
        d_layout.addLayout(reg_row)
        d_layout.addLayout(col_row)
        d_layout.addLayout(col2_row)
        d_layout.addLayout(corner_row)
        d_layout.addLayout(op_row)
        d_layout.addLayout(btn_row)
        d_layout.addWidget(self.hide_drawer_btn)
        d_layout.addWidget(self.update_status_lbl)
        d_layout.addWidget(ver_lbl)

        self.drawer.setVisible(False)
        card_layout.addWidget(self.drawer)
        self.root.addWidget(self.card)
        self.adjustSize()

    def _build_tray_menu(self):
        menu = QMenu()
        a_toggle = QAction("Show / Hide Overlay", self)
        a_toggle.triggered.connect(self._toggle_manual_hide)
        a_pair = QAction("Pair PC (/link_pc)", self)
        a_pair.triggered.connect(self.open_pairing_dialog)
        a_upd = QAction("Check for Updates", self)
        a_upd.triggered.connect(lambda: self._check_updates_async(manual=True))
        a_diag = QAction("Send Diagnostics", self)
        a_diag.triggered.connect(self.reporter.send_diagnostics_bundle)
        a_quit = QAction("Quit", self)
        a_quit.triggered.connect(self._quit)
        for a in (a_toggle, a_pair, a_upd, a_diag):
            menu.addAction(a)
        menu.addSeparator()
        menu.addAction(a_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)

    # ── Behavior ─────────────────────────────────────────────────────────
    def _on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self._toggle_manual_hide()

    def _toggle_manual_hide(self):
        self._manual_hidden = not self._manual_hidden
        if not self._manual_hidden:
            self.show()
            self._position()
        else:
            self._collapse_and_hide()

    def _hide_from_overlay(self):
        self._manual_hidden = True
        self._collapse_and_hide()
        self.tray.showMessage("Overlay Hidden", "Double-click the NammaCompanion tray icon anytime to show it again.")

    def _collapse_and_hide(self):
        if self.expanded:
            self.expanded = False
            self.drawer.setVisible(False)
            self.adjustSize()
        self.hide()

    def _on_corner_changed(self):
        # Picking an explicit corner clears custom dragged position.
        self.cfg["prefs"]["overlay_pos"] = None
        self._save_prefs()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            target = event.globalPosition().toPoint() - self._drag_offset
            self.move(target)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._drag_offset is not None and event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = None
            pos = self.pos()
            self.cfg["prefs"]["overlay_pos"] = [int(pos.x()), int(pos.y())]
            cfg_mod.save_config(self.cfg)
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def _toggle_expanded(self):
        self.expanded = not self.expanded
        self.drawer.setVisible(self.expanded)
        self.adjustSize()
        self._position()
        self._apply_opacity()
        self._set_click_through(False if self.expanded else True)

    def _apply_opacity(self):
        base = float(self.cfg["prefs"].get("overlay_opacity", 0.65))
        self.setWindowOpacity(1.0 if self.expanded else base)

    def _position(self):
        screen = self.app.primaryScreen()
        if not screen:
            return
        geo = screen.availableGeometry()
        custom = self.cfg["prefs"].get("overlay_pos")
        if isinstance(custom, list) and len(custom) == 2:
            x = max(geo.left(), min(geo.right() - self.width(), int(custom[0])))
            y = max(geo.top(), min(geo.bottom() - self.height(), int(custom[1])))
            self.move(x, y)
            return
        margin = 16
        corner = self.cfg["prefs"].get("overlay_corner", "top_right")
        x = geo.right() - self.width() - margin if "right" in corner else geo.left() + margin
        y = geo.bottom() - self.height() - margin if "bottom" in corner else geo.top() + margin
        self.move(x, y)

    def _set_click_through(self, enabled: bool):
        if self._click_through == enabled:
            return
        self._click_through = enabled
        _apply_win32_overlay_flags(int(self.winId()), click_through=enabled, exclude_capture=True)

    def showEvent(self, event):
        super().showEvent(event)
        _apply_win32_overlay_flags(int(self.winId()), click_through=self._click_through, exclude_capture=True)

    def _poll_hover(self):
        if not self.isVisible():
            return
        pos = QCursor.pos()
        inside = self.frameGeometry().contains(pos)
        if inside or self.expanded:
            self._set_click_through(False)
            if not self.expanded:
                self.setWindowOpacity(1.0)
        else:
            self._set_click_through(True)
            self._apply_opacity()

    def _is_currently_in_match(self, external_flag: bool = False) -> bool:
        win = game_state.get_aoe2_window_info()
        if not win["running"]:
            self.in_bot_match = False
            return False
        return bool(self.in_bot_match or external_flag or game_state.is_record_file_active())

    def _poll_game_state(self):
        if not self.flags.get("overlay_enabled", True) or self._manual_hidden:
            self._collapse_and_hide()
            return
        win = game_state.get_aoe2_window_info()
        in_game = self._is_currently_in_match()
        if in_game:
            # Always collapse and hide during active gameplay so it never distracts.
            self._collapse_and_hide()
            return
        # Show only when AoE2 is active (or while the user is interacting with the overlay itself).
        overlay_active = self.isActiveWindow() or self.expanded or self._drag_offset is not None
        should_show = win["running"] and not win["minimized"] and (win["foreground"] or overlay_active)
        if should_show and not self.isVisible():
            self.show()
            self._position()
        elif not should_show and self.isVisible():
            self.hide()

    def _save_prefs(self):
        fav1 = int(self.color_combo.currentData())
        fav2 = int(self.color2_combo.currentData())
        order = [fav1] + ([fav2] if fav2 != fav1 else [])
        order += [c for c in range(1, 9) if c not in order]
        prefs = {
            "can_host": self.cb_host.isChecked(),
            "auto_join": self.cb_autojoin.isChecked(),
            "auto_enter_password": self.cb_autopw.isChecked(),
            "password_mode": "autotype" if self.cb_autopw.isChecked() else "clipboard",
            "screenshots_enabled": self.cb_shots.isChecked(),
            "region": self.region_combo.currentData(),
            "color_prefs": order,
            "overlay_corner": self.corner_combo.currentData(),
            "overlay_opacity": round(self.op_slider.value() / 100.0, 2),
        }
        self.cfg["prefs"].update(prefs)
        cfg_mod.save_config(self.cfg)
        self.ws.send_prefs(self.cfg["prefs"])
        self._apply_opacity()
        self._position()

    # ── Events & Actions ─────────────────────────────────────────────────
    def _handle_ws_status(self, status: str):
        self.status = status
        color, label = STATUS_DOT.get(status, ("#8e9297", status))
        self.dot_lbl.setStyleSheet(f"color: {color}; font-size: 13px;")
        self.status_lbl.setText(f"Namma · {label}")
        self.tray.setIcon(_make_tray_icon(color))
        self.tray.setToolTip(f"NammaCompanion v{APP_VERSION} — {label}")
        self.adjustSize()
        self._position()

    def _handle_ws_event(self, msg: dict):
        mtype = msg.get("type")
        if mtype in ("welcome", "flags"):
            if isinstance(msg.get("flags"), dict):
                self.flags.update(msg["flags"])
                self.reporter.screenshots_allowed = bool(self.flags.get("screenshots_enabled", True))
        elif mtype == "unlinked":
            self.cfg = cfg_mod.clear_pairing(self.cfg)
            self.tray.showMessage("NammaCompanion", "This PC was unlinked. Run /link_pc to re-pair.")
        elif mtype == "upgrade_required":
            self.tray.showMessage("NammaCompanion", "Update required — checking GitHub Releases…")
            self._check_updates_async()
        elif mtype == "match_ready":
            self.in_bot_match = False
            self.tray.showMessage(
                "Namma Match Ready!",
                f"Lobby: {msg.get('lobby_name')} · waiting for host to open the lobby.",
            )
            self._manual_hidden = False
            self.show()
            self._position()
        elif mtype == "join_lobby":
            self._on_join_lobby(msg)
        elif mtype == "create_lobby":
            self._on_create_lobby(msg)
        elif mtype == "match_started":
            self.in_bot_match = True
            self._collapse_and_hide()
        elif mtype == "match_ended":
            self.in_bot_match = False
            self._poll_game_state()

    def _on_join_lobby(self, msg: dict):
        game_id = msg.get("game_id")
        password = msg.get("password") or ""
        if not game_id:
            return
        prefs = self.cfg.get("prefs") or {}
        if not prefs.get("auto_join", True) or not self.flags.get("auto_join_enabled", True):
            self.tray.showMessage("Namma Lobby Ready", f"Lobby detected (ID {game_id}). Auto-join is off.")
            return

        if self._is_currently_in_match(bool(msg.get("in_external_match"))):
            reply = QMessageBox.question(
                None,
                "Namma Match Ready",
                f"You appear to be in a game. Join lobby {game_id} now?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        self._execute_join(int(game_id), password)

    def _on_create_lobby(self, msg: dict):
        match_id = msg.get("match_id")
        lobby_name = msg.get("lobby_name") or f"namma-{match_id}"
        password = msg.get("password") or ""
        server_region = msg.get("server_region") or "Central India"
        if not self.flags.get("auto_create_lobby_enabled", False):
            log.info("Ignoring create_lobby (flag auto_create_lobby_enabled is off)")
            return
        if not (self.cfg.get("prefs") or {}).get("can_host"):
            self.ws.send_json({"type": "host_failed", "match_id": match_id, "reason": "can_host_off"})
            return
        if self._is_currently_in_match(False):
            reply = QMessageBox.question(
                None,
                "Host Namma Lobby?",
                f"You were selected to host {lobby_name} ({server_region}), but you appear to be in a game. Leave and host now?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                self.ws.send_json({"type": "host_failed", "match_id": match_id, "reason": "host_busy_in_match"})
                return

        req = host_macro.HostRequest(
            lobby_name=lobby_name,
            password=password,
            server_region=server_region,
            map_name=msg.get("map_name"),
            player_count=int(msg.get("player_count") or 8),
        )
        self.tray.showMessage("Hosting Lobby", f"Creating {lobby_name} ({server_region})…")
        threading.Thread(target=self._run_host_macro, args=(match_id, req), daemon=True).start()

    def _run_host_macro(self, match_id, req: host_macro.HostRequest):
        ok, detail, shot = host_macro.create_lobby(req, dry_run=False)
        if not ok:
            log.warning("Host macro failed for match=%s: %s", match_id, detail)
            self.ws.send_json({"type": "host_failed", "match_id": match_id, "reason": detail})
            self.reporter.report_async(
                "host_macro_failed",
                f"Failed to create {req.lobby_name} ({req.server_region}): {detail}",
                level="WARNING",
                screenshot_bytes=shot,
            )

    def _execute_join(self, game_id: int, password: str):
        if password:
            launcher.copy_to_clipboard(password, self.app)
        ok = launcher.launch_aoe2_protocol(game_id)
        if not ok:
            shot = game_state.capture_aoe2_client_jpeg()
            self.reporter.report_async("join_launch_failed", f"aoe2de://0/{game_id} failed", screenshot_bytes=shot)
            self.tray.showMessage("NammaCompanion", f"Could not launch lobby {game_id}.")
            return
        if password:
            auto_pw = bool((self.cfg.get("prefs") or {}).get("auto_enter_password", True))
            if auto_pw and self.flags.get("auto_type_password_enabled", True):
                self.tray.showMessage("Joining Lobby", "Opening lobby & entering password automatically…")
                threading.Thread(target=self._run_autotype, args=(password,), daemon=True).start()
            else:
                self.tray.showMessage("Joining Lobby", "Password copied — press Ctrl+V then Enter when prompted.")

    def _run_autotype(self, password: str):
        ok, reason = launcher.auto_enter_password(password)
        if not ok:
            shot = game_state.capture_aoe2_client_jpeg()
            self.reporter.report_async(
                "autotype_failed",
                f"Auto-enter password failed: {reason}",
                level="WARNING",
                screenshot_bytes=shot,
            )

    def open_pairing_dialog(self):
        dlg = PairingDialog(self.cfg, self._on_paired, self)
        dlg.exec()

    def _on_paired(self, server_url: str, data: dict):
        self.cfg["server_url"] = server_url
        self.cfg["token"] = data.get("token") or ""
        self.cfg["device_id"] = data.get("device_id") or ""
        self.cfg["user_id"] = data.get("user_id")
        if isinstance(data.get("flags"), dict):
            self.flags.update(data["flags"])
        cfg_mod.save_config(self.cfg)
        log.info("Saved pairing config for user_id=%s device_id=%s", self.cfg["user_id"], self.cfg["device_id"])
        self._handle_ws_status("connecting")
        self.tray.showMessage("NammaCompanion", "PC paired successfully! Connecting…")

    def _set_update_ui(self, text: str, color: str = "#9aa0a6", busy: bool = False, btn_text: str = "Check update"):
        self.upd_btn.setEnabled(not busy)
        self.upd_btn.setText(btn_text)
        self.update_status_lbl.setStyleSheet(f"color: {color}; font-size: 11px;")
        self.update_status_lbl.setText(text)
        self.update_status_lbl.setVisible(bool(text))
        self.adjustSize()
        self._position()

    def _check_updates_async(self, manual: bool = False):
        if getattr(self, "_update_in_progress", False):
            return
        self._update_in_progress = True
        self._manual_update_check = bool(manual)
        if manual:
            self._set_update_ui("Checking for updates…", color="#f0ad4e", busy=True, btn_text="Checking…")
        releases_url = self.cfg.get("releases_url") or ""
        in_match = self._is_currently_in_match()

        def _work():
            try:
                if self.cfg.get("discovery_url"):
                    d = discovery.fetch_discovery(self.cfg["discovery_url"])
                    if d:
                        new_cfg, d_flags = discovery.apply_discovery(self.cfg, d)
                        self.cfg.update(new_cfg)
                        cfg_mod.save_config(self.cfg)
                        if d_flags:
                            self.flags.update(d_flags)
                res = updater.check_and_apply_update(
                    self.cfg.get("releases_url") or releases_url,
                    is_in_match=in_match,
                    on_stage=self.bridge.update_stage.emit,
                )
            except Exception as e:
                res = {"status": "error", "error": str(e)}
            self.bridge.update_result.emit(res)

        threading.Thread(target=_work, daemon=True).start()

    def _handle_update_stage(self, info: dict):
        stage = info.get("stage")
        detail = info.get("detail") or ""
        if stage == "downloading":
            self._set_update_ui(detail, color="#5bc0de", busy=True, btn_text="Downloading…")
            if getattr(self, "_manual_update_check", False):
                self.tray.showMessage("NammaCompanion Update", detail)
        elif stage == "restarting":
            self._set_update_ui(detail, color="#27b75e", busy=True, btn_text="Restarting…")
        elif stage == "checking" and getattr(self, "_manual_update_check", False):
            self._set_update_ui(detail, color="#f0ad4e", busy=True, btn_text="Checking…")

    def _handle_update_result(self, res: dict):
        self._update_in_progress = False
        status = res.get("status")
        manual = getattr(self, "_manual_update_check", False)
        self._manual_update_check = False
        if status == "error":
            err = str(res.get("error") or "unknown")
            self.reporter.report_async("update_failed", err, level="WARNING")
            if manual:
                self._set_update_ui(f"Update failed: {err}", color="#d9534f")
                self.tray.showMessage("Update Check Failed", err)
            else:
                self.upd_btn.setEnabled(True)
                self.upd_btn.setText("Check update")
        elif status == "up_to_date":
            if manual:
                self._set_update_ui(f"No updates available (v{APP_VERSION}).", color="#27b75e")
                self.tray.showMessage("NammaCompanion", f"No updates available (v{APP_VERSION}).")
            else:
                self.upd_btn.setEnabled(True)
                self.upd_btn.setText("Check update")
        elif status == "deferred":
            msg = "Update ready — will install after your current match."
            if manual:
                self._set_update_ui(msg, color="#f0ad4e")
                self.tray.showMessage("Update Ready", msg)
            else:
                self.upd_btn.setEnabled(True)
                self.upd_btn.setText("Check update")
        elif status == "skipped":
            reason = res.get("reason") or "unavailable"
            if manual:
                self._set_update_ui(f"Update check skipped ({reason}).", color="#9aa0a6")
            else:
                self.upd_btn.setEnabled(True)
                self.upd_btn.setText("Check update")
        elif status == "updated":
            msg = f"Restarting into v{res.get('version')}…"
            self._set_update_ui(msg, color="#27b75e", busy=True, btn_text="Restarting…")
            self.tray.showMessage("Updating…", msg)

    def _quit(self):
        self.ws.stop()
        self.tray.hide()
        self.app.quit()
