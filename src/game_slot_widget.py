from diag_logger import log_suppressed
import base64
from datetime import datetime
import random
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QEvent, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from auto_login import AccountCredDialog, AutoLoginController
from diag_logger import diag_log
from profile_factory import ProfileFactory


class LoginShieldOverlay(QFrame):
    """
    Tấm phủ bán trong suốt ngăn rê chuột tay làm lệch click khi AutoLogin đang chạy.
    Chỉ biến mất khi người dùng bấm chuột vào tấm phủ (đồng thời hủy tự đăng nhập) hoặc khi đăng nhập xong.
    """

    clicked_to_cancel = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            "LoginShieldOverlay { background-color: rgba(13, 17, 23, 105); border: 2px solid #58a6ff; border-radius: 4px; }"
            "QLabel { background-color: rgba(13, 17, 23, 215); color: #f0f6fc; border: 1px solid #58a6ff; "
            "border-radius: 6px; padding: 8px 14px; font-size: 12px; font-weight: bold; }"
        )
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        lay.setContentsMargins(12, 14, 12, 12)
        lbl = QLabel("🔒 Đang tự động đăng nhập (chặn rê chuột)...\n👆 Bấm chuột vào đây để tắt tấm phủ & thao tác thủ công")
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(lbl)
        self.hide()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        event.accept()
        self.hide()
        self.clicked_to_cancel.emit()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        event.accept()

# Các chuỗi cảnh báo vô hại thường lặp từ Unity WebGL trên Chromium
_SUPPRESSED_CONSOLE_SUBSTRINGS = (
    "getInternalformatParameter: invalid internalformat",
    "JS_FileSystem_Sync() is deprecated",
    "WEBGL_polygon_mode",
)


class QuietWebEnginePage(QWebEnginePage):
    """Lọc cảnh báo lặp vô hại từ Unity WebGL và chuyển tiếp gói tin WS + tín hiệu rớt mạng."""

    ws_packet_received = Signal(str, bytes)
    http_resource_captured = Signal(str, int, str, str)  # method, status, url, body_text
    ws_disconnected = Signal()
    user_input_detected = Signal()
    mouse_hold_changed = Signal(bool)  # True khi giữ chuột trái (Click & Hold), False khi thả
    mg_input_event = Signal(dict)  # Sự kiện phím/chuột tay khi đang tự học Mini-game câu cá
    boss_aggro_detected = Signal(int)  # boss_eid khi Boss đánh trúng nhân vật

    def __init__(self, profile: QWebEngineProfile, parent: QWidget | None = None) -> None:
        super().__init__(profile, parent)
        self._ws_chunks: Dict[str, dict] = {}
        self._http_chunks: Dict[str, dict] = {}

    def javaScriptConsoleMessage(self, level, message, lineNumber, sourceID) -> None:
        if message == "__TUTIEN_USER_INPUT__":
            self.user_input_detected.emit()
            return
        if message == "__TUTIEN_MOUSE_HOLD__|1":
            self.mouse_hold_changed.emit(True)
            return
        if message == "__TUTIEN_MOUSE_HOLD__|0":
            self.mouse_hold_changed.emit(False)
            return
        if message.startswith("__TUTIEN_MG_IN__|"):
            try:
                import json as _json_mg
                self.mg_input_event.emit(_json_mg.loads(message[17:]))
            except Exception as _exc:
                log_suppressed("game_slot_widget.mg_input", _exc)
            return
        if message.startswith("__TUTIEN_BOSS_AGGRO__|"):
            parts = message.split("|")
            if len(parts) >= 2:
                try:
                    self.boss_aggro_detected.emit(int(parts[1]))
                except ValueError:
                    pass
            return
        if message == "__TUTIEN_WS_CLOSED__":
            self.ws_disconnected.emit()
            return
        if message.startswith("__TUTIEN_JS_ERR__|"):
            diag_log("JS_ERR", f"[{getattr(self, '_label', 'page')}] {message[17:]}")
            return
        if message.startswith("__TUTIEN_WS_DROP__|"):
            diag_log("WS_DROP", f"Gói WS vượt trần 4MB bị bỏ qua: {message[19:]}")
            return
        if message.startswith("__TUTIEN_WS_OTHER__|"):
            diag_log("WS_OTHER", f"Phát hiện kết nối WebSocket phụ: {message[20:]}")
            return
        if message.startswith("__TUTIEN_WS_CHUNK__|"):
            # __TUTIEN_WS_CHUNK__|cid|idx|total|dir|kind|b64_part
            parts = message.split("|", 6)
            if len(parts) == 7:
                cid, idx_s, tot_s, direction, kind, part_b64 = parts[1:]
                try:
                    idx_i, tot_i = int(idx_s), int(tot_s)
                    now_c = time.monotonic()
                    if len(self._ws_chunks) > 24:
                        for ok in [k for k, v in self._ws_chunks.items() if now_c - v["ts"] > 10.0]:
                            self._ws_chunks.pop(ok, None)
                    ent = self._ws_chunks.setdefault(
                        cid, {"total": tot_i, "dir": direction, "kind": kind, "parts": {}, "ts": now_c}
                    )
                    ent["parts"][idx_i] = part_b64
                    if len(ent["parts"]) >= ent["total"]:
                        self._ws_chunks.pop(cid, None)
                        full_b64 = "".join(ent["parts"][k] for k in range(ent["total"]))
                        raw = base64.b64decode(full_b64) if kind == "B" else full_b64.encode("utf-8")
                        self.ws_packet_received.emit(direction, raw)
                except Exception as _exc:
                    log_suppressed('game_slot_widget.javaScriptConsoleMessage', _exc)
            return
        if message.startswith("__TUTIEN_HTTP__|"):
            # __TUTIEN_HTTP__|method|status|enc_url|b64
            parts = message.split("|", 4)
            if len(parts) == 5:
                method, st_s, enc_url, b64_body = parts[1:]
                try:
                    from urllib.parse import unquote
                    body_txt = base64.b64decode(b64_body).decode("utf-8", errors="replace")
                    self.http_resource_captured.emit(method, int(st_s), unquote(enc_url), body_txt)
                except Exception as _exc:
                    log_suppressed('game_slot_widget.javaScriptConsoleMessage', _exc)
            return
        if message.startswith("__TUTIEN_HTTP_CHUNK__|"):
            # __TUTIEN_HTTP_CHUNK__|cid|idx|total|method|status|enc_url|b64_part
            parts = message.split("|", 7)
            if len(parts) == 8:
                cid, idx_s, tot_s, method, st_s, enc_url, part_b64 = parts[1:]
                try:
                    idx_i, tot_i = int(idx_s), int(tot_s)
                    now_c = time.monotonic()
                    if len(self._http_chunks) > 24:
                        for ok in [k for k, v in self._http_chunks.items() if now_c - v["ts"] > 10.0]:
                            self._http_chunks.pop(ok, None)
                    ent = self._http_chunks.setdefault(
                        cid, {"total": tot_i, "method": method, "status": int(st_s), "url": enc_url, "parts": {}, "ts": now_c}
                    )
                    ent["parts"][idx_i] = part_b64
                    if len(ent["parts"]) >= ent["total"]:
                        self._http_chunks.pop(cid, None)
                        from urllib.parse import unquote
                        full_b64 = "".join(ent["parts"][k] for k in range(ent["total"]))
                        body_txt = base64.b64decode(full_b64).decode("utf-8", errors="replace")
                        self.http_resource_captured.emit(ent["method"], ent["status"], unquote(ent["url"]), body_txt)
                except Exception as _exc:
                    log_suppressed('game_slot_widget.javaScriptConsoleMessage', _exc)
            return
        if message.startswith("__TUTIEN_WS_BATCH__|"):
            batch_body = message[20:]
            for item in batch_body.split(";"):
                if not item:
                    continue
                parts = item.split("|", 2)
                if len(parts) == 3:
                    direction, kind, payload = parts[0], parts[1], parts[2]
                    try:
                        raw = base64.b64decode(payload) if kind == "B" else payload.encode("utf-8")
                        self.ws_packet_received.emit(direction, raw)
                    except Exception as _exc:
                        log_suppressed('game_slot_widget.javaScriptConsoleMessage', _exc)
            return
        if message.startswith("__TUTIEN_WS__|"):
            parts = message.split("|", 3)
            if len(parts) == 4:
                direction, kind, payload = parts[1], parts[2], parts[3]
                try:
                    raw = base64.b64decode(payload) if kind == "B" else payload.encode("utf-8")
                    self.ws_packet_received.emit(direction, raw)
                except Exception as _exc:
                    log_suppressed('game_slot_widget.javaScriptConsoleMessage', _exc)
            return

        for ignored in _SUPPRESSED_CONSOLE_SUBSTRINGS:
            if ignored in message:
                return
        if level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            diag_log("WEB_ERR", f"{sourceID}:{lineNumber} {message[:300]}")
        super().javaScriptConsoleMessage(level, message, lineNumber, sourceID)


