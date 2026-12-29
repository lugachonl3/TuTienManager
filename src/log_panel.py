from datetime import datetime
from typing import Dict

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from diag_logger import diag_log, open_diag_log_folder

# Bảng màu & nhãn mặc định cho 5 Sticker Tag thông báo mini trên đầu Log
STICKER_PRESETS = {
    "thien_nien": ("🌿 Thiên Niên", "#3fb950", "#112a19"),
    "huyen_quy": ("🐢 Huyền Quy", "#58a6ff", "#102338"),
    "tu_tieu": ("🐉 Tử Tiêu", "#bc8cff", "#231838"),
    "thanh_tieu": ("🐲 Thanh Tiêu", "#f2cc60", "#2e2510"),
    "huyen_tinh": ("🕷 Huyền Tinh", "#f778ba", "#331627"),
    "mkt_good_hdb": ("🎯 HBĐ", "#d2a8ff", "#231838"),
    "mkt_good_ct": ("🏪 CT", "#ffa657", "#2d1e0e"),
}


class LogPanel(QWidget):
    """Bảng ghi log tập trung + dải Sticker Tag thông báo nhấp nháy ngay đầu Log."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("LogPanel")
        self.setMinimumWidth(0)
        self._stickers: Dict[str, dict] = {}
        self._blink_on = True
        self._blink_timer = QTimer(self)
        self._blink_timer.setInterval(550)
        self._blink_timer.timeout.connect(self._tick_sticker_blink)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(4)

        header = QHBoxLayout()
        header.setSpacing(6)
        title = QLabel("Nhật ký hoạt động (Log)")
        title.setStyleSheet("font-weight: bold; color: #9ecbff;")

        # Dải Sticker Tag bọc trong QScrollArea (QSizePolicy.Ignored + minWidth=0) để KHÔNG BAO GIỜ đẩy phình
        # hoặc làm méo khung game / QSplitter dù có nhiều tag dài cùng lúc!
        self._sticker_scroll = QScrollArea()
        self._sticker_scroll.setWidgetResizable(True)
        self._sticker_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._sticker_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._sticker_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._sticker_scroll.setFixedHeight(26)
        self._sticker_scroll.setMinimumWidth(0)
        self._sticker_scroll.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._sticker_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self._sticker_container = QWidget()
        self._sticker_container.setStyleSheet("background: transparent;")
        self._sticker_row = QHBoxLayout(self._sticker_container)
        self._sticker_row.setContentsMargins(0, 1, 0, 1)
        self._sticker_row.setSpacing(5)
        self._sticker_row.addStretch()
        self._sticker_scroll.setWidget(self._sticker_container)

        self.btn_clear_stickers = QPushButton("🧹 Xóa Tag")
        self.btn_clear_stickers.setFixedHeight(22)
        self.btn_clear_stickers.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_clear_stickers.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear_stickers.setToolTip("Xóa toàn bộ các Sticker Tag đang hiển thị trên thanh tiêu đề Log")
        self.btn_clear_stickers.clicked.connect(self.clear_all_sticker_tags)

        self.btn_open_diag = QPushButton("📂 Log lỗi")
        self.btn_open_diag.setFixedHeight(22)
        self.btn_open_diag.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_diag.setToolTip("Mở file log chẩn đoán hôm nay (memory/logs/diag_YYYYMMDD.log) gồm lỗi AutoLogin, Python, JS & Module")
        self.btn_open_diag.clicked.connect(open_diag_log_folder)

        self.btn_clear = QPushButton("Xóa log")
        self.btn_clear.setFixedHeight(22)
        self.btn_clear.clicked.connect(self.clear)

        header.addWidget(title)
        header.addWidget(self._sticker_scroll, 1)
        header.addWidget(self.btn_clear_stickers)
        header.addWidget(self.btn_open_diag)
        header.addWidget(self.btn_clear)

        self.text_edit = QPlainTextEdit()
        self.text_edit.setReadOnly(True)
        self.text_edit.setMaximumBlockCount(500)
        self.text_edit.setStyleSheet(
            "QPlainTextEdit { background-color: #111418; color: #d6dde6; "
            "border: 1px solid #2b323c; font-family: Consolas, monospace; font-size: 12px; }"
        )

        layout.addLayout(header)
        layout.addWidget(self.text_edit)

    def push_sticker_tag(
        self,
        tag_key: str,
        detail: str = "",
        label: str = "",
        color: str = "",
        bg: str = "",
        count_inc: int = 1,
    ) -> int:
        """Thêm hoặc cộng dồn (stack số) 1 Sticker Tag viền nhấp nháy ngay trên đầu khu vực Log."""
        preset = STICKER_PRESETS.get(tag_key)
        base_lbl = label or (preset[0] if preset else tag_key)
        col = color or (preset[1] if preset else "#79c0ff")
        bg_col = bg or (preset[2] if preset else "#16202e")
        inc = max(1, int(count_inc))
        is_grouped_mkt = tag_key in ("mkt_good_hdb", "mkt_good_ct")
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {detail}" if detail else f"[{ts}] {base_lbl}"

        rec = self._stickers.get(tag_key)
        if rec is not None:
            rec["count"] += inc
            rec["details"].insert(0, line)
            del rec["details"][8:]
            txt = f"{rec['base_lbl']} ({rec['count']})" if is_grouped_mkt else f"{rec['count']} {rec['base_lbl']}"
            rec["lbl"].setText(txt)
            rec["frame"].setToolTip("\n".join(rec["details"]))
            return int(rec["count"])

        frame = QFrame()
        frame.setFixedHeight(22)
        frame.setToolTip(line)
        fl = QHBoxLayout(frame)
        fl.setContentsMargins(6, 0, 4, 0)
        fl.setSpacing(4)

        init_txt = (
            f"{base_lbl} ({inc})"
            if is_grouped_mkt
            else (f"{inc} {base_lbl}" if inc > 1 else base_lbl)
        )
        lbl = QLabel(init_txt)
        lbl.setStyleSheet(f"color: {col}; font-weight: bold; font-size: 11px; border: none; background: transparent;")

        btn_x = QPushButton("×")
        btn_x.setFixedSize(15, 15)
        btn_x.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_x.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_x.setStyleSheet(
            f"QPushButton {{ color: {col}; background: transparent; border: none; font-weight: bold; font-size: 12px; padding: 0; }}"
            "QPushButton:hover { color: #ffffff; }"
        )
        btn_x.clicked.connect(lambda _=False, k=tag_key: self.dismiss_sticker_tag(k))

        fl.addWidget(lbl)
        fl.addWidget(btn_x)
        # Chèn trước spacer stretch cuối cùng để tag luôn căn trái gọn gàng bên trong vùng cuộn
        self._sticker_row.insertWidget(max(0, self._sticker_row.count() - 1), frame)

        self._stickers[tag_key] = {
            "frame": frame,
            "lbl": lbl,
            "base_lbl": base_lbl,
            "color": col,
            "bg": bg_col,
            "count": inc,
            "details": [line],
        }
        self._apply_sticker_style(self._stickers[tag_key], True)
        if not self._blink_timer.isActive():
            self._blink_on = True
            self._blink_timer.start()
        return inc

    def dismiss_sticker_tag(self, tag_key: str) -> None:
        rec = self._stickers.pop(tag_key, None)
        if rec is not None:
            frame = rec["frame"]
            self._sticker_row.removeWidget(frame)
            frame.deleteLater()
        if not self._stickers and self._blink_timer.isActive():
            self._blink_timer.stop()

    @staticmethod
    def _apply_sticker_style(rec: dict, bright: bool) -> None:
        border_col = rec["color"] if bright else "#30363d"
        rec["frame"].setStyleSheet(
            f"QFrame {{ background-color: {rec['bg']}; border: 1.5px solid {border_col}; border-radius: 9px; }}"
        )

    def _tick_sticker_blink(self) -> None:
        self._blink_on = not self._blink_on
        for rec in self._stickers.values():
            self._apply_sticker_style(rec, self._blink_on)

    def clear_all_sticker_tags(self) -> None:
        """Xóa toàn bộ các Sticker Tag đang hiển thị cùng lúc."""
        for k in list(self._stickers.keys()):
            self.dismiss_sticker_tag(k)

    _SRC_STYLE = {
        "Boss Radar": ("#ff7b72", "#2d1215", "BOSS"),
        "Nổ Hũ": ("#f2cc60", "#2b230f", "NỔ HŨ"),
        "Thượng Giới": ("#f2cc60", "#2b230f", "THƯỢNG GIỚI"),
        "Tẩy Luyện": ("#56d364", "#0f2918", "TẨY"),
        "Câu cá": ("#56d364", "#0f2918", "CÂU"),
        "Sự kiện": ("#d2a8ff", "#211633", "SỰ KIỆN"),
        "Chợ": ("#ffa657", "#2d1e0e", "CHỢ"),
        "Auto": ("#79c0ff", "#122133", "AUTO"),
        "Lệnh đội": ("#79c0ff", "#122133", "ĐỘI"),
    }
    _ACC_COLORS = ("#58d1eb", "#f2cc60", "#d2a8ff", "#7ee787", "#ffa657")

    def append_log(self, source: str, message: str) -> None:
        import html as _html
        import re as _re
        now = datetime.now().strftime("%H:%M:%S")
        diag_log(f"APP:{source}", message)
        fg, bg, badge = self._SRC_STYLE.get(source, ("#8b949e", "#1c2128", source.upper()[:12]))
        msg_esc = _html.escape(str(message))
        # Tô màu nổi bật cho [TênAcc] nếu xuất hiện ở đầu dòng để nhìn lướt 0.2s nhận ra ngay acc nào
        m_acc = _re.match(r"^\[([^\]]{1,20})\]\s*(.*)$", msg_esc)
        if m_acc:
            acc_nm, rest = m_acc.group(1), m_acc.group(2)
            acc_col = self._ACC_COLORS[sum(ord(c) for c in acc_nm) % len(self._ACC_COLORS)]
            body_html = f'<span style="color:{acc_col};font-weight:bold;">[{acc_nm}]</span> <span style="color:#e6edf3;">{rest}</span>'
        else:
            txt_col = "#ffd580" if source in ("Nổ Hũ", "Thượng Giới") else ("#ffb3ad" if source == "Boss Radar" else "#d0d7de")
            body_html = f'<span style="color:{txt_col};">{msg_esc}</span>'
        html_line = (
            f'<span style="color:#6e7681;">[{now}]</span> '
            f'<span style="background-color:{bg};color:{fg};font-weight:bold;">[{_html.escape(badge)}]</span> '
            f'{body_html}'
        )
        self.text_edit.appendHtml(html_line)

    def clear(self) -> None:
        self.text_edit.clear()
