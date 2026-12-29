from typing import Callable, Optional, Tuple

from PySide6.QtCore import QEvent, QObject, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QKeyEvent, QMouseEvent
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from credential_store import decrypt_secret, encrypt_secret
from diag_logger import diag_log


class AccountCredDialog(QDialog):
    """Hộp thoại cấu hình ID/Password cố định (mã hóa Windows DPAPI) và tùy chọn Tự đăng nhập cho 1 ô."""

    def __init__(
        self,
        slot_name: str,
        username: str,
        has_password: bool,
        auto_login: bool,
        prefer_quick_relogin: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._cleared_password = False
        self._had_password = has_password

        self.setWindowTitle(f"🔑 Tài khoản — {slot_name}")
        self.setMinimumWidth(380)
        self.setStyleSheet(
            "QDialog { background-color: #161b22; color: #e6edf3; }"
            "QLabel { color: #e6edf3; font-size: 12px; }"
            "QLineEdit { background-color: #0d1117; color: #f0f6fc; border: 1px solid #30363d; "
            "border-radius: 4px; padding: 6px 8px; font-size: 12px; }"
            "QLineEdit:focus { border-color: #58a6ff; }"
            "QCheckBox { color: #e6edf3; font-size: 12px; }"
            "QPushButton { background-color: #21262d; color: #e6edf3; border: 1px solid #30363d; "
            "border-radius: 4px; padding: 6px 12px; font-size: 12px; }"
            "QPushButton:hover { background-color: #30363d; }"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(8)

        lbl_hdr = QLabel(f"🔑 Thiết lập đăng nhập cho: <b>{slot_name}</b>")
        lbl_hdr.setStyleSheet("font-size: 13px; color: #79c0ff;")
        root.addWidget(lbl_hdr)

        root.addWidget(QLabel("Tên đăng nhập (ID):"))
        self.ed_user = QLineEdit(username)
        self.ed_user.setPlaceholderText("Nhập tài khoản game (VD: cs1)")
        root.addWidget(self.ed_user)

        root.addWidget(QLabel("Mật khẩu:"))
        self.ed_pass = QLineEdit()
        self.ed_pass.setEchoMode(QLineEdit.EchoMode.Password)
        if has_password:
            self.ed_pass.setPlaceholderText("•••••••• (đã lưu — để trống nếu giữ nguyên)")
        else:
            self.ed_pass.setPlaceholderText("Nhập mật khẩu")
        root.addWidget(self.ed_pass)

        self.chk_show_pass = QCheckBox("Hiện mật khẩu")
        self.chk_show_pass.toggled.connect(
            lambda checked: self.ed_pass.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
            )
        )
        root.addWidget(self.chk_show_pass)

        self.chk_auto = QCheckBox("Tự động đăng nhập khi mở game / tải lại")
        self.chk_auto.setChecked(auto_login)
        root.addWidget(self.chk_auto)

        self.chk_quick = QCheckBox("Ưu tiên bấm nhanh \"Vào lại tài khoản\" nếu đã ghi nhớ")
        self.chk_quick.setChecked(prefer_quick_relogin)
        root.addWidget(self.chk_quick)

        lbl_note = QLabel("🔒 Mật khẩu được mã hóa bằng Windows DPAPI (chỉ giải mã được trên máy & user này).")
        lbl_note.setWordWrap(True)
        lbl_note.setStyleSheet("color: #8b949e; font-size: 11px;")
        root.addWidget(lbl_note)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        btn_clear = QPushButton("🗑 Xóa MK")
        btn_clear.setToolTip("Xóa mật khẩu đã lưu của ô này")
        btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear.setStyleSheet(
            "QPushButton { background-color: #6e2020; border-color: #9e3030; color: white; }"
            "QPushButton:hover { background-color: #8b2626; }"
        )
        btn_clear.clicked.connect(self._on_clear_password)

        btn_cancel = QPushButton("Hủy")
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.clicked.connect(self.reject)

        btn_save = QPushButton("💾 Lưu")
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save.setStyleSheet(
            "QPushButton { background-color: #238636; border-color: #2ea043; color: white; font-weight: bold; }"
            "QPushButton:hover { background-color: #2ea043; }"
        )
        btn_save.clicked.connect(self.accept)

        btn_row.addWidget(btn_clear)
        btn_row.addStretch()
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_save)
        root.addLayout(btn_row)

    def _on_clear_password(self) -> None:
        self._cleared_password = True
        self._had_password = False
        self.ed_pass.clear()
        self.ed_pass.setPlaceholderText("Đã xóa mật khẩu đã lưu")

    def get_result(self, existing_password_enc: str) -> dict:
        new_pass = self.ed_pass.text()
        if self._cleared_password and not new_pass:
            password_enc = ""
        elif new_pass:
            password_enc = encrypt_secret(new_pass)
        else:
            password_enc = existing_password_enc

        return {
            "username": self.ed_user.text().strip(),
            "password_enc": password_enc,
            "auto_login": self.chk_auto.isChecked(),
            "prefer_quick_relogin": self.chk_quick.isChecked(),
        }