class GameSlotWidget(QFrame):
    """Một ô tài khoản game độc lập (Lazy Load, Zoom, giải phóng RAM khi đóng)."""

    log_emitted = Signal(str, str)
    focus_requested = Signal(int)
    renamed = Signal(int, str)
    mute_changed = Signal(int, bool)
    state_changed = Signal(int, str)  # slot_index, state: idle|loading|running|error
    ws_packet_received = Signal(int, str, bytes)  # slot_index, dir, raw_bytes
    http_resource_captured = Signal(int, str, int, str, str)  # slot_index, method, status, url, body_text
    ws_disconnected = Signal(int)  # slot_index khi WebSocket đóng đột ngột (rớt mạng/bảo trì)
    credentials_changed = Signal(int, dict)  # slot_index, {username, password_enc, auto_login, prefer_quick_relogin}
    auto_login_active_changed = Signal(int, bool)  # slot_index, running
    fishing_active_changed = Signal(int, bool)  # slot_index, active (CHỈ phát khi bấm Bắt đầu/Dừng câu cá!)
    perf_state_changed = Signal(int)  # slot_index khi đổi trạng thái _in_world cần tính lại FPS/GPU
    reconnect_reload_requested = Signal(int)  # slot_index xin tải lại qua Staggered Boot Queue
    user_input_detected = Signal(int)  # slot_index khi người chơi thao tác chuột/phím thật (Manual Override)
    mouse_hold_changed = Signal(int, bool)  # slot_index, held (Click & Hold chuột trái)
    mg_input_event = Signal(int, dict)  # slot_index, {k, code, key, nx, ny, btn}
    boss_aggro_triggered = Signal(int)  # slot_index khi bị Boss target/đánh trúng
    alchemy_toggled = Signal(int, bool)  # slot_index, enabled (Tự động thu & luyện đan)

    def __init__(
        self,
        slot_index: int,
        account_id: str,
        display_name: str,
        muted: bool,
        profile_factory: ProfileFactory,
        url_provider: Callable[[], str],
        username: str = "",
        password_enc: str = "",
        auto_login: bool = False,
        prefer_quick_relogin: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.slot_index = slot_index
        self.account_id = account_id
        self.display_name = display_name
        self.muted = muted
        self.username = username
        self.password_enc = password_enc
        self.is_fishing_active: bool = False
        self.auto_login = auto_login
        self.prefer_quick_relogin = prefer_quick_relogin
        self.profile_factory = profile_factory
        self.url_provider = url_provider

        self._view: QWebEngineView | None = None
        self._page: QuietWebEnginePage | None = None
        self._is_open = False
        self._sync_mini_click_overlay()
        self._is_focused = False
        self._is_mini = False
        self._state = "idle"
        self._zoom = 1.0
        self.keep_alive_in_bg = False  # Chỉ True khi ô này đang bật Theo ĐT hoặc Hái thuốc
        self._in_world = False
        self._low_gpu_applied = False
        self._target_fps_applied = 0
        self._fps_boost_active = False
        self._fps_boost_timer = QTimer(self)
        self._fps_boost_timer.setSingleShot(True)
        self._fps_boost_timer.timeout.connect(self._end_fps_boost)
        self._reconnect_attempt = 0
        self._manual_login_canceled = False
        self._render_crash_ts: List[float] = []  # Cầu chì chống vòng lặp crash (tối đa 3 lần / 10 phút)
        self._reconnect_timer = QTimer(self)
        self._reconnect_timer.setSingleShot(True)
        self._reconnect_timer.timeout.connect(self._do_scheduled_reconnect)
        # Watchdog Treo Đêm chống DDoS: nếu ô đang mở + bật Tự đăng nhập mà kẹt ngoài game > 90s -> tự hẹn tải lại
        self._ddos_watchdog_timer = QTimer(self)
        self._ddos_watchdog_timer.setInterval(90000)
        self._ddos_watchdog_timer.timeout.connect(self._on_ddos_watchdog_tick)
        self._held_move_keys: set = set()
        self._last_bg_keys: tuple = (False, False, False, False)
        self._auto_login = AutoLoginController(
            get_view=lambda: self._view,
            log_fn=lambda msg: self.log_emitted.emit(self.display_name, msg),
            parent=self,
        )
        self._auto_login.login_timed_out.connect(self._on_auto_login_timed_out)

        self.setObjectName("GameSlotWidget")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setStyleSheet(
            "#GameSlotWidget { background-color: #161a20; border: 1px solid #2b323c; border-radius: 4px; }"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(2, 2, 2, 2)
        root.setSpacing(2)

        # Thanh tiêu đề gọn cho từng ô
        header = QWidget()
        header.setFixedHeight(28)
        header.setStyleSheet("background-color: #1e242d; border-radius: 3px;")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(6, 2, 4, 2)
        h_layout.setSpacing(3)

        self.lbl_name = QLabel(self.display_name)
        self.lbl_name.setMinimumWidth(0)
        self.lbl_name.setStyleSheet("font-weight: bold; color: #e6edf3; font-size: 12px;")

        self.lbl_exp_canco = QLabel("")
        self.lbl_exp_canco.setVisible(False)
        self.lbl_exp_canco.setToolTip("Tiến độ Tu Vi (%) và Cấp / % Căn Cơ realtime")
        self.lbl_exp_canco.setStyleSheet(
            "background-color: #132234; color: #79c0ff; border: 1px solid #26486e;"
            "border-radius: 3px; padding: 0px 5px; font-size: 10px; font-weight: bold;"
        )

        self.lbl_alchemy_timer = QLabel("")
        self.lbl_alchemy_timer.setVisible(False)
        self.lbl_alchemy_timer.setStyleSheet(
            "background-color: #1d2033; color: #d2a8ff; border: 1px solid #3c3566;"
            "border-radius: 3px; padding: 0px 5px; font-size: 11px; font-weight: bold;"
        )
        self._alchemy_batches: List[dict] = []
        self._alchemy_timer = QTimer(self)
        self._alchemy_timer.setInterval(1000)
        self._alchemy_timer.timeout.connect(self._refresh_alchemy_timer)

        self.btn_alchemy = QPushButton("🔥 Đan")
        self.btn_alchemy.setCheckable(True)
        self.btn_alchemy.setFixedHeight(20)
        self.btn_alchemy.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_alchemy.setToolTip(
            "Tự động thu đan khi chín & bỏ vào luyện tiếp.\n"
            "Mở lò, bấm Khai lô 1 mẻ đầu tiên bằng tay để tool tự nhớ công thức rồi bật nút này."
        )
        self.btn_alchemy.toggled.connect(self._on_alchemy_btn_toggled)
        self._apply_alchemy_btn_style(False)

        self.lbl_status = QLabel("Chờ")
        self.lbl_status.setStyleSheet("color: #8b949e; font-size: 11px;")

        # Cụm Zoom gọn (- | 100% | +)
        self.btn_zoom_out = self._make_small_btn("-", "Thu nhỏ giao diện ô này", min_w=20)
        self.btn_zoom_out.clicked.connect(lambda: self.adjust_zoom(-0.1))

        self.btn_zoom_reset = self._make_small_btn("100%", "Đặt lại tỷ lệ 100%", min_w=38)
        self.btn_zoom_reset.clicked.connect(lambda: self.set_zoom(1.0))

        self.btn_zoom_in = self._make_small_btn("+", "Phóng to giao diện ô này", min_w=20)
        self.btn_zoom_in.clicked.connect(lambda: self.adjust_zoom(0.1))

        self.btn_toggle = self._make_small_btn("Mở", "Mở / Đóng phiên game để tiết kiệm RAM")
        self.btn_toggle.clicked.connect(self.toggle_open)

        self.btn_reload = self._make_small_btn("⟳", "Tải lại trang game")
        self.btn_reload.setEnabled(False)
        self.btn_reload.clicked.connect(self.reload_game)

        self.btn_mute = self._make_small_btn("🔇" if self.muted else "🔊", "Tắt / Bật âm thanh ô này")
        self.btn_mute.clicked.connect(self.toggle_mute)

        self.btn_focus = self._make_small_btn("⛶", "Phóng to 1 cửa sổ / Thu về lưới")
        self.btn_focus.clicked.connect(lambda: self.focus_requested.emit(self.slot_index))

        self.btn_cred = self._make_small_btn("🔑", "Cấu hình ID/Mật khẩu & Tự đăng nhập")
        self.btn_cred.clicked.connect(self._prompt_credentials)

        self.btn_rename = self._make_small_btn("✎", "Đổi tên hiển thị tài khoản")
        self.btn_rename.clicked.connect(self._prompt_rename)

        h_layout.addWidget(self.lbl_name)
        h_layout.addWidget(self.lbl_exp_canco)
        h_layout.addWidget(self.lbl_alchemy_timer)
        h_layout.addWidget(self.btn_alchemy)
        h_layout.addStretch(1)
        h_layout.addWidget(self.lbl_status)
        h_layout.addWidget(self.btn_zoom_out)
        h_layout.addWidget(self.btn_zoom_reset)
        h_layout.addWidget(self.btn_zoom_in)
        h_layout.addWidget(self.btn_toggle)
        h_layout.addWidget(self.btn_reload)
        h_layout.addWidget(self.btn_mute)
        h_layout.addWidget(self.btn_focus)
        h_layout.addWidget(self.btn_cred)
        h_layout.addWidget(self.btn_rename)
        self._refresh_cred_button()

        # Vùng nội dung: 0 = Placeholder (chưa mở), 1 = WebView container
        self.stack = QStackedWidget()

        placeholder = QWidget()
        p_layout = QVBoxLayout(placeholder)
        p_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        p_layout.setSpacing(8)

        self.lbl_placeholder_title = QLabel(self.display_name)
        self.lbl_placeholder_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_placeholder_title.setStyleSheet("color: #c9d1d9; font-size: 14px; font-weight: bold;")

        lbl_profile = QLabel(f"Profile: profiles/{self.account_id}")
        lbl_profile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl_profile.setStyleSheet("color: #6e7681; font-size: 11px;")

        btn_big_open = QPushButton("▶ Mở game")
        btn_big_open.setFixedSize(116, 32)
        btn_big_open.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_big_open.setStyleSheet(
            "QPushButton { background-color: #238636; color: white; border: none; border-radius: 4px; font-weight: bold; }"
            "QPushButton:hover { background-color: #2ea043; }"
        )
        btn_big_open.clicked.connect(self.open_game)

        p_layout.addWidget(self.lbl_placeholder_title)
        p_layout.addWidget(lbl_profile)
        p_layout.addWidget(btn_big_open, 0, Qt.AlignmentFlag.AlignCenter)

        self.web_container = QWidget()
        self.web_layout = QVBoxLayout(self.web_container)
        self.web_layout.setContentsMargins(0, 0, 0, 0)
        self.web_container.installEventFilter(self)

        # Tấm phủ chống rê chuột khi đang tự động đăng nhập
        self.login_shield = LoginShieldOverlay(parent=self.web_container)
        self.login_shield.clicked_to_cancel.connect(self._on_shield_clicked_cancel)
        self._auto_login.running_changed.connect(self._on_auto_login_running_changed)

        # Tấm phủ trong suốt ở chế độ Mini: chặn click nhầm vào game & bấm 1 chạm để đưa cửa sổ lên màn hình chính
        self.mini_click_overlay = QPushButton("", parent=self.web_container)
        self.mini_click_overlay.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mini_click_overlay.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.mini_click_overlay.setToolTip("Bấm để đưa tài khoản này lên màn hình chính")
        self.mini_click_overlay.setStyleSheet(
            "QPushButton { background-color: transparent; border: none; }"
            "QPushButton:hover { background-color: rgba(88, 166, 255, 22); border: 2px solid rgba(88, 166, 255, 170); }"
        )
        self.mini_click_overlay.clicked.connect(lambda: self.focus_requested.emit(self.slot_index))
        self.mini_click_overlay.hide()

        self.stack.addWidget(placeholder)
        self.stack.addWidget(self.web_container)

        root.addWidget(header)
        root.addWidget(self.stack, 1)

    @staticmethod
    def _make_small_btn(text: str, tooltip: str, min_w: int = 24) -> QPushButton:
        btn = QPushButton(text)
        btn.setToolTip(tooltip)
        btn.setFixedHeight(22)
        btn.setMinimumWidth(min_w)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet(
            "QPushButton { background-color: #2b323c; color: #e6edf3; border: 1px solid #3c4450; "
            "border-radius: 3px; padding: 0 4px; font-size: 11px; }"
            "QPushButton:hover { background-color: #3a4350; }"
            "QPushButton:disabled { color: #6e7681; background-color: #1c2128; }"
        )
        return btn

    @property
    def is_open(self) -> bool:
        return self._is_open

    @property
    def state(self) -> str:
        return self._state

    def set_mini_mode(self, mini: bool) -> None:
        """Thu gọn header & cố định bề rộng khi ô nằm trên thanh màn hình thu nhỏ bên phải (chế độ 1×1)."""
        want = bool(mini)
        if want == self._is_mini:
            return
        self._is_mini = want
        self._last_bg_space = False
        hide_in_mini = (
            self.lbl_status,
            self.btn_alchemy,
            self.btn_zoom_out,
            self.btn_zoom_reset,
            self.btn_zoom_in,
            self.btn_reload,
            self.btn_mute,
            self.btn_cred,
            self.btn_rename,
        )
        for w in hide_in_mini:
            w.setVisible(not want)
        if want:
            self.lbl_alchemy_timer.setVisible(False)
            self.setMinimumWidth(250)
            self.setMaximumWidth(290)
            self.lbl_name.setStyleSheet("font-weight: bold; color: #c9d1d9; font-size: 11px;")
            self.btn_focus.setToolTip("Phóng to đưa tài khoản này lên màn hình chính")
            self.setStyleSheet(
                "#GameSlot { background-color: #11161d; border: 1px solid #2b3545; border-radius: 5px; }"
            )
        else:
            self.setMinimumWidth(0)
            self.setMaximumWidth(16777215)
            self.lbl_name.setStyleSheet("font-weight: bold; color: #e6edf3; font-size: 12px;")
            self.btn_focus.setToolTip("Phóng to 1 cửa sổ / Thu về lưới")
            self.set_focus_state(self._is_focused)
            self._refresh_alchemy_timer()
        self._sync_mini_click_overlay()
        self._apply_effective_zoom(force=True)
        QTimer.singleShot(60, lambda: self._apply_effective_zoom(force=True))
        QTimer.singleShot(250, lambda: self._apply_effective_zoom(force=True))

    def _sync_mini_click_overlay(self) -> None:
        """Hiển thị tấm phủ bấm-để-chuyển-cửa-sổ-chính khi ô đang ở chế độ Mini & đã mở game."""
        ov = getattr(self, "mini_click_overlay", None)
        if ov is None:
            return
        if self._is_mini and self._is_open:
            ov.setGeometry(self.web_container.rect())
            ov.show()
            ov.raise_()
            if self.login_shield.isVisible():
                self.login_shield.raise_()
        else:
            ov.hide()

    def _apply_effective_zoom(self, force: bool = False) -> None:
        """
        Điều phối khung render Unity WebGL (#unity-canvas):
        - Chế độ Mini: giữ zoomFactor=1.0 và dùng __tutienSetCanvasMode('mini', scale) để cấp
          viewport thật ~960px cho Unity rồi thu tỷ lệ bằng GPU transform: scale(s) (0% vỡ HUD!).
        - Chế độ thường: khôi phục __tutienSetCanvasMode('normal'|'low_gpu') và self._zoom.
        - Ghi nhận thông số chẩn đoán [MINI_UI] vào diag_YYYYMMDD.log mỗi khi đổi chế độ.
        """
        if self._view is None:
            return
        try:
            if abs(self._view.zoomFactor() - self._zoom) >= 0.005:
                if self._page is not None:
                    self._page.setZoomFactor(self._zoom)
                self._view.setZoomFactor(self._zoom)
        except Exception as _exc:
            log_suppressed('game_slot_widget._apply_effective_zoom', _exc)
        if not self._is_open or self._page is None:
            return
        want_mini_canvas = (
            self._is_mini
            and self._in_world
            and (not getattr(self._auto_login, "_active", False))
        )
        if want_mini_canvas:
            w = self._view.width() if self._view.width() >= 120 else (self.width() if self.width() >= 120 else 265)
            scale = max(0.25, min(0.45, round(w / 960.0, 3)))
            if (not force) and abs(getattr(self, "_last_mini_scale", -1.0) - scale) < 0.008:
                return
            self._last_mini_scale = scale
            # Tắt low_gpu khi đang ở Mini (low_gpu thu 50% + scale(2) sẽ làm vỡ nát HUD!)
            self._low_gpu_applied = False
            js = f"window.__tutienSetCanvasMode ? window.__tutienSetCanvasMode('mini', {scale:.4f}) : 'no_fn';"
            page_ref = self._page
            slot_lbl = self.display_name

            def _log_mini_cb(res) -> None:
                try:
                    from diag_logger import diag_log
                    diag_log("MINI_UI", f"[{slot_lbl}] mini w={w} scale={scale:.3f} -> {res}")
                except Exception as _exc:
                    log_suppressed('game_slot_widget._log_mini_cb', _exc)

            QTimer.singleShot(0, lambda: (self._is_open and self._page is page_ref and page_ref.runJavaScript(js, _log_mini_cb)))
        else:
            prev_ms = getattr(self, "_last_mini_scale", -1.0)
            if (not force) and prev_ms < 0:
                return
            self._last_mini_scale = -1.0
            mode = "low_gpu" if (self._low_gpu_applied and not self._is_mini) else "normal"
            js = f"window.__tutienSetCanvasMode && window.__tutienSetCanvasMode('{mode}', 1.0);"
            self._run_js_safe(js)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._is_mini and self._view is not None:
            self._apply_effective_zoom()

    def set_focus_state(self, focused: bool) -> None:
        self._is_focused = focused
        self.btn_focus.setText("❐" if focused else "⛶")

    def adjust_zoom(self, delta: float) -> None:
        self.set_zoom(round(self._zoom + delta, 2))

    def set_alchemy_batches(self, batches: List[dict]) -> None:
        """Cập nhật danh sách lò đan đang luyện & bật đồng hồ đếm ngược ngay bên phải đồng hồ linh dược."""
        self._alchemy_batches = [
            dict(b) for b in (batches or []) if isinstance(b, dict) and float(b.get("finish_ts", 0) or 0) > 0
        ]
        if not self._alchemy_batches:
            self._alchemy_timer.stop()
            self.lbl_alchemy_timer.setVisible(False)
            self.lbl_alchemy_timer.setText("")
            self.lbl_alchemy_timer.setToolTip("")
            return
        self.lbl_alchemy_timer.setVisible(not self._is_mini)
        self._refresh_alchemy_timer()
        if not self._alchemy_timer.isActive():
            self._alchemy_timer.start()

    def _refresh_alchemy_timer(self) -> None:
        if not self._alchemy_batches:
            self._alchemy_timer.stop()
            self.lbl_alchemy_timer.setVisible(False)
            return
        now_ts = time.time()
        total = len(self._alchemy_batches)
        ready_cnt = sum(1 for b in self._alchemy_batches if now_ts >= float(b.get("finish_ts", 0)))
        min_fin = min(float(b.get("finish_ts", 0)) for b in self._alchemy_batches)
        rem_sec = max(0, int(min_fin - now_ts))

        if ready_cnt > 0:
            self.lbl_alchemy_timer.setText(f"⚗ Xong đan! ({ready_cnt}/{total})")
            self.lbl_alchemy_timer.setStyleSheet(
                "background-color: #5c3310; color: #ffedd5; border: 1px solid #f97316;"
                "border-radius: 3px; padding: 0px 5px; font-size: 11px; font-weight: bold;"
            )
        else:
            hh = rem_sec // 3600
            mm = (rem_sec % 3600) // 60
            ss = rem_sec % 60
            t_str = f"{hh:02d}:{mm:02d}:{ss:02d}" if hh > 0 else f"{mm:02d}:{ss:02d}"
            self.lbl_alchemy_timer.setText(f"⚗ {t_str}")
            if rem_sec <= 60:
                self.lbl_alchemy_timer.setStyleSheet(
                    "background-color: #33270d; color: #f0b90b; border: 1px solid #9e6a03;"
                    "border-radius: 3px; padding: 0px 5px; font-size: 11px; font-weight: bold;"
                )
            else:
                self.lbl_alchemy_timer.setStyleSheet(
                    "background-color: #1d2033; color: #d2a8ff; border: 1px solid #3c3566;"
                    "border-radius: 3px; padding: 0px 5px; font-size: 11px; font-weight: bold;"
                )

        lines = [f"Lò Luyện Đan ({ready_cnt}/{total} mẻ xong):"]
        for b in sorted(self._alchemy_batches, key=lambda x: (int(x.get("slot", 0)), float(x.get("finish_ts", 0)))):
            f_slot = int(b.get("slot", 0))
            nm = str(b.get("pill_name") or "Đan dược")
            ft = int(b.get("finish_ts", 0))
            hhmmss = datetime.fromtimestamp(ft).strftime("%H:%M:%S") if ft > 0 else "?"
            if now_ts >= ft:
                lines.append(f"• Lò {f_slot + 1} ({nm}) — ĐÃ XONG! ({hhmmss})")
            else:
                r = max(0, int(ft - now_ts))
                lines.append(f"• Lò {f_slot + 1} ({nm}) — xong lúc {hhmmss} (còn {r // 3600:02d}:{(r % 3600) // 60:02d}:{r % 60:02d})")
        self.lbl_alchemy_timer.setToolTip("\n".join(lines))

    def _apply_alchemy_btn_style(self, enabled: bool) -> None:
        if enabled:
            self.btn_alchemy.setText("🔥 Đan: ON")
            self.btn_alchemy.setStyleSheet(
                "QPushButton { background-color: #9e3f08; color: #ffedd5; border: 1px solid #f97316;"
                " border-radius: 3px; padding: 0px 5px; font-size: 11px; font-weight: bold; }"
                "QPushButton:hover { background-color: #c2410c; }"
            )
        else:
            self.btn_alchemy.setText("🔥 Đan")
            self.btn_alchemy.setStyleSheet(
                "QPushButton { background-color: #21262d; color: #8b949e; border: 1px solid #30363d;"
                " border-radius: 3px; padding: 0px 5px; font-size: 11px; }"
                "QPushButton:hover { background-color: #30363d; color: #e6edf3; }"
            )

    def update_exp_canco(self, tu_vi_pct: float, can_co_tier: int, can_co_pct: float) -> None:
        """Cập nhật nhãn % Tu Vi và Tầng / % Căn Cơ ngay kế tên nhân vật trên thanh cửa sổ."""
        parts: List[str] = []
        if tu_vi_pct > 0.0:
            parts.append(f"TV {tu_vi_pct:.0f}%")
        if can_co_tier > 0 or can_co_pct > 0.0:
            parts.append(f"CC {can_co_tier}/10 ({can_co_pct:.0f}%)")
        if parts:
            self.lbl_exp_canco.setText(" · ".join(parts))
            self.lbl_exp_canco.setVisible(True)

    def _on_alchemy_btn_toggled(self, checked: bool) -> None:
        self._apply_alchemy_btn_style(checked)
        self.alchemy_toggled.emit(self.slot_index, checked)

    def set_alchemy_state(self, enabled: bool, tooltip: str = "") -> None:
        if self.btn_alchemy.isChecked() != enabled:
            self.btn_alchemy.blockSignals(True)
            self.btn_alchemy.setChecked(enabled)
            self.btn_alchemy.blockSignals(False)
            self._apply_alchemy_btn_style(enabled)
        if tooltip:
            self.btn_alchemy.setToolTip(tooltip)

    def set_zoom(self, factor: float) -> None:
        self._zoom = max(0.5, min(1.5, factor))
        self.btn_zoom_reset.setText(f"{int(round(self._zoom * 100))}%")
        self._apply_effective_zoom()

    def run_js(self, script: str, callback: Optional[Callable[[Any], None]] = None) -> bool:
        """API dùng cho các module mở rộng gửi lệnh JS an toàn vào ô đang mở."""
        if not self._is_open or self._page is None:
            return False
        if callback is not None:
            self._page.runJavaScript(script, callback)
        else:
            self._page.runJavaScript(script)
        return True

    def toggle_open(self) -> None:
        if self._is_open:
            self.close_game()
        else:
            self.open_game()

    def open_game(self) -> None:
        if self._is_open:
            return

        url = self.url_provider()
        profile = self.profile_factory.get_profile(self.account_id)

        self._view = QWebEngineView(self.web_container)
        self._page = QuietWebEnginePage(profile, self._view)
        self._page.setAudioMuted(self.muted)
        self._page.ws_packet_received.connect(
            self._on_page_ws_packet, Qt.ConnectionType.QueuedConnection
        )
        self._page.http_resource_captured.connect(
            self._on_page_http_resource, Qt.ConnectionType.QueuedConnection
        )
        self._page.ws_disconnected.connect(
            self._on_page_ws_disconnected, Qt.ConnectionType.QueuedConnection
        )
        self._page.user_input_detected.connect(
            self._on_page_user_input, Qt.ConnectionType.QueuedConnection
        )
        self._page.mouse_hold_changed.connect(
            lambda held: self.mouse_hold_changed.emit(self.slot_index, held),
            Qt.ConnectionType.QueuedConnection,
        )
        self._page.mg_input_event.connect(
            lambda ev: self.mg_input_event.emit(self.slot_index, ev),
            Qt.ConnectionType.QueuedConnection,
        )
        self._page.boss_aggro_detected.connect(
            lambda _eid: self.boss_aggro_triggered.emit(self.slot_index),
            Qt.ConnectionType.QueuedConnection,
        )
        self._page.renderProcessTerminated.connect(self._on_render_process_terminated)
        self._view.setPage(self._page)
        self._apply_effective_zoom()

        self._view.loadStarted.connect(self._on_load_started)
        self._view.loadProgress.connect(self._on_load_progress)
        self._view.loadFinished.connect(self._on_load_finished)

        self.web_layout.addWidget(self._view)
        self.stack.setCurrentIndex(1)

        self._is_open = True
        self._sync_mini_click_overlay()
        self.btn_toggle.setText("Đóng")
        self.btn_reload.setEnabled(True)
        self._set_state("loading", "Đang tải...", "#d29922")

        self._view.setUrl(QUrl(url))
        self.log_emitted.emit(self.display_name, f"Mở game ({url})")

    @Slot(str, bytes)
    def _on_page_ws_packet(self, direction: str, raw: bytes) -> None:
        if self._is_open:
            self.ws_packet_received.emit(self.slot_index, direction, raw)

    @Slot(str, int, str, str)
    def _on_page_http_resource(self, method: str, status: int, url: str, body_text: str) -> None:
        if self._is_open:
            self.http_resource_captured.emit(self.slot_index, method, status, url, body_text)

    @Slot()
    def _on_page_ws_disconnected(self) -> None:
        if self._is_open:
            self.ws_disconnected.emit(self.slot_index)

    @Slot()
    def _on_page_user_input(self) -> None:
        if self._is_open:
            self.user_input_detected.emit(self.slot_index)

    def _on_render_process_terminated(self, status, exit_code: int) -> None:
        """Bắt sự kiện tab chết trắng (OOM/renderer crash) với cầu chì ngắt mạch 3 lần/10 phút."""
        if not self._is_open:
            return
        if status == QWebEnginePage.RenderProcessTerminationStatus.NormalTerminationStatus:
            return
        now = time.monotonic()
        self._render_crash_ts = [t for t in self._render_crash_ts if now - t < 600.0]
        self._render_crash_ts.append(now)
        if len(self._render_crash_ts) > 3:
            self._set_state("error", "Tràn RAM", "#f85149")
            self.log_emitted.emit(
                self.display_name,
                f"🛑 Tab chết trắng >3 lần trong 10 phút (code={exit_code}) — cầu chì đã dừng tự tải lại để bảo vệ máy!",
            )
            return
        self._set_state("error", "Đang hồi phục...", "#d29922")
        self.log_emitted.emit(
            self.display_name,
            f"⚠ Tab vừa dừng đột ngột (code={exit_code}, lần {len(self._render_crash_ts)}/3) — hẹn tự tải lại sau 8s...",
        )
        QTimer.singleShot(8000, self._do_scheduled_reconnect)

    def focus_game_canvas(self) -> None:
        """Trả ngay tiêu điểm bàn phím về khung game & thẻ <canvas> Unity để bấm WASD/chiêu không cần click."""
        if not self._is_open or self._view is None:
            return
        try:
            self._view.setFocus(Qt.FocusReason.OtherFocusReason)
            fp = self._view.focusProxy()
            if fp is not None:
                fp.setFocus(Qt.FocusReason.OtherFocusReason)
        except Exception as _exc:
            log_suppressed('game_slot_widget.focus_game_canvas', _exc)
        self._run_js_safe(
            "try{window.focus();"
            "var c=document.querySelector('#unity-canvas,canvas');"
            "if(c){if(!c.hasAttribute('tabindex'))c.setAttribute('tabindex','0');c.focus({preventScroll:true});}"
            "}catch(e){}"
        )

    def _run_js_safe(self, code: str) -> None:
        """Chạy JS trên vòng lặp sự kiện Qt kế tiếp để tuyệt đối không gọi lồng vào C++ stack của Qt6WebEngineCore."""
        page_ref = self._page
        if not self._is_open or page_ref is None:
            return

        def _exec() -> None:
            if self._is_open and self._page is page_ref:
                page_ref.runJavaScript(code)

        QTimer.singleShot(0, _exec)

    def set_mg_learn_capture(self, enabled: bool) -> None:
        """Bật/tắt chế độ ghi phím+chuột JS trong trang game khi đang tự học Mini-game câu cá."""
        if not self.is_open or self._page is None:
            return
        flag = "true" if enabled else "false"
        try:
            self._page.runJavaScript(f"window.__tutienMgLearnOn = {flag};")
        except Exception as _exc:
            log_suppressed("game_slot_widget.set_mg_learn_capture", _exc)

    def send_ws_bytes(self, raw: bytes) -> bool:
        """Gửi trực tiếp 1 gói lệnh nhị phân chuẩn qua WebSocket đang mở của ô game này."""
        if not self._is_open or self._page is None or not raw:
            return False
        b64 = base64.b64encode(raw).decode("ascii")
        self._run_js_safe(f"window.__tutienSendBase64 && window.__tutienSendBase64('{b64}');")
        return True

    def set_move_keys(self, up: bool, down: bool, left: bool, right: bool) -> None:
        """Điều khiển giữ/nhả phím W/A/S/D trực tiếp vào WebEngineView (đồng bộ 100% vật lý Unity)."""
        if not self._is_open or self._view is None:
            self._held_move_keys.clear()
            return
        target = self._view.focusProxy() or self._view
        desired = set()
        if up:
            desired.add((Qt.Key.Key_W, "w"))
        if down:
            desired.add((Qt.Key.Key_S, "s"))
        if left:
            desired.add((Qt.Key.Key_A, "a"))
        if right:
            desired.add((Qt.Key.Key_D, "d"))

        # Nhả những phím không còn giữ
        for item in list(self._held_move_keys - desired):
            k, ch = item
            QApplication.postEvent(
                target, QKeyEvent(QEvent.Type.KeyRelease, int(k), Qt.KeyboardModifier.NoModifier, ch)
            )
            self._held_move_keys.discard(item)

        # Nhấn những phím mới cần giữ
        if desired - self._held_move_keys:
            target.setFocus()
            for item in list(desired - self._held_move_keys):
                k, ch = item
                QApplication.postEvent(
                    target, QKeyEvent(QEvent.Type.KeyPress, int(k), Qt.KeyboardModifier.NoModifier, ch)
                )
                self._held_move_keys.add(item)

    def boost_fps_temporarily(self, seconds: float = 6.0) -> None:
        """Tạm đẩy tab phụ lên 20 FPS trong vài giây khi Boss tung Tuyệt Sát để né vòng sáng chuẩn xác."""
        if not self._is_open:
            return
        was = self._fps_boost_active
        self._fps_boost_active = True
        self._fps_boost_timer.start(int(max(1.0, seconds) * 1000))
        if not was:
            self.perf_state_changed.emit(self.slot_index)

    def _end_fps_boost(self) -> None:
        if self._fps_boost_active:
            self._fps_boost_active = False
            self.perf_state_changed.emit(self.slot_index)

    def set_low_gpu_mode(self, enabled: bool) -> None:
        """Giảm độ phân giải render canvas WebGL cho tab phụ đã vào game để tiết kiệm GPU."""
        self.set_perf_profile(low_res=bool(enabled), target_fps=self._target_fps_applied)

    def set_perf_profile(self, low_res: bool, target_fps: int) -> None:
        """Áp dụng hồ sơ hiệu năng cho ô game: giảm độ phân giải canvas & hãm nhịp vẽ rAF thích ứng."""
        # Tuyệt đối KHÔNG bật low_res (50% + scale(2)) khi ô đang hiển thị trên thanh Mini!
        want_res = bool(low_res) and self._in_world and self._is_open and (not self._is_mini)
        want_fps = int(target_fps) if (self._is_open and target_fps > 0) else 0
        if self._page is None:
            self._low_gpu_applied = False
            self._target_fps_applied = 0
            return
        if want_res != self._low_gpu_applied:
            self._low_gpu_applied = want_res
            flag = "true" if want_res else "false"
            self._run_js_safe(f"window.__tutienSetLowGpu && window.__tutienSetLowGpu({flag});")
        if want_fps != self._target_fps_applied:
            self._target_fps_applied = want_fps
            self._run_js_safe(f"window.__tutienSetTargetFps && window.__tutienSetTargetFps({want_fps});")

    def sync_audio_suspend(self) -> None:
        """Tạm dừng/mở lại bộ trộn WebAudio (AudioContext) đồng bộ với trạng thái tắt tiếng của ô."""
        if not self._is_open or self._page is None:
            return
        flag = "true" if self.muted else "false"
        self._run_js_safe(f"window.__tutienSetAudioSuspended && window.__tutienSetAudioSuspended({flag});")

    def set_queued_state(self, queued: bool) -> None:
        """Hiển thị trạng thái đang xếp hàng chờ mở lệch pha (Staggered Boot Queue)."""
        if queued and not self._is_open:
            self.lbl_status.setText("Đợi lượt...")
            self.lbl_status.setStyleSheet("color: #8b949e; font-size: 11px;")
        elif not queued and not self._is_open and self._state == "idle":
            self.lbl_status.setText("Chờ")
            self.lbl_status.setStyleSheet("color: #8b949e; font-size: 11px;")

    def set_move_keys_bg(self, up: bool, down: bool, left: bool, right: bool) -> None:
        """Điều khiển W/A/S/D trong nền qua JS KeyboardEvent — gửi khi đổi hướng và tự làm mới mỗi 0.8s khi đang giữ phím."""
        state = (bool(up), bool(down), bool(left), bool(right))
        now = time.monotonic()
        last_ts = getattr(self, "_last_bg_keys_ts", 0.0)
        changed = state != self._last_bg_keys
        need_refresh = (not changed) and any(state) and (now - last_ts >= 0.8)
        if not changed and not need_refresh:
            return
        self._last_bg_keys = state
        self._last_bg_keys_ts = now
        if not self._is_open or self._page is None:
            return
        u = "true" if state[0] else "false"
        d = "true" if state[1] else "false"
        l = "true" if state[2] else "false"
        r = "true" if state[3] else "false"
        f = "true" if need_refresh else "false"
        self._run_js_safe(
            f"window.__tutienSetMoveKeys && window.__tutienSetMoveKeys({u},{d},{l},{r},{f});"
        )

    def release_all_move_keys(self) -> None:
        self.set_move_keys(False, False, False, False)
        self._last_bg_keys = (False, False, False, False)
        self._last_bg_keys_ts = 0.0
        if self._is_open and self._page is not None:
            self._run_js_safe("window.__tutienForceReleaseAllKeys && window.__tutienForceReleaseAllKeys();")

    def tap_dash_bg(self) -> None:
        """Nhấn 1 nhịp phím Shift (Dash/Lướt) trong nền theo hướng WASD đang giữ."""
        if not self._is_open or self._page is None:
            return
        self._run_js_safe("window.__tutienTapDash && window.__tutienTapDash();")

    def tap_auto_combat_bg(self) -> None:
        """Nhấn 1 nhịp phím ` (Backquote) trong nền để bật/tắt Tự đánh (Săn quái) thật trong Unity client."""
        if not self._is_open or self._page is None:
            return
        self._run_js_safe("window.__tutienTapAutoCombat && window.__tutienTapAutoCombat();")

    def tap_enter_bg(self) -> None:
        """Nhấn 1 nhịp phím Enter trong nền để tự tương tác Bia Truyền Thừa / vật thể gần nhất."""
        if not self._is_open or self._page is None:
            return
        self._run_js_safe("window.__tutienTapEnter && window.__tutienTapEnter();")

    def tap_escape_bg(self) -> None:
        """Nhấn 1 nhịp phím Escape trong nền để đóng khung chat nếu Enter vô tình bật chat."""
        if not self._is_open or self._page is None:
            return
        self._run_js_safe("window.__tutienTapEscape && window.__tutienTapEscape();")

    def click_world_dir_bg(self, dx: float, dy: float) -> None:
        """Gửi 1 nhịp click chuột trong vùng sân chơi an toàn để Unity tự vòng qua vật cản."""
        if not self._is_open or self._page is None:
            return
        self._run_js_safe(
            f"window.__tutienClickWorldDir && window.__tutienClickWorldDir({float(dx):.1f},{float(dy):.1f});"
        )

    @staticmethod
    def compute_safe_ground_click_frac(
        dx_world: float,
        dy_world: float,
        width: float,
        height: float,
        jitter_x: float = 0.0,
        jitter_y: float = 0.0,
    ) -> Optional[Tuple[float, float]]:
        """Quy đổi vector lệch thế giới (dx, dy) sang tọa độ tỉ lệ (xf, yf) trong vùng mặt đất tinh khiết giữa màn hình.
        Kẹp tia từ tâm (0.50, 0.50) vào hộp tâm siêu an toàn [0.34..0.66] x [0.30..0.68] (kèm đệm pixel tối thiểu
        tránh hoàn toàn Avatar, Tổ đội, Chat, Minimap + kính lúp Bản đồ, Menu trên, Thanh kỹ năng dưới, Cột icon phải).
        """
        import math

        dist = math.hypot(dx_world, dy_world)
        if dist < 1.0:
            return None
        w = float(width)
        h = float(height)
        if w < 720.0 or h < 420.0:
            return None
        px_scale = max(0.65, min(1.10, w / 1360.0))
        ox = (dx_world * px_scale) / w
        oy = (dy_world * px_scale) / h

        # Nếu đích quá sát chân (< 0.025 màn hình) đẩy nhẹ ra 0.04 để Unity nhận lệnh bước đi
        olen = math.hypot(ox, oy)
        if olen < 0.025:
            scale_up = 0.040 / max(1e-6, olen)
            ox *= scale_up
            oy *= scale_up

        # Biên hộp tâm an toàn [0.34..0.66] x [0.335..0.645] (đủ vươn 190-240px mượt không khựng, vẫn cách xa tuyệt đối HUD & Minimap)
        min_x = max(0.34, min(0.44, 290.0 / w))
        max_x = min(0.66, max(0.56, 1.0 - 290.0 / w))
        min_y = max(0.335, min(0.43, 195.0 / h))
        max_y = min(0.645, max(0.57, 1.0 - 195.0 / h))

        t = 1.0
        if ox < 0.0:
            t = min(t, (min_x - 0.50) / ox)
        elif ox > 0.0:
            t = min(t, (max_x - 0.50) / ox)
        if oy < 0.0:
            t = min(t, (min_y - 0.50) / oy)
        elif oy > 0.0:
            t = min(t, (max_y - 0.50) / oy)

        t = max(0.0, min(1.0, t))
        xf = 0.50 + t * ox + max(-0.004, min(0.004, float(jitter_x)))
        yf = 0.50 + t * oy + max(-0.004, min(0.004, float(jitter_y)))
        xf = max(0.335, min(0.665, xf))
        yf = max(0.33, min(0.65, yf))
        return (xf, yf)

    def can_ground_click_bg(self) -> bool:
        """Chỉ cho phép Ground Click ở cửa sổ chính đủ lớn (>= 720x420); cửa sổ Mini / ẩn nền dùng NavGrid + WASD."""
        if not self._is_open or self._page is None or self._view is None:
            return False
        if not self._view.isVisible():
            return False
        return self._view.width() >= 720 and self._view.height() >= 420

    def click_ground_offset_bg(self, dx_world: float, dy_world: float) -> bool:
        """Click chuột nền trực tiếp lên vùng mặt đất giữa màn hình (tránh 100% HUD, không cướp chuột Windows)."""
        if not self.can_ground_click_bg():
            return False
        vw = float(self._view.width())
        vh = float(self._view.height())
        pt = self.compute_safe_ground_click_frac(
            dx_world,
            dy_world,
            vw,
            vh,
            jitter_x=random.uniform(-0.004, 0.004),
            jitter_y=random.uniform(-0.004, 0.004),
        )
        if pt is None:
            return False
        self._run_js_safe(
            f"window.__tutienClickGroundFrac && window.__tutienClickGroundFrac({pt[0]:.4f},{pt[1]:.4f});"
        )
        return True

    def set_space_key_bg(self, pressed: bool, force: bool = False) -> None:
        """Giữ hoặc nhả phím Space trong nền qua JS KeyboardEvent (không cướp focus Windows)."""
        want = bool(pressed)
        if not force and getattr(self, "_last_bg_space", False) == want:
            return
        self._last_bg_space = want
        if not self._is_open or self._page is None:
            return
        flag = "true" if want else "false"
        f_flag = "true" if force else "false"
        self._run_js_safe(f"window.__tutienSetSpaceKey && window.__tutienSetSpaceKey({flag}, {f_flag});")

    def tap_space_bg(self, hold_ms: int = 55) -> None:
        """Nhấn 1 nhịp Space nền (dùng cho mini-game Linh Hoàn)."""
        if not self._is_open or self._page is None:
            return
        self._last_bg_space = False
        self._run_js_safe(f"window.__tutienTapSpace && window.__tutienTapSpace({int(hold_ms)});")

    def tap_arrow_bg(self, direction: str) -> None:
        """Nhấn 1 nhịp phím mũi tên nền (up/down/left/right) cho mini-game Thủy Tiễn."""
        if not self._is_open or self._page is None:
            return
        d = str(direction or "").lower()
        if d in ("up", "down", "left", "right"):
            self._run_js_safe(f"window.__tutienTapArrow && window.__tutienTapArrow('{d}');")

    def tap_skill_key_bg(self, key_name: str) -> None:
        """Nhấn 1 nhịp phím kỹ năng nền (1..6 hoặc F2) cho chế độ ⚡ Xả Skill 2 bộ."""
        if not self._is_open or self._page is None:
            return
        k = str(key_name or "")
        if k in ("1", "2", "3", "4", "5", "6", "F2"):
            self._run_js_safe(f"window.__tutienTapSkillKey && window.__tutienTapSkillKey('{k}');")

    def click_canvas_frac_bg(self, xf: float, yf: float) -> None:
        """Click chuột nền theo tỉ lệ (0..1, 0..1) trực tiếp lên #unity-canvas cho mini-game Ngư Ảnh."""
        if not self._is_open or self._page is None:
            return
        self._run_js_safe(
            f"window.__tutienClickCanvasFrac && window.__tutienClickCanvasFrac({float(xf):.4f},{float(yf):.4f});"
        )

    def set_fishing_active(self, active: bool) -> None:
        """Giữ tab câu cá luôn sống ở lớp nền (1x1) với độ phân giải gốc & 30 FPS để câu ẩn tab 100%."""
        want = bool(active)
        if self.is_fishing_active != want:
            self.is_fishing_active = want
            self.fishing_active_changed.emit(self.slot_index, want)

    def grab_view_image(self, x_frac: float, y_frac: float, w_frac: float, h_frac: float):
        """Chụp nhanh 1 vùng nhỏ (theo tỉ lệ khung) của QWebEngineView thành QImage RGB32 để đọc thanh câu cá."""
        if not self._is_open or self._view is None or not self._view.isVisible():
            return None
        vw = self._view.width()
        vh = self._view.height()
        if vw < 120 or vh < 120:
            return None
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QImage

        rx = max(0, int(vw * x_frac))
        ry = max(0, int(vh * y_frac))
        rw = max(16, min(vw - rx, int(vw * w_frac)))
        rh = max(16, min(vh - ry, int(vh * h_frac)))
        pix = self._view.grab(QRect(rx, ry, rw, rh))
        if pix.isNull():
            return None
        return pix.toImage().convertToFormat(QImage.Format.Format_RGB32)

    def eventFilter(self, obj, event) -> bool:
        if obj is self.web_container and event.type() == QEvent.Type.Resize:
            rect = self.web_container.rect()
            self.login_shield.setGeometry(rect)
            if hasattr(self, "mini_click_overlay"):
                self.mini_click_overlay.setGeometry(rect)
        return super().eventFilter(obj, event)

    @property
    def is_auto_login_active(self) -> bool:
        return bool(self._auto_login._active)

    def _on_auto_login_running_changed(self, running: bool) -> None:
        if running:
            self.login_shield.setGeometry(self.web_container.rect())
            self.login_shield.show()
            self.login_shield.raise_()
        else:
            self.login_shield.hide()
        # Khi AutoLogin đang chạy trên ô Mini -> trả canvas về chế độ normal để dò & click nút đăng nhập chuẩn 100%
        self._apply_effective_zoom(force=True)
        self.auto_login_active_changed.emit(self.slot_index, running)

    def _on_shield_clicked_cancel(self) -> None:
        self._manual_login_canceled = True
        self._auto_login.cancel()
        self.log_emitted.emit(self.display_name, "Đã hủy tự đăng nhập theo thao tác người dùng.")

    def _on_auto_login_timed_out(self, reason: str) -> None:
        try:
            from feature_verifier import get_verifier
            ver = get_verifier()
            if ver.get_meta("AUTO_LOGIN", self.account_id) is not None:
                ver.finish("AUTO_LOGIN", self.account_id, "FAIL", reason, slot_name=self.display_name)
        except Exception as _exc:
            log_suppressed('game_slot_widget._on_auto_login_timed_out', _exc)
        if self._is_open and self.auto_login and (not self._in_world) and (not self._manual_login_canceled):
            self.schedule_auto_reconnect(reason)

    def _on_ddos_watchdog_tick(self) -> None:
        """Watchdog Treo Đêm: nếu ô đang mở + bật Tự đăng nhập mà kẹt ngoài game > 90s (trắng trang/treo Unity/DDoS) -> tự tải lại."""
        if (
            self._is_open
            and self.auto_login
            and (not self._in_world)
            and (not self._manual_login_canceled)
            and (not self._reconnect_timer.isActive())
        ):
            self.schedule_auto_reconnect("Kẹt ngoài game quá 90s (server DDoS/treo tải)")

    def schedule_auto_reconnect(self, reason: str = "Mất kết nối") -> None:
        """Tự động tải lại & đăng nhập lại với nhịp giãn backoff thông minh chống bảo trì/DDoS (15s -> 30s -> 60s -> 120s)."""
        if not self._is_open or not self.auto_login or self._reconnect_timer.isActive():
            return
        self._in_world = False
        delays = (15, 30, 60, 120)
        base_sec = delays[min(self._reconnect_attempt, len(delays) - 1)]
        wait_sec = max(10.0, base_sec + random.uniform(-3.0, 10.0))
        self._reconnect_attempt += 1
        # Giãn nhịp Watchdog treo đêm tương ứng khi bảo trì kéo dài
        self._ddos_watchdog_timer.setInterval(120000 if self._reconnect_attempt >= 3 else 90000)
        self.log_emitted.emit(
            self.display_name,
            f"🔌 {reason} — sẽ tự tải lại & đăng nhập sau {wait_sec:.1f}s (lần {self._reconnect_attempt})...",
        )
        self._reconnect_timer.start(int(wait_sec * 1000))

    def _do_scheduled_reconnect(self) -> None:
        if not self._is_open or not self.auto_login:
            return
        self.log_emitted.emit(self.display_name, "🔄 Đưa vào hàng đợi tải lại & đăng nhập lại...")
        self.reconnect_reload_requested.emit(self.slot_index)

    def on_login_stage(self, stage: str) -> None:
        """Nhận mốc đăng nhập từ PacketDecoder ('login_ready' | 'char_select' | 'in_world')."""
        if stage == "in_world":
            self._in_world = True
            self._manual_login_canceled = False
            self._reconnect_attempt = 0
            self._reconnect_timer.stop()
            self._ddos_watchdog_timer.stop()
            # Khi đổi nhân vật trong cùng tab -> hủy AutoLogin còn chạy nền & ép đồng bộ lại hồ sơ FPS/GPU chuẩn
            if self._auto_login._active:
                self._auto_login.cancel()
            try:
                from feature_verifier import get_verifier
                ver = get_verifier()
                if ver.get_meta("AUTO_LOGIN", self.account_id) is not None:
                    ver.finish("AUTO_LOGIN", self.account_id, "PASS", "Đã vào thế giới thành công!", slot_name=self.display_name)
            except Exception as _exc:
                log_suppressed('game_slot_widget.on_login_stage', _exc)
            self._low_gpu_applied = False
            self._target_fps_applied = -1
            self.perf_state_changed.emit(self.slot_index)
            self._apply_effective_zoom(force=True)
        elif stage == "char_select":
            try:
                from feature_verifier import get_verifier
                get_verifier().step("AUTO_LOGIN", self.account_id, "CHAR_SELECT")
            except Exception as _exc:
                log_suppressed('game_slot_widget.on_login_stage', _exc)
        elif stage == "login_ready":
            was_in_world = self._in_world
            self._in_world = False
            self.set_perf_profile(False, 0)
            self._apply_effective_zoom(force=True)
            if self.auto_login:
                try:
                    from feature_verifier import get_verifier
                    get_verifier().begin(
                        "AUTO_LOGIN",
                        self.account_id,
                        self.display_name,
                        detail=f"LOGIN_READY(mini={self._is_mini})",
                        timeout_sec=90.0,
                    )
                except Exception as _exc:
                    log_suppressed('game_slot_widget.on_login_stage', _exc)
            if was_in_world and self.auto_login and not self._auto_login._active:
                self._auto_login.start_for_session(
                    username=self.username,
                    password_enc=self.password_enc,
                    prefer_quick_relogin=self.prefer_quick_relogin,
                )
        self._auto_login.on_login_stage(stage)

    def close_game(self) -> None:
        if not self._is_open:
            return

        self._reconnect_timer.stop()
        self._ddos_watchdog_timer.stop()
        self._reconnect_attempt = 0
        self._manual_login_canceled = False
        self._in_world = False
        self._low_gpu_applied = False
        self._target_fps_applied = 0
        self._fps_boost_active = False
        self._fps_boost_timer.stop()
        self.release_all_move_keys()
        self._auto_login.cancel()
        if self._view is not None:
            self.web_layout.removeWidget(self._view)
            self._view.setUrl(QUrl("about:blank"))
            if self._page is not None:
                self._page.deleteLater()
                self._page = None
            self._view.deleteLater()
            self._view = None

        self._is_open = False
        self._sync_mini_click_overlay()
        self.stack.setCurrentIndex(0)
        self.btn_toggle.setText("Mở")
        self.btn_reload.setEnabled(False)
        self._set_state("idle", "Chờ", "#8b949e")
        self.log_emitted.emit(self.display_name, "Đã đóng phiên để giải phóng RAM")

    def reload_game(self) -> None:
        if self._is_open and self._view is not None:
            self._in_world = False
            self._manual_login_canceled = False
            self._low_gpu_applied = False
            self._target_fps_applied = 0
            self.release_all_move_keys()
            self._auto_login.cancel()
            if self.auto_login:
                self._ddos_watchdog_timer.start()
            url = self.url_provider()
            self._view.setUrl(QUrl(url))
            self.log_emitted.emit(self.display_name, f"Tải lại ({url})")

    def toggle_mute(self) -> None:
        self.set_muted(not self.muted)

    def set_muted(self, muted: bool) -> None:
        self.muted = muted
        self.btn_mute.setText("🔇" if self.muted else "🔊")
        if self._page is not None:
            self._page.setAudioMuted(self.muted)
            self.sync_audio_suspend()
        self.mute_changed.emit(self.slot_index, self.muted)

    def set_display_name(self, new_name: str, emit_signal: bool = True) -> None:
        cleaned = new_name.strip()
        if cleaned and cleaned != self.display_name:
            self.display_name = cleaned
            self.lbl_name.setText(cleaned)
            self.lbl_placeholder_title.setText(cleaned)
            if emit_signal:
                self.renamed.emit(self.slot_index, cleaned)

    def _refresh_cred_button(self) -> None:
        has_user = bool(self.username)
        has_pw = bool(self.password_enc)
        if self.auto_login:
            self.btn_cred.setStyleSheet(
                "QPushButton { background-color: #1f4d2e; color: #7ee787; border: 1px solid #2ea043; "
                "border-radius: 3px; padding: 0 4px; font-size: 11px; }"
                "QPushButton:hover { background-color: #266038; }"
            )
            tip = f"Tài khoản: {self.username or '(chỉ bấm Vào lại)'} · Tự đăng nhập: BẬT"
        elif has_user or has_pw:
            self.btn_cred.setStyleSheet(
                "QPushButton { background-color: #2c2210; color: #f2cc60; border: 1px solid #9e6a03; "
                "border-radius: 3px; padding: 0 4px; font-size: 11px; }"
                "QPushButton:hover { background-color: #3d2e14; }"
            )
            tip = f"Tài khoản: {self.username or '(chưa nhập ID)'} · Tự đăng nhập: TẮT"
        else:
            self.btn_cred.setStyleSheet(
                "QPushButton { background-color: #2b323c; color: #e6edf3; border: 1px solid #3c4450; "
                "border-radius: 3px; padding: 0 4px; font-size: 11px; }"
                "QPushButton:hover { background-color: #3a4350; }"
            )
            tip = "Cấu hình ID/Mật khẩu (mã hóa DPAPI) & Tự đăng nhập"
        self.btn_cred.setToolTip(tip)

    def _prompt_credentials(self) -> None:
        dlg = AccountCredDialog(
            slot_name=self.display_name,
            username=self.username,
            has_password=bool(self.password_enc),
            auto_login=self.auto_login,
            prefer_quick_relogin=self.prefer_quick_relogin,
            parent=self.window(),
        )
        if dlg.exec() == AccountCredDialog.DialogCode.Accepted:
            creds = dlg.get_result(self.password_enc)
            self.username = creds["username"]
            self.password_enc = creds["password_enc"]
            self.auto_login = creds["auto_login"]
            self.prefer_quick_relogin = creds["prefer_quick_relogin"]
            self._refresh_cred_button()
            self.credentials_changed.emit(self.slot_index, creds)
            status = "BẬT" if self.auto_login else "TẮT"
            self.log_emitted.emit(
                self.display_name,
                f"Đã lưu tài khoản '{self.username or '(Vào lại nhanh)'}' (Tự đăng nhập: {status})",
            )

    def _prompt_rename(self) -> None:
        new_name, ok = QInputDialog.getText(
            self, "Đổi tên tài khoản", "Nhập tên hiển thị mới:", text=self.display_name
        )
        cleaned = new_name.strip()
        if ok and cleaned:
            self.set_display_name(cleaned, emit_signal=True)
            self.log_emitted.emit(self.account_id, f"Đổi tên thành '{cleaned}'")

    def _set_state(self, state_code: str, text: str, color: str) -> None:
        self._state = state_code
        self.lbl_status.setText(text)
        self.lbl_status.setStyleSheet(f"color: {color}; font-size: 11px;")
        self.state_changed.emit(self.slot_index, state_code)

    def _on_load_started(self) -> None:
        self._set_state("loading", "Đang tải...", "#d29922")
        self._manual_login_canceled = False
        if self.auto_login and not self._in_world:
            self._ddos_watchdog_timer.start()

    def _on_load_progress(self, progress: int) -> None:
        if progress < 100:
            self.lbl_status.setText(f"{progress}%")
            self.lbl_status.setStyleSheet("color: #d29922; font-size: 11px;")

    def _on_load_finished(self, ok: bool) -> None:
        if ok:
            self._set_state("running", "Đang chạy", "#3fb950")
            self.sync_audio_suspend()
            self.perf_state_changed.emit(self.slot_index)
            self._apply_effective_zoom(force=True)
            QTimer.singleShot(250, lambda: self._apply_effective_zoom(force=True))
            QTimer.singleShot(1000, lambda: self._apply_effective_zoom(force=True))
            self.log_emitted.emit(self.display_name, "Tải trang game hoàn tất")
            if self.auto_login:
                self._auto_login.start_for_session(
                    username=self.username,
                    password_enc=self.password_enc,
                    prefer_quick_relogin=self.prefer_quick_relogin,
                )
        else:
            self._set_state("error", "Lỗi tải", "#f85149")
            self.log_emitted.emit(self.display_name, "Lỗi khi tải trang game")
            if self.auto_login and not self._manual_login_canceled:
                self.schedule_auto_reconnect("Lỗi tải trang (server DDoS/quá tải)")
