from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from app_context import AppContext


class BaseModule(QWidget):
    """Lớp nền chuẩn cho mọi tính năng/module mở rộng của TuTienManager."""

    module_id: str = "base"
    title: str = "Module"

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.context = context

    def on_attach(self) -> None:
        """Gọi ngay sau khi module được gắn vào Sidebar."""

    def on_shutdown(self) -> None:
        """Gọi khi ứng dụng chuẩn bị đóng để dừng timer/luồng an toàn."""


class PlaceholderModule(BaseModule):
    """Khung giữ chỗ mặc định cho khu vực mở rộng tính năng game Bát Hoang Lục."""

    module_id = "workspace_modules"
    title = "Công cụ game"

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(context, parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 10, 8, 10)
        layout.setSpacing(6)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        title_lbl = QLabel("Khu vực mở rộng tính năng")
        title_lbl.setStyleSheet("font-weight: bold; color: #9ecbff; font-size: 12px;")

        desc_lbl = QLabel(
            "Các công cụ tự động hóa và hỗ trợ riêng cho Bát Hoang Lục "
            "sẽ được gắn lần lượt vào khu vực này (thư mục src/modules/)."
        )
        desc_lbl.setWordWrap(True)
        desc_lbl.setStyleSheet("color: #8b949e; font-size: 11px; line-height: 1.4;")

        layout.addWidget(title_lbl)
        layout.addWidget(desc_lbl)