class AutoLoginController(QObject):
    """
    Bộ điều khiển tự động đăng nhập + tự vào nhân vật cho Unity WebGL (Bát Hoang Lục):
    - Độc lập hoàn toàn với tỷ lệ màn hình (Xem 1 ngang, Xem 4, Xem 8, hay dọc):
      dò trực tiếp neo nút 'Chơi ngay' và nút tím 'Vào lại tài khoản' dọc trục giữa.
    - Tầng 1: Ưu tiên bấm nhanh nút tím 'Vào lại tài khoản ...' nếu có.
    - Tầng 2: Dự phòng điền ID + Mật khẩu (giải mã DPAPI) rồi bấm 'Vào game'.
    - Tầng 3: Khi nhận gói 0x43 (màn hình Chọn nhân vật), tự động bấm nút 'Vào game'
      của nhân vật đang chọn sẵn và dừng hẳn khi nhận gói 0x44 (đã vào thế giới).
    """

    running_changed = Signal(bool)
    login_timed_out = Signal(str)  # phát khi đăng nhập quá thời gian chờ (server DDoS/lag) để GameSlotWidget tự tải lại

    def __init__(
        self,
        get_view: Callable[[], Optional[QWebEngineView]],
        log_fn: Callable[[str], None],
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._get_view = get_view
        self._log = log_fn

        self._active = False
        self._in_world = False
        # idle | waiting_login | quick_sent | form_sent | char_select | done
        self._stage = "idle"
        self._poll_count = 0
        self._username = ""
        self._password = ""
        self._prefer_quick = True
        self._last_anchors: Optional[dict] = None
        self._char_enter_attempts = 0

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(1500)
        self._poll_timer.timeout.connect(self._on_poll_tick)

        self._fallback_timer = QTimer(self)
        self._fallback_timer.setSingleShot(True)
        self._fallback_timer.timeout.connect(self._on_quick_timeout)

        self._verify_timer = QTimer(self)
        self._verify_timer.setSingleShot(True)
        self._verify_timer.timeout.connect(self._on_step_timeout)

    def start_for_session(
        self,
        username: str,
        password_enc: str,
        prefer_quick_relogin: bool,
    ) -> None:
        self.cancel()
        self._username = username.strip()
        self._password = decrypt_secret(password_enc)
        self._prefer_quick = prefer_quick_relogin

        if not self._prefer_quick and (not self._username or not self._password):
            return

        self._active = True
        self._in_world = False
        self._stage = "waiting_login"
        self._poll_count = 0
        self._last_anchors = None
        self._char_enter_attempts = 0
        self._poll_timer.start()
        self.running_changed.emit(True)
        diag_log("AUTO_LOGIN", f"start_for_session user='{self._username}' has_pwd={bool(self._password)} prefer_quick={self._prefer_quick}")
        self._log("Tự đăng nhập: đang chờ màn hình đăng nhập Unity sẵn sàng...")

    def on_login_stage(self, stage: str) -> None:
        """Nhận mốc trạng thái từ PacketDecoder: 'login_ready' (0x40), 'char_select' (0x43), 'in_world' (0x44)."""
        if stage == "in_world":
            was_running = self._active and self._stage != "done"
            self._in_world = True
            self._stop_timers()
            self._active = False
            self._stage = "done"
            if was_running:
                self.running_changed.emit(False)
                diag_log("AUTO_LOGIN", f"in_world SUCCESS user='{self._username}'")
                self._log("Tự đăng nhập & vào nhân vật thành công!")
            return

        if not self._active or self._in_world:
            return
        diag_log("AUTO_LOGIN", f"on_login_stage('{stage}') cur_stage='{self._stage}' user='{self._username}'")

        if stage == "login_ready" and self._stage == "waiting_login":
            # Server đã phản hồi 0x40 -> chờ 1.2s cho giao diện ổn định rồi kiểm tra
            QTimer.singleShot(1200, self._on_poll_tick)

        elif stage == "char_select" and self._stage in ("waiting_login", "quick_sent", "form_sent"):
            self._stop_timers()
            self._stage = "char_select"
            self._char_enter_attempts = 0
            self._log("Đã đăng nhập — chờ 2.5s cho màn hình Chọn nhân vật ổn định rồi bấm 'Vào game'...")
            QTimer.singleShot(2500, self._click_enter_character)

    def cancel(self) -> None:
        was_active = self._active
        self._stop_timers()
        self._active = False
        self._in_world = False
        self._stage = "idle"
        self._password = ""
        self._last_anchors = None
        if was_active:
            self.running_changed.emit(False)

    def _stop_timers(self) -> None:
        self._poll_timer.stop()
        self._fallback_timer.stop()
        self._verify_timer.stop()

    def _on_poll_tick(self) -> None:
        if not self._active or self._in_world or self._stage != "waiting_login":
            self._poll_timer.stop()
            return

        view = self._get_view()
        if view is None or not view.isVisible() or view.width() < 120 or view.height() < 120:
            return

        self._poll_count += 1
        if self._poll_count > 35:  # ~42 giây tối đa khi tab đang hiển thị
            self._log("Tự đăng nhập: quá thời gian chờ màn hình đăng nhập (tự dừng).")
            self.cancel()
            return

        img = view.grab().toImage()
        if img.isNull():
            return

        anchors = self._detect_login_anchors(img, view.width(), view.height())
        if anchors is None:
            return

        self._last_anchors = anchors
        self._poll_timer.stop()

        if self._prefer_quick and anchors["quick_pos"] is not None:
            px, py = anchors["quick_pos"]
            self._stage = "quick_sent"
            self._log(f"Phát hiện nút 'Vào lại tài khoản' ({int(px)}, {int(py)}) — bấm sau 0.8s...")
            QTimer.singleShot(800, lambda: self._do_quick_click(view, px, py))
            self._fallback_timer.start(6500)
            return

        if self._username and self._password:
            QTimer.singleShot(800, lambda: self._run_form_login(view, anchors))
        else:
            self._log("Tự đăng nhập: chưa thấy nút 'Vào lại tài khoản' và chưa lưu ID/Mật khẩu.")
            self.cancel()

    def _do_quick_click(self, view: QWebEngineView, px: float, py: float) -> None:
        if not self._active or self._in_world or self._stage != "quick_sent":
            return
        self._send_click(view, px, py)

    def _on_quick_timeout(self) -> None:
        if not self._active or self._in_world or self._stage != "quick_sent":
            return
        view = self._get_view()
        if view is not None and self._last_anchors is not None and self._username and self._password:
            self._log("Nút 'Vào lại tài khoản' chưa vào được — chuyển sang điền ID/Mật khẩu...")
            self._run_form_login(view, self._last_anchors)
        else:
            self._log("Tự đăng nhập: nút 'Vào lại tài khoản' chưa phản hồi (dừng tránh lặp).")
            self.cancel()

    def _on_step_timeout(self) -> None:
        if not self._active or self._in_world:
            return
        reason = "Đăng nhập quá thời gian chờ"
        if self._stage == "form_sent":
            reason = "Chưa nhận phản hồi sau khi bấm 'Vào game' (server DDoS/lag)"
            self._log(f"Tự đăng nhập: {reason} -> hẹn tải lại.")
        elif self._stage == "char_select":
            reason = "Chưa vào được thế giới sau khi chọn nhân vật (server DDoS/lag)"
            self._log(f"Tự đăng nhập: {reason} -> hẹn tải lại.")
        self.cancel()
        self.login_timed_out.emit(reason)

    def _run_form_login(self, view: QWebEngineView, anchors: dict) -> None:
        if not self._active or self._in_world:
            return
        self._stage = "form_sent"
        ux, uy = anchors["user_pos"]
        px, py = anchors["pass_pos"]
        bx, by = anchors["login_pos"]

        self._log(f"Đang điền chậm rãi tài khoản '{self._username}' -> mật khẩu -> bấm 'Vào game'...")

        # Bước 1: Click ô Tài khoản (~220ms) -> chờ 500ms focus -> xóa cũ + gõ username (60ms/ký tự)
        self._send_click(view, ux, uy)
        t = 600
        QTimer.singleShot(t, lambda: self._fill_field(view, self._username))
        t += 300 + len(self._username) * 60 + 500

        # Bước 2: Click ô Mật khẩu (~220ms) -> chờ 500ms focus -> xóa cũ + gõ password (60ms/ký tự)
        QTimer.singleShot(t, lambda: self._send_click(view, px, py))
        t += 600
        QTimer.singleShot(t, lambda: self._fill_field(view, self._password))
        t += 300 + len(self._password) * 60 + 550

        # Bước 3: Bấm nút "Vào game"
        QTimer.singleShot(t, lambda: self._click_login_btn(view, bx, by))

    def _fill_field(self, view: QWebEngineView, text: str) -> None:
        if not self._active or self._in_world or self._stage != "form_sent":
            return
        self._send_key(view, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier, "")
        QTimer.singleShot(
            100,
            lambda: self._send_key(view, Qt.Key.Key_Backspace, Qt.KeyboardModifier.NoModifier, ""),
        )
        QTimer.singleShot(240, lambda: self._send_text(view, text))

    def _click_login_btn(self, view: QWebEngineView, x: float, y: float) -> None:
        if not self._active or self._in_world or self._stage != "form_sent":
            return
        self._send_click(view, x, y)
        self._verify_timer.start(10000)

    def _click_enter_character(self) -> None:
        if not self._active or self._in_world or self._stage != "char_select":
            return
        view = self._get_view()
        if view is None or not view.isVisible():
            self.cancel()
            return

        self._char_enter_attempts += 1
        img = view.grab().toImage()
        pos = self._find_enter_char_button(img, view.width(), view.height()) if not img.isNull() else None
        ex, ey = pos if pos is not None else (view.width() * 0.5, view.height() * 0.945)

        self._log(
            f"Bấm 'Vào game' ({int(ex)}, {int(ey)}) lần {self._char_enter_attempts} để vào nhân vật đang chọn sẵn..."
        )
        self._send_click(view, ex, ey)
        if self._char_enter_attempts < 2:
            # Nếu sau 3.5s vẫn chưa nhận gói 0x44 (vào thế giới), thử bấm lại 1 lần nữa
            QTimer.singleShot(3500, self._click_enter_character)
        else:
            self._verify_timer.start(8000)

    @classmethod
    def _detect_login_anchors(cls, img: QImage, view_w: int, view_h: int) -> Optional[dict]:
        """
        Dò vị trí các nút trên màn hình đăng nhập độc lập với tỷ lệ màn hình (ngang/dọc/ô nhỏ):
        - Quét dọc trục giữa x = W/2 tìm dải nút xanh-tím 'Chơi ngay' (Cluster 0)
          và dải nút tím 'Vào lại tài khoản ...' nằm ngay phía dưới (Cluster 1, nếu có).
        - Suy ra chính xác tọa độ ô Tài khoản, ô Mật khẩu, nút Vào game theo chiều cao chuẩn `bh` của nút.
        """
        iw, ih = img.width(), img.height()
        if iw < 100 or ih < 100:
            return None

        cx_img = iw // 2
        y_min = int(ih * 0.38)
        y_max = int(ih * 0.92)

        band_ys = []
        for y in range(y_min, y_max):
            c = img.pixelColor(cx_img, y)
            r, g, b = c.red(), c.green(), c.blue()
            if b >= 110 and (b - g) >= 35 and (b - r) >= 15 and r >= 45:
                band_ys.append(y)

        if not band_ys:
            return None

        clusters = [[band_ys[0], band_ys[0]]]
        for y in band_ys[1:]:
            if y <= clusters[-1][1] + 5:
                clusters[-1][1] = y
            else:
                clusters.append([y, y])

        min_bh = 4 if ih < 320 else 6
        valid = [(a, b, b - a + 1, (a + b) / 2.0) for a, b in clusters if (b - a + 1) >= min_bh]
        if not valid:
            return None

        # Cluster 0 luôn là nút 'Chơi ngay' ở đáy hộp đăng nhập
        _, _, bh, y_anchor = valid[0]

        # Kiểm tra xác nhận có nền tối của ô nhập phía trên (tránh nhận nhầm cảnh game có màu tím)
        check_y = max(0, min(ih - 1, int(y_anchor - bh * 5.14)))
        c_in = img.pixelColor(cx_img, check_y)
        if not (c_in.red() < 65 and c_in.green() < 65 and c_in.blue() < 75):
            return None

        sx = view_w / float(iw)
        sy = view_h / float(ih)
        cx_v = view_w * 0.5

        quick_pos = None
        for _, _, bh2, y2 in valid[1:]:
            dist_ratio = (y2 - y_anchor) / float(bh)
            if 3.2 <= dist_ratio <= 7.0:
                quick_pos = (cx_v, y2 * sy)
                break

        return {
            "user_pos": (cx_v, (y_anchor - bh * 8.19) * sy),
            "pass_pos": (cx_v, (y_anchor - bh * 5.14) * sy),
            "login_pos": (cx_v - (bh * 3.17) * sx, (y_anchor - bh * 2.03) * sy),
            "quick_pos": quick_pos,
        }

    @classmethod
    def _find_enter_char_button(cls, img: QImage, view_w: int, view_h: int) -> Optional[Tuple[float, float]]:
        """Dò nút 'Vào game' màu nâu vàng nằm ở giữa phía đáy màn hình Chọn nhân vật."""
        iw, ih = img.width(), img.height()
        if iw < 100 or ih < 100:
            return None

        cx_img = iw // 2
        y_start = int(ih * 0.80)
        y_end = int(ih * 0.99)
        brown_ys = []
        for y in range(y_start, y_end):
            c = img.pixelColor(cx_img, y)
            if c.red() >= 115 and c.green() >= 75 and (c.red() - c.blue()) >= 25:
                brown_ys.append(y)

        min_brown = 4 if ih < 320 else 6
        if len(brown_ys) >= min_brown:
            mid_y = brown_ys[len(brown_ys) // 2]
            return (view_w * 0.5, mid_y * (view_h / float(ih)))
        return None

    @staticmethod
    def _target_widget(view: QWebEngineView) -> QWidget:
        return view.focusProxy() or view

    @classmethod
    def _is_background_view(cls, view: QWebEngineView) -> bool:
        """Kiểm tra xem view này có đang nằm ở lớp nền phía sau ô tiêu điểm 1x1 hay không."""
        w = view.parentWidget()
        while w is not None:
            if hasattr(w, "_is_focused") and hasattr(w, "is_auto_login_active"):
                # Nếu đang ở chế độ 1x1 và ô này không phải ô đang xem chính -> chạy nền!
                grp = w.parentWidget()
                if grp is not None and getattr(grp, "view_mode", 4) == 1 and not getattr(w, "_is_focused", False):
                    return True
                return False
            w = w.parentWidget()
        return False

    @classmethod
    def _send_click(cls, view: QWebEngineView, x: float, y: float) -> None:
        """
        Gửi click vào Unity WebGL:
        - Nếu tab nằm ở lớp nền (1x1): bắn JS PointerEvent/MouseEvent trực tiếp lên #unity-canvas (KHÔNG cướp focus của bạn!).
        - Nếu tab đang hiển thị chính: dùng QMouseEvent chuẩn như cũ.
        """
        if cls._is_background_view(view) and view.page() is not None:
            zoom = view.zoomFactor() or 1.0
            cx = x / zoom
            cy = y / zoom
            js = (
                "(function(cx,cy){"
                "var cv=document.getElementById('unity-canvas')||document.querySelector('canvas');"
                "if(!cv) return;"
                "var r=cv.getBoundingClientRect();"
                "var px=r.left+cx, py=r.top+cy;"
                "var opts={bubbles:true,cancelable:true,view:window,clientX:px,clientY:py,screenX:px,screenY:py,button:0,buttons:1,pointerId:1,pointerType:'mouse',isPrimary:true};"
                "cv.dispatchEvent(new PointerEvent('pointermove',opts));"
                "cv.dispatchEvent(new MouseEvent('mousemove',opts));"
                "setTimeout(function(){"
                "  cv.dispatchEvent(new PointerEvent('pointerdown',opts));"
                "  cv.dispatchEvent(new MouseEvent('mousedown',opts));"
                "  setTimeout(function(){"
                "    var up=Object.assign({},opts,{buttons:0});"
                "    cv.dispatchEvent(new PointerEvent('pointerup',up));"
                "    cv.dispatchEvent(new MouseEvent('mouseup',up));"
                "    cv.dispatchEvent(new MouseEvent('click',up));"
                "  },110);"
                "},80);"
                f"}})({cx:.1f},{cy:.1f});"
            )
            view.page().runJavaScript(js)
            return

        target = cls._target_widget(view)
        target.setFocus()
        pos = QPointF(x, y)
        gpos = QPointF(target.mapToGlobal(pos.toPoint()))

        move_ev = QMouseEvent(
            QEvent.Type.MouseMove,
            pos,
            gpos,
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.postEvent(target, move_ev)

        def _do_press() -> None:
            if not target.isVisible():
                return
            press = QMouseEvent(
                QEvent.Type.MouseButtonPress,
                pos,
                QPointF(target.mapToGlobal(pos.toPoint())),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            QApplication.postEvent(target, press)

        def _do_release() -> None:
            if not target.isVisible():
                return
            release = QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                pos,
                QPointF(target.mapToGlobal(pos.toPoint())),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
            QApplication.postEvent(target, release)

        QTimer.singleShot(100, _do_press)
        QTimer.singleShot(220, _do_release)

    @classmethod
    def _send_key(
        cls,
        view: QWebEngineView,
        key: Qt.Key,
        modifiers: Qt.KeyboardModifier,
        text: str,
    ) -> None:
        target = cls._target_widget(view)
        press = QKeyEvent(QEvent.Type.KeyPress, int(key), modifiers, text)
        release = QKeyEvent(QEvent.Type.KeyRelease, int(key), modifiers, text)
        QApplication.postEvent(target, press)
        QTimer.singleShot(35, lambda: QApplication.postEvent(target, release))

    @classmethod
    def _send_text(cls, view: QWebEngineView, text: str) -> None:
        target = cls._target_widget(view)
        for idx, ch in enumerate(text):
            code = ord(ch.upper()) if ch.isascii() and ch.isalnum() else 0

            def _type_one(c: str = ch, k: int = code) -> None:
                if not target.isVisible():
                    return
                QApplication.postEvent(
                    target, QKeyEvent(QEvent.Type.KeyPress, k, Qt.KeyboardModifier.NoModifier, c)
                )
                QTimer.singleShot(
                    25,
                    lambda: QApplication.postEvent(
                        target, QKeyEvent(QEvent.Type.KeyRelease, k, Qt.KeyboardModifier.NoModifier, c)
                    ),
                )

            QTimer.singleShot(idx * 60, _type_one)
