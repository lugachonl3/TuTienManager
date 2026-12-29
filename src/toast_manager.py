import time
from typing import Callable, List

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class ToastItem(QFrame):
    """Một thẻ Toast Notification bán trong suốt, tự biến mất sau timeout_ms."""

    def __init__(
        self,
        title: str,
        body: str,
        accent_color: str,
        on_mute: Callable[[], None] | None,
        on_closed: Callable[["ToastItem"], None],
        timeout_ms: int = 8000,
        parent: QWidget | None = None,
        stack_key: str = "",
    ) -> None:
        super().__init__(parent)
        self._on_closed = on_closed
        self.stack_key = stack_key
        self.setFixedWidth(320)
        self.setStyleSheet(
            f"QFrame {{ background-color: rgba(18, 22, 28, 218); "
            f"border: 1px solid {accent_color}; border-left: 4px solid {accent_color}; "
            f"border-radius: 5px; }}"
            f"QLabel {{ background: transparent; border: none; color: #f0f6fc; }}"
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 7, 8, 7)
        root.setSpacing(3)

        hdr = QHBoxLayout()
        hdr.setSpacing(4)
        self._lbl_t = QLabel(title)
        self._lbl_t.setWordWrap(True)
        self._lbl_t.setStyleSheet(f"font-weight: bold; font-size: 12px; color: {accent_color};")
        hdr.addWidget(self._lbl_t, 1)

        if on_mute is not None:
            btn_mute = QPushButton("🔇")
            btn_mute.setFixedSize(22, 20)
            btn_mute.setToolTip("Tắt chuông")
            btn_mute.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_mute.setStyleSheet(
                "QPushButton { background: rgba(218,54,51,180); color: white; border: none; border-radius: 3px; font-size: 10px; }"
            )
            btn_mute.clicked.connect(on_mute)
            hdr.addWidget(btn_mute)

        btn_x = QPushButton("×")
        btn_x.setFixedSize(20, 20)
        btn_x.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_x.setStyleSheet(
            "QPushButton { background: rgba(48,54,61,180); color: #c9d1d9; border: none; border-radius: 3px; font-weight: bold; }"
            "QPushButton:hover { background: rgba(88,96,105,220); }"
        )
        btn_x.clicked.connect(self.dismiss)
        hdr.addWidget(btn_x)

        self._lbl_b = QLabel(body)
        self._lbl_b.setWordWrap(True)
        self._lbl_b.setStyleSheet("font-size: 11px; color: #d0d7de;")

        root.addLayout(hdr)
        root.addWidget(self._lbl_b)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)
        self._timer.start(timeout_ms)

    def update_content(self, title: str, body: str, timeout_ms: int = 8000) -> None:
        """Cập nhật nội dung & gia hạn thời gian hiển thị ngay trên thẻ Toast đang mở (stack tại chỗ)."""
        self._lbl_t.setText(title)
        self._lbl_b.setText(body)
        self.adjustSize()
        self._timer.start(timeout_ms)

    def mousePressEvent(self, event) -> None:
        # Chặn tuyệt đối click xuyên qua thẻ Toast xuống nút bên dưới (như nút '⏹ Tắt')
        event.accept()

    def dismiss(self) -> None:
        self._timer.stop()
        self._on_closed(self)


class ToastManager:
    """Quản lý các Toast Notification xếp chồng ở góc trên bên phải vùng game (tách hoàn toàn khỏi Sidebar & nút Tắt)."""

    def __init__(self, host_window: QWidget, max_visible: int = 5) -> None:
        self.host = host_window
        self.max_visible = max_visible
        self._toasts: List[ToastItem] = []
        self.last_dismiss_ts: float = 0.0

    def show_toast(
        self,
        title: str,
        body: str,
        accent_color: str = "#ff7b72",
        on_mute: Callable[[], None] | None = None,
        timeout_ms: int = 8000,
        stack_key: str = "",
    ) -> None:
        if stack_key:
            for existing in self._toasts:
                if existing.stack_key == stack_key:
                    existing.update_content(title, body, timeout_ms=timeout_ms)
                    existing.raise_()
                    self.reposition()
                    return

        while len(self._toasts) >= self.max_visible:
            oldest = self._toasts[0]
            oldest.dismiss()

        toast = ToastItem(
            title=title,
            body=body,
            accent_color=accent_color,
            on_mute=on_mute,
            on_closed=self._remove_toast,
            timeout_ms=timeout_ms,
            parent=self.host,
            stack_key=stack_key,
        )
        toast.adjustSize()
        self._toasts.append(toast)
        toast.show()
        toast.raise_()
        self.reposition()

    def _remove_toast(self, toast: ToastItem) -> None:
        self.last_dismiss_ts = time.monotonic()
        if toast in self._toasts:
            self._toasts.remove(toast)
        toast.hide()
        toast.deleteLater()
        self.reposition()

    def reposition(self) -> None:
        # Đặt góc trên bên trái như cũ (x=12, y=44) — đã có mousePressEvent chặn click xuyên nền + đệm 0.45s & hộp thoại xác nhận nút Tắt!
        x = 12
        y = 44
        for toast in self._toasts:
            toast.adjustSize()
            toast.move(x, y)
            toast.raise_()
            y += toast.height() + 6
