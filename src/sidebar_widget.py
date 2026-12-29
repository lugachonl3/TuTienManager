from diag_logger import log_suppressed
from datetime import datetime, timedelta
import html
import re
import time
from typing import Dict, List, Tuple

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app_context import AppContext
from group_grid_widget import GroupGridWidget
from modules import REGISTERED_MODULES
from modules.base_module import BaseModule
from ui_theme import enforce_no_horizontal_scroll

STATE_COLORS = {
    "running": "#3fb950",
    "loading": "#d29922",
    "error": "#f85149",
    "idle": "#6e7681",
}


class _ModuleStackProxy:
    """Adapter tương thích ngược cho code gọi self.sidebar.module_tabs.setCurrentWidget(...) / count() / widget(i)."""

    def __init__(self, owner: "SidebarWidget") -> None:
        self._owner = owner

    def setCurrentWidget(self, widget: QWidget) -> None:
        self._owner.select_module(widget)

    def setCurrentIndex(self, idx: int) -> None:
        self._owner.select_module_index(idx)

    def currentWidget(self) -> QWidget:
        idx = self._owner.module_stack.currentIndex()
        if 0 <= idx < len(self._owner.modules):
            return self._owner.modules[idx]
        return self._owner.module_stack.currentWidget()

    def currentIndex(self) -> int:
        return self._owner.module_stack.currentIndex()

    def count(self) -> int:
        return len(self._owner.modules)

    def widget(self, idx: int) -> QWidget:
        if 0 <= idx < len(self._owner.modules):
            return self._owner.modules[idx]
        return self._owner.module_stack.widget(idx)


def _extract_icon_and_name(title: str) -> Tuple[str, str]:
    """Tách biểu tượng đầu tiên và tên ngắn từ title của module (vd '🤖 Auto' -> ('🤖', 'Auto'))."""
    t = (title or "Module").strip()
    parts = t.split(None, 1)
    if len(parts) == 2 and len(parts[0]) <= 3:
        return parts[0], parts[1].strip()
    return (t[:1] if t else "⚙"), t


