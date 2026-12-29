"""
TuTienManager Design System & Global Dark Theme (v7.0)
- Single Source of Truth cho bảng màu, typography, spacing, bo góc & scrollbar siêu mảnh.
- Quy chuẩn cứng: KHÔNG thanh trượt ngang (Zero Horizontal Scroll) trên toàn bộ Sidebar, Card, List, Table.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractScrollArea,
    QComboBox,
    QHeaderView,
    QListWidget,
    QScrollArea,
    QTableWidget,
    QTextEdit,
    QWidget,
)

# ==================== DESIGN TOKENS ====================
BG_APP = "#0a0e14"
BG_SURFACE = "#10161f"
BG_CARD = "#141b26"
BG_ELEVATED = "#1a2332"
BG_INPUT = "#0c1118"

BORDER_SUBTLE = "#1f2937"
BORDER_DEFAULT = "#2a3649"
BORDER_FOCUS = "#3b82f6"

TEXT_PRIMARY = "#edf2f7"
TEXT_SECONDARY = "#94a3b8"
TEXT_MUTED = "#64748b"

ACCENT = "#2563eb"
ACCENT_HOVER = "#3b82f6"
SUCCESS = "#16a34a"
SUCCESS_HOVER = "#22c55e"
WARNING = "#d97706"
DANGER = "#dc2626"
DANGER_HOVER = "#ef4444"
GOLD = "#f2cc60"


def build_app_stylesheet() -> str:
    """Trả về QSS chuẩn hóa toàn cục cho TuTienManager v7.0."""
    return f"""
    QMainWindow, QWidget {{
        background-color: {BG_APP};
        color: {TEXT_PRIMARY};
        font-family: "Segoe UI", "Inter", Arial, sans-serif;
        font-size: 11px;
    }}

    /* ===== TOP TOOLBAR & ACCOUNT BAR ===== */
    #TopToolbar {{
        background-color: {BG_SURFACE};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 8px;
    }}
    #QuickAccountBar {{
        background-color: {BG_SURFACE};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 8px;
    }}
    #TeamCommandBar {{
        background-color: {BG_INPUT};
        border: 1px solid {BORDER_DEFAULT};
        border-radius: 6px;
    }}
    #SegmentedBar {{
        background-color: {BG_INPUT};
        border: 1px solid {BORDER_DEFAULT};
        border-radius: 6px;
    }}

    /* ===== SIDEBAR & ACTIVITY RAIL ===== */
    #LeftSidebar {{
        background-color: {BG_SURFACE};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 8px;
    }}
    #ActivityRail {{
        background-color: {BG_INPUT};
        border-right: 1px solid {BORDER_SUBTLE};
        border-top-left-radius: 8px;
        border-bottom-left-radius: 8px;
    }}
    QPushButton#RailBtn {{
        background-color: transparent;
        color: {TEXT_SECONDARY};
        border: none;
        border-left: 3px solid transparent;
        border-radius: 0px;
        padding: 4px 2px;
        font-size: 15px;
    }}
    QPushButton#RailBtn:hover {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
    }}
    QPushButton#RailBtn:checked {{
        background-color: {BG_CARD};
        color: #ffffff;
        border-left: 3px solid {ACCENT_HOVER};
    }}

    /* ===== CARDS & CONTAINERS ===== */
    QFrame#UiCard, QFrame#SlotAutoCard {{
        background-color: {BG_CARD};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 7px;
    }}
    QFrame#UiCard:hover, QFrame#SlotAutoCard:hover {{
        border-color: {BORDER_DEFAULT};
    }}

    /* ===== BUTTONS ===== */
    QPushButton {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_DEFAULT};
        border-radius: 6px;
        padding: 4px 8px;
        font-size: 11px;
    }}
    QPushButton:hover {{
        background-color: #243044;
        border-color: #475569;
    }}
    QPushButton:pressed {{
        background-color: #161f2e;
    }}
    QPushButton:checked {{
        background-color: {ACCENT};
        border-color: {ACCENT_HOVER};
        color: #ffffff;
        font-weight: 600;
    }}
    QPushButton:disabled {{
        background-color: {BG_INPUT};
        color: {TEXT_MUTED};
        border-color: {BORDER_SUBTLE};
    }}
    QPushButton#PrimaryBtn {{
        background-color: {SUCCESS};
        border-color: #15803d;
        color: #ffffff;
        font-weight: 600;
    }}
    QPushButton#PrimaryBtn:hover {{
        background-color: {SUCCESS_HOVER};
    }}
    QPushButton#DangerBtn {{
        background-color: #7f1d1d;
        border-color: #991b1b;
        color: #fecaca;
        font-weight: 600;
    }}
    QPushButton#DangerBtn:hover {{
        background-color: {DANGER};
        color: #ffffff;
    }}

    /* ===== INPUTS & COMBOBOX ===== */
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
        background-color: {BG_INPUT};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_DEFAULT};
        border-radius: 5px;
        padding: 3px 6px;
        font-size: 11px;
        selection-background-color: {ACCENT};
    }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
        border-color: {BORDER_FOCUS};
    }}
    QComboBox::drop-down {{
        border: none;
        width: 18px;
    }}
    QComboBox QAbstractItemView, QComboBox QListView {{
        background-color: {BG_CARD};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_DEFAULT};
        selection-background-color: {ACCENT};
        selection-color: #ffffff;
        outline: 0;
        padding: 2px;
    }}
    QComboBox QAbstractItemView::item, QComboBox QListView::item {{
        background-color: {BG_CARD};
        color: {TEXT_PRIMARY};
        padding: 4px 6px;
        min-height: 20px;
    }}
    QComboBox QAbstractItemView::item:hover, QComboBox QListView::item:hover {{
        background-color: {BG_ELEVATED};
        color: #ffffff;
    }}
    QComboBox QAbstractItemView::item:selected, QComboBox QListView::item:selected {{
        background-color: {ACCENT};
        color: #ffffff;
    }}

    /* ===== CHECKBOX ===== */
    QCheckBox {{
        spacing: 5px;
        color: {TEXT_PRIMARY};
        font-size: 11px;
        background: transparent;
    }}
    QCheckBox::indicator {{
        width: 14px;
        height: 14px;
        border-radius: 3px;
        border: 1px solid {BORDER_DEFAULT};
        background-color: {BG_INPUT};
    }}
    QCheckBox::indicator:hover {{
        border-color: {ACCENT_HOVER};
    }}
    QCheckBox::indicator:checked {{
        background-color: {ACCENT};
        border-color: {ACCENT_HOVER};
    }}

    /* ===== TABS ===== */
    QTabWidget::pane {{
        border: 1px solid {BORDER_SUBTLE};
        background-color: {BG_APP};
        border-radius: 6px;
        top: -1px;
    }}
    QTabBar::tab {{
        background-color: {BG_CARD};
        color: {TEXT_SECONDARY};
        border: 1px solid {BORDER_SUBTLE};
        border-bottom: none;
        border-top-left-radius: 6px;
        border-top-right-radius: 6px;
        padding: 5px 8px;
        margin-right: 2px;
        font-size: 11px;
        font-weight: 600;
    }}
    QTabBar::tab:hover {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
    }}
    QTabBar::tab:selected {{
        background-color: {ACCENT};
        border-color: {ACCENT_HOVER};
        color: #ffffff;
    }}

    /* ===== LISTS, TABLES, TEXT AREAS ===== */
    QListWidget, QTextEdit, QPlainTextEdit, QTableWidget {{
        background-color: {BG_INPUT};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_SUBTLE};
        border-radius: 6px;
        gridline-color: {BORDER_SUBTLE};
        outline: 0;
    }}
    QListWidget::item {{
        padding: 3px 5px;
        border-radius: 4px;
    }}
    QListWidget::item:selected {{
        background-color: #1e3a5f;
        color: #ffffff;
    }}
    QHeaderView::section {{
        background-color: {BG_CARD};
        color: {TEXT_SECONDARY};
        border: none;
        border-bottom: 1px solid {BORDER_DEFAULT};
        border-right: 1px solid {BORDER_SUBTLE};
        padding: 4px 6px;
        font-size: 10px;
        font-weight: 600;
    }}

    /* ===== SPLITTERS ===== */
    QSplitter::handle {{
        background-color: {BORDER_SUBTLE};
    }}
    QSplitter::handle:hover {{
        background-color: {ACCENT_HOVER};
    }}
    QSplitter::handle:horizontal {{
        width: 3px;
    }}
    QSplitter::handle:vertical {{
        height: 3px;
    }}

    /* ===== THIN MODERN SCROLLBARS (6px) ===== */
    QScrollBar:vertical {{
        background: transparent;
        width: 6px;
        margin: 2px 0;
    }}
    QScrollBar::handle:vertical {{
        background: #334155;
        min-height: 24px;
        border-radius: 3px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: #475569;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: transparent;
        height: 0px;
    }}
    QScrollBar:horizontal {{
        background: transparent;
        height: 6px;
        margin: 0 2px;
    }}
    QScrollBar::handle:horizontal {{
        background: #334155;
        min-width: 24px;
        border-radius: 3px;
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
        background: transparent;
        width: 0px;
    }}

    /* ===== TOOLTIPS ===== */
    QToolTip {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_DEFAULT};
        border-radius: 5px;
        padding: 5px 8px;
        font-size: 11px;
    }}
    """


def enforce_no_horizontal_scroll(root: QWidget) -> None:
    """
    Áp quy chuẩn bố cục sạch cho toàn bộ widget con:
    - QScrollArea: bật widgetResizable=True, dùng ScrollBarAsNeeded (KHÔNG ẩn cứng thanh cuộn nếu nội dung lỡ rộng hơn khung)
      và tự bật wordWrap cho mọi QLabel bên trong.
    - QListWidget: tắt thanh trượt ngang, bật wordWrap + ElideRight.
    - QTextEdit: tắt thanh trượt ngang, bật WidgetWidth wrap.
    - QTableWidget: cuộn mượt theo pixel, cột tự co giãn.
    - QComboBox: co gọn theo nội dung tối thiểu (5 ký tự) để không ép phình khung.
    """
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QLabel

    _popup_pal = QPalette()
    _popup_pal.setColor(QPalette.ColorRole.Window, QColor(BG_CARD))
    _popup_pal.setColor(QPalette.ColorRole.Base, QColor(BG_CARD))
    _popup_pal.setColor(QPalette.ColorRole.AlternateBase, QColor(BG_INPUT))
    _popup_pal.setColor(QPalette.ColorRole.Text, QColor(TEXT_PRIMARY))
    _popup_pal.setColor(QPalette.ColorRole.WindowText, QColor(TEXT_PRIMARY))
    _popup_pal.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT))
    _popup_pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))

    for sa in root.findChildren(QAbstractScrollArea):
        if isinstance(sa, QScrollArea):
            sa.setWidgetResizable(True)
            sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            inner = sa.widget()
            if inner is not None:
                for lbl in inner.findChildren(QLabel):
                    if not lbl.wordWrap() and len(lbl.text()) >= 18:
                        lbl.setWordWrap(True)
        elif isinstance(sa, QListWidget):
            sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            sa.setWordWrap(True)
            sa.setTextElideMode(Qt.TextElideMode.ElideRight)
        elif isinstance(sa, QTextEdit):
            sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            sa.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        elif isinstance(sa, QTableWidget):
            sa.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            sa.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
            hdr = sa.horizontalHeader()
            if hdr is not None:
                hdr.setStretchLastSection(True)
                if hdr.count() > 0 and hdr.sectionResizeMode(0) == QHeaderView.ResizeMode.Interactive:
                    hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    for cmb in root.findChildren(QComboBox):
        cmb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        if cmb.minimumContentsLength() <= 0 or cmb.minimumContentsLength() > 4:
            cmb.setMinimumContentsLength(4)
        view = cmb.view()
        if view is not None:
            view.setAutoFillBackground(True)
            view.setPalette(_popup_pal)
            view.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
            if view.viewport() is not None:
                view.viewport().setAutoFillBackground(True)
                view.viewport().setPalette(_popup_pal)
            container = view.parentWidget()
            if container is not None and container is not cmb:
                container.setAutoFillBackground(True)
                container.setPalette(_popup_pal)
                container.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
                container.setStyleSheet(f"background-color: {BG_CARD}; border: 1px solid {BORDER_DEFAULT};")