class SidebarWidget(QFrame):
    """
    Bảng điều khiển bên trái v7.0 — Kiến trúc Activity Rail dọc (chuẩn VS Code / Linear):
    - Cột trái 46px: thanh Icon dọc cuộn dọc tự do -> chứa thoải mái 10–20+ module tương lai, TUYỆT ĐỐI không tràn ngang.
    - Ngăn nội dung phải (~314px): tiêu đề module, cụm nhóm N1..N4, 3 nút nhanh, QStackedWidget module,
      thanh Chuyển Đội Trưởng 1-click & ô Thiên Cơ / Tin Nhanh gọn gàng, ZERO thanh trượt ngang.
    """

    collapse_requested = Signal()
    group_selected = Signal(int)
    open_visible_requested = Signal()
    close_group_requested = Signal()
    reload_group_requested = Signal()
    transfer_leader_requested = Signal(int)  # target_pid được chọn sẵn trong ComboBox (0 = hỏi chọn)

    def __init__(self, context: AppContext, parent=None) -> None:
        super().__init__(parent)
        self.context = context
        self.modules: List[BaseModule] = []
        self._rail_buttons: List[QPushButton] = []
        self._group_buttons: List[QPushButton] = []

        self.setObjectName("LeftSidebar")
        self.setMinimumWidth(368)
        self.setMaximumWidth(560)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ==================== 1. ACTIVITY RAIL DỌC (46px) ====================
        rail_frame = QFrame()
        rail_frame.setObjectName("ActivityRail")
        rail_frame.setFixedWidth(46)
        rail_outer = QVBoxLayout(rail_frame)
        rail_outer.setContentsMargins(0, 6, 0, 6)
        rail_outer.setSpacing(4)

        rail_scroll = QScrollArea()
        rail_scroll.setWidgetResizable(True)
        rail_scroll.setFrameShape(QFrame.Shape.NoFrame)
        rail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rail_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rail_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        rail_inner = QWidget()
        rail_inner.setStyleSheet("background: transparent;")
        self._rail_layout = QVBoxLayout(rail_inner)
        self._rail_layout.setContentsMargins(0, 0, 0, 0)
        self._rail_layout.setSpacing(2)
        self._rail_btn_group = QButtonGroup(self)
        self._rail_btn_group.setExclusive(True)
        self._rail_btn_group.idClicked.connect(self.select_module_index)

        rail_scroll.setWidget(rail_inner)
        rail_outer.addWidget(rail_scroll, 1)

        btn_collapse = QPushButton("◀")
        btn_collapse.setObjectName("RailBtn")
        btn_collapse.setFixedSize(46, 32)
        btn_collapse.setToolTip("Thu gọn bảng điều khiển để mở rộng tối đa màn hình game")
        btn_collapse.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_collapse.clicked.connect(self.collapse_requested.emit)
        rail_outer.addWidget(btn_collapse)

        outer.addWidget(rail_frame)

        # ==================== 2. NGĂN NỘI DUNG MODULE ====================
        drawer = QWidget()
        drawer.setStyleSheet("background: transparent;")
        root = QVBoxLayout(drawer)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        # Dòng 1: Tiêu đề module đang chọn + Badge số tab đang chạy
        header = QHBoxLayout()
        header.setSpacing(6)
        self.lbl_title = QLabel("🤖 Auto")
        self.lbl_title.setStyleSheet("font-weight: 700; font-size: 13px; color: #f0f6fc; background: transparent;")
        self.lbl_summary = QLabel("0 chạy")
        self.lbl_summary.setStyleSheet(
            "color: #7ee787; background-color: #132a1d; border: 1px solid #16a34a; "
            "border-radius: 10px; padding: 1px 8px; font-size: 10px; font-weight: 600;"
        )
        header.addWidget(self.lbl_title)
        header.addStretch()
        header.addWidget(self.lbl_summary)
        root.addLayout(header)

        # Dòng 2: 3 nút thao tác nhanh cho nhóm đang chọn
        quick_row = QHBoxLayout()
        quick_row.setSpacing(4)
        btn_open = QPushButton("▶ Mở ô hiện")
        btn_open.setObjectName("PrimaryBtn")
        btn_open.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_open.clicked.connect(self.open_visible_requested.emit)

        btn_reload = QPushButton("⟳ Tải lại")
        btn_reload.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_reload.clicked.connect(self.reload_group_requested.emit)

        btn_close = QPushButton("⏹ Tắt")
        btn_close.setObjectName("DangerBtn")
        btn_close.setToolTip("Đóng toàn bộ các ô đang mở trong nhóm này để giải phóng RAM")
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(self.close_group_requested.emit)

        quick_row.addWidget(btn_open, 2)
        quick_row.addWidget(btn_reload, 1)
        quick_row.addWidget(btn_close, 1)
        root.addLayout(quick_row)

        # Dòng 3: Chọn nhanh Nhóm 1..4
        group_row = QHBoxLayout()
        group_row.setSpacing(4)
        self.group_btn_group = QButtonGroup(self)
        self.group_btn_group.setExclusive(True)
        for idx in range(4):
            btn = QPushButton(f"N{idx + 1} (0)")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.group_btn_group.addButton(btn, idx)
            self._group_buttons.append(btn)
            group_row.addWidget(btn)
        self.group_btn_group.idClicked.connect(self.group_selected.emit)
        root.addLayout(group_row)

        # Vùng nội dung chính của các Module (QStackedWidget — rộng thoáng, không thanh tab ngang!)
        module_frame = QFrame()
        module_frame.setObjectName("UiCard")
        mf_lay = QVBoxLayout(module_frame)
        mf_lay.setContentsMargins(4, 4, 4, 4)
        mf_lay.setSpacing(0)

        self.module_stack = QStackedWidget()
        mf_lay.addWidget(self.module_stack, 1)
        self.module_tabs = _ModuleStackProxy(self)

        self._load_registered_modules()
        root.addWidget(module_frame, 3)

        # Thanh Chuyển Đội Trưởng 1-click ghim cố định
        tr_row = QHBoxLayout()
        tr_row.setContentsMargins(0, 0, 0, 0)
        tr_row.setSpacing(4)

        self.cmb_transfer_target = QComboBox()
        self.cmb_transfer_target.setMinimumHeight(28)
        self.cmb_transfer_target.addItem("(Chưa có tổ đội)", 0)
        self.cmb_transfer_target.setToolTip(
            "Chọn sẵn thành viên nhận quyền Đội trưởng (tự ưu tiên người vừa nhường ĐT & hiện CD 60s triệu tập)"
        )
        self.cmb_transfer_target.setStyleSheet(
            "QComboBox { background-color: #141b26; color: #f2cc60; border: 1px solid #9e6a03; "
            "border-radius: 5px; padding: 3px 6px; font-size: 11px; font-weight: 600; }"
        )
        self._last_transfer_pref_pid: int = 0

        self.btn_transfer_leader = QPushButton("👑 Chuyển")
        self.btn_transfer_leader.setMinimumHeight(28)
        self.btn_transfer_leader.setFixedWidth(78)
        self.btn_transfer_leader.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_transfer_leader.setToolTip("Chuyển ngay quyền Đội trưởng sang người đang chọn bên trái (1-click)")
        self.btn_transfer_leader.setStyleSheet(
            "QPushButton { background-color: #362912; color: #f2cc60; border: 1px solid #d29922; "
            "border-radius: 5px; padding: 3px 6px; font-size: 11px; font-weight: 600; }"
            "QPushButton:hover { background-color: #4a3818; }"
        )
        self.btn_transfer_leader.clicked.connect(
            lambda: self.transfer_leader_requested.emit(int(self.cmb_transfer_target.currentData() or 0))
        )

        tr_row.addWidget(self.cmb_transfer_target, 1)
        tr_row.addWidget(self.btn_transfer_leader)
        root.addLayout(tr_row)

        # Ô 🔮 Thiên Cơ & Tin Nhanh riêng từng nhân vật
        self._notice_items_by_slot: Dict[str, List[dict]] = {}
        self._notice_dedup: Dict[str, float] = {}
        self._active_notice_slot: str = "G1S1"
        self._active_notice_label: str = ""
        self._notice_expire_timer = QTimer(self)
        self._notice_expire_timer.setInterval(30000)
        self._notice_expire_timer.timeout.connect(self._render_active_notices)
        self._notice_expire_timer.start()

        notice_box = QFrame()
        notice_box.setObjectName("UiCard")
        nb_lay = QVBoxLayout(notice_box)
        nb_lay.setContentsMargins(6, 5, 6, 5)
        nb_lay.setSpacing(4)

        nb_hdr = QHBoxLayout()
        nb_hdr.setSpacing(4)
        self.lbl_notice_title = QLabel("🔮 Thiên Cơ & Tin Nhanh")
        self.lbl_notice_title.setStyleSheet("color: #79c0ff; font-weight: 600; font-size: 11px; background: transparent;")
        btn_clear_nb = QPushButton("Xóa")
        btn_clear_nb.setFixedHeight(20)
        btn_clear_nb.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear_nb.setStyleSheet("padding: 1px 6px; font-size: 10px;")
        btn_clear_nb.clicked.connect(self.clear_important_notices)
        nb_hdr.addWidget(self.lbl_notice_title)
        nb_hdr.addStretch()
        nb_hdr.addWidget(btn_clear_nb)
        nb_lay.addLayout(nb_hdr)

        self.txt_notices = QTextEdit()
        self.txt_notices.setReadOnly(True)
        self.txt_notices.setMaximumHeight(135)
        self.txt_notices.setPlaceholderText(
            "Tin Thiên Cơ Chỉ Lộ, Quái Tinh Anh, giới hạn quà Boss của tab đang chọn sẽ tự ghim tại đây."
        )
        nb_lay.addWidget(self.txt_notices, 1)
        root.addWidget(notice_box, 1)

        outer.addWidget(drawer, 1)
        enforce_no_horizontal_scroll(self)

    def select_module_index(self, idx: int) -> None:
        if 0 <= idx < self.module_stack.count():
            self.module_stack.setCurrentIndex(idx)
            if 0 <= idx < len(self._rail_buttons):
                self._rail_buttons[idx].setChecked(True)
            if 0 <= idx < len(self.modules):
                self.lbl_title.setText(self.modules[idx].title)

    def select_module(self, widget: QWidget) -> None:
        if widget in self.modules:
            self.select_module_index(self.modules.index(widget))
            return
        idx = self.module_stack.indexOf(widget)
        if idx >= 0:
            self.select_module_index(idx)

    def update_transfer_candidates(self, candidates: List[Tuple[int, str]], preferred_pid: int = 0) -> None:
        """Cập nhật danh sách chọn sẵn người nhận Đội trưởng; ưu tiên tự chọn người vừa nhường Đội trưởng."""
        cur_pid = int(self.cmb_transfer_target.currentData() or 0)
        pref_changed = (preferred_pid > 0) and (preferred_pid != self._last_transfer_pref_pid)
        if preferred_pid > 0:
            self._last_transfer_pref_pid = preferred_pid

        self.cmb_transfer_target.blockSignals(True)
        try:
            self.cmb_transfer_target.clear()
            if not candidates:
                self.cmb_transfer_target.addItem("(Chưa có tổ đội)", 0)
                return
            for pid, label in candidates:
                self.cmb_transfer_target.addItem(label, int(pid))

            target_idx = -1
            if pref_changed:
                target_idx = self.cmb_transfer_target.findData(int(preferred_pid))
            if target_idx < 0 and cur_pid > 0:
                target_idx = self.cmb_transfer_target.findData(cur_pid)
            if target_idx < 0 and preferred_pid > 0:
                target_idx = self.cmb_transfer_target.findData(int(preferred_pid))
            self.cmb_transfer_target.setCurrentIndex(target_idx if target_idx >= 0 else 0)
        finally:
            self.cmb_transfer_target.blockSignals(False)

    def set_active_notice_slot(self, slot_key: str, slot_name: str = "") -> None:
        """Chuyển nội dung ô Thiên Cơ & Tin Nhanh sang đúng tab nhân vật đang xem."""
        if not slot_key:
            return
        changed = (slot_key != self._active_notice_slot) or (slot_name != self._active_notice_label)
        self._active_notice_slot = slot_key
        self._active_notice_label = slot_name or slot_key
        if changed:
            self.lbl_notice_title.setText(f"🔮 Tin Nhanh · {self._active_notice_label}")
            self._render_active_notices()

    def _render_active_notices(self) -> None:
        items = self._notice_items_by_slot.get(self._active_notice_slot, [])
        if not items:
            self.txt_notices.clear()
            return
        now_m = time.monotonic()
        blocks: List[str] = []
        for it in items:
            expired = bool(it.get("dead", False)) or ((now_m - float(it.get("ts_epoch", 0.0))) >= 600.0)
            cat = it.get("category", "thien_co")
            if cat == "thien_co":
                icon = "🔮"
                base_col = "#79c0ff"
            elif cat == "elite":
                icon = "⭐"
                base_col = "#ffa657"
            elif cat == "boss_quota":
                icon = "📌"
                base_col = "#e3b341"
            elif cat == "ho_dao":
                icon = "🙏"
                base_col = "#7ee787"
            elif cat == "market":
                icon = "💰"
                base_col = "#3fb950"
            else:
                icon = "✨"
                base_col = "#d2a8ff"

            hdr_col = "#64748b" if expired else base_col
            msg_col = "#64748b" if expired else "#edf2f7"
            eta_html = "" if expired else str(it.get("eta_html", ""))
            dead_tag = ' <span style="color:#64748b;">(Đã hạ)</span>' if it.get("dead") else ""
            safe_slot = html.escape(str(it.get("slot_name", "")))
            safe_msg = html.escape(str(it.get("msg", "")))
            blocks.append(
                f'<div style="margin-bottom:5px; padding-bottom:4px; border-bottom:1px solid #1f2937;">'
                f'<span style="color:#64748b; font-size:10px;">[{it.get("ts_str", "")}]</span> '
                f'<span style="color:{hdr_col}; font-weight:bold;">{icon} {safe_slot}</span>{eta_html}{dead_tag}<br>'
                f'<span style="color:{msg_col};">{safe_msg}</span></div>'
            )
        self.txt_notices.setHtml("".join(blocks))

    def add_important_notice(
        self,
        slot_name: str,
        message: str,
        category: str = "thien_co",
        slot_key: str = "",
        eid: int = 0,
    ) -> None:
        """Ghim thông báo Thiên Cơ / Tinh Anh / Quà Boss RIÊNG cho từng tab."""
        msg = (message or "").strip()
        if not msg:
            return
        sk = slot_key or self._active_notice_slot
        now_m = time.monotonic()

        if category == "elite" and eid > 0:
            dedup_key = f"{sk}:elite_eid:{eid}"
            dedup_window = 600.0
        else:
            dedup_key = f"{sk}:{category}:{msg}"
            dedup_window = 6.0

        if now_m - self._notice_dedup.get(dedup_key, 0.0) < dedup_window:
            return
        self._notice_dedup[dedup_key] = now_m
        if len(self._notice_dedup) > 200:
            self._notice_dedup = {k: v for k, v in self._notice_dedup.items() if now_m - v < 620.0}

        now_dt = datetime.now()
        ts = now_dt.strftime("%H:%M:%S")
        eta_html = ""
        m_min = re.search(r"trong\s+khoảng\s+(\d+)\s+phút", msg, re.IGNORECASE)
        if m_min:
            try:
                eta = (now_dt + timedelta(minutes=int(m_min.group(1)))).strftime("%H:%M")
                eta_html = f' <span style="color:#56d364; font-weight:bold;">(→ ~{eta})</span>'
            except Exception as _exc:
                log_suppressed('sidebar_widget.add_important_notice', _exc)

        entry = {
            "ts_str": ts,
            "ts_epoch": now_m,
            "slot_name": slot_name or sk,
            "msg": msg,
            "eta_html": eta_html,
            "category": category,
            "eid": int(eid),
            "dead": False,
        }
        bucket = self._notice_items_by_slot.setdefault(sk, [])
        bucket.insert(0, entry)
        if len(bucket) > 30:
            del bucket[30:]
        if sk == self._active_notice_slot:
            self._render_active_notices()

    def mark_elites_dead(self, slot_key: str, eids: List[int]) -> None:
        if not eids:
            return
        eid_set = set(int(x) for x in eids)
        bucket = self._notice_items_by_slot.get(slot_key)
        if not bucket:
            return
        changed = False
        for it in bucket:
            if it.get("category") == "elite" and not it.get("dead") and int(it.get("eid", 0)) in eid_set:
                it["dead"] = True
                changed = True
                self._notice_dedup.pop(f"{slot_key}:elite_eid:{it['eid']}", None)
        if changed and slot_key == self._active_notice_slot:
            self._render_active_notices()

    def move_slot(self, group_idx: int, from_idx: int, to_idx: int) -> None:
        if from_idx == to_idx or not (0 <= from_idx < 4 and 0 <= to_idx < 4):
            return
        g_num = group_idx + 1
        keys = [f"G{g_num}S{i + 1}" for i in range(4)]
        vals = [self._notice_items_by_slot.pop(k, None) for k in keys]
        vals.insert(to_idx, vals.pop(from_idx))
        for k, v in zip(keys, vals):
            if v is not None:
                self._notice_items_by_slot[k] = v
        self._render_active_notices()

    def clear_important_notices(self) -> None:
        self._notice_items_by_slot.pop(self._active_notice_slot, None)
        self.txt_notices.clear()

    def _load_registered_modules(self) -> None:
        for idx, mod_cls in enumerate(REGISTERED_MODULES):
            scroll = QScrollArea(self.module_stack)
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

            module = mod_cls(self.context, parent=scroll)
            scroll.setWidget(module)
            self.modules.append(module)
            self.module_stack.addWidget(scroll)

            icon_txt, short_name = _extract_icon_and_name(module.title)
            btn = QPushButton(icon_txt)
            btn.setObjectName("RailBtn")
            btn.setCheckable(True)
            btn.setFixedSize(46, 38)
            btn.setToolTip(module.title)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._rail_btn_group.addButton(btn, idx)
            self._rail_layout.addWidget(btn)
            self._rail_buttons.append(btn)
            module.on_attach()
            enforce_no_horizontal_scroll(module)
        self._rail_layout.addStretch()
        if self.modules:
            self.select_module_index(0)

    def refresh_from_groups(self, groups: List[GroupGridWidget], active_group_idx: int) -> None:
        total_open = sum(g.count_open_slots() for g in groups)
        self.lbl_summary.setText(f"{total_open} chạy")

        for idx, g in enumerate(groups):
            if idx < len(self._group_buttons):
                cnt = g.count_open_slots()
                self._group_buttons[idx].setText(f"N{idx + 1} ({cnt})")
                self._group_buttons[idx].setChecked(idx == active_group_idx)

    def shutdown_modules(self) -> None:
        for mod in self.modules:
            mod.on_shutdown()
