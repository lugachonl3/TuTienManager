import time
from typing import Callable, Dict, Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


class QuickStatusPanel(QWidget):
    """
    Bảng xem nhanh vị trí & độ trễ (5s đánh quái / 10s PK) đặt cạnh Nhật ký Log ở góc dưới phải.
    Bấm vào 1 dòng để nhảy ngay sang tab nhân vật tương ứng.
    """

    slot_jump_requested = Signal(int, int)  # group_idx, slot_idx

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._combat_until: Dict[str, float] = {}  # slot_key -> monotonic ts (5s combat delay)
        self._pk_until: Dict[str, float] = {}  # slot_key -> monotonic ts (10s PK delay)
        self._gather_until: Dict[str, float] = {}  # slot_key -> monotonic ts (đang vận/thu thập 0x5c)
        self._data_provider: Optional[Callable[[], tuple]] = None
        self._current_group_idx: int = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(2)

        hdr = QHBoxLayout()
        hdr.setContentsMargins(4, 1, 4, 1)
        title = QLabel("📍 Vị trí & Delay nhanh")
        title.setStyleSheet("color: #79c0ff; font-weight: bold; font-size: 11px;")
        self.lbl_summary = QLabel("")
        self.lbl_summary.setStyleSheet("color: #8b949e; font-size: 10px;")
        hdr.addWidget(title)
        hdr.addStretch(1)
        hdr.addWidget(self.lbl_summary)
        root.addLayout(hdr)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Nhân vật", "Map", "Khu", "Delay"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(20)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setStyleSheet(
            "QTableWidget { background-color: #0d1117; alternate-background-color: #121821; "
            "color: #e6edf3; border: 1px solid #263040; border-radius: 4px; font-size: 11px; }"
            "QHeaderView::section { background-color: #161c26; color: #8b949e; border: none; "
            "border-bottom: 1px solid #263040; padding: 2px 4px; font-size: 10px; font-weight: bold; }"
            "QTableWidget::item:selected { background-color: #1f3b5c; }"
        )
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 118)
        self.table.setColumnWidth(2, 46)
        self.table.setColumnWidth(3, 86)
        self.table.cellClicked.connect(self._on_cell_clicked)
        root.addWidget(self.table, 1)

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(500)
        self._tick_timer.timeout.connect(self.refresh)
        self._tick_timer.start()

    def set_data_provider(self, provider: Callable[[], tuple]) -> None:
        """provider() -> (group_idx, slots, characters_dict, real_leader_keys_set)."""
        self._data_provider = provider

    def mark_combat_delay(self, slot_key: str, seconds: float = 5.0) -> None:
        until = time.monotonic() + max(0.5, seconds)
        if until > self._combat_until.get(slot_key, 0.0):
            self._combat_until[slot_key] = until

    def mark_pk_delay(self, slot_key: str, seconds: float = 10.0) -> None:
        until = time.monotonic() + max(0.5, seconds)
        if until > self._pk_until.get(slot_key, 0.0):
            self._pk_until[slot_key] = until

    def mark_gathering(self, slot_key: str, seconds: float = 5.0) -> None:
        self._gather_until[slot_key] = time.monotonic() + max(0.5, seconds)

    def clear_gathering(self, slot_key: str) -> None:
        self._gather_until.pop(slot_key, None)

    def _on_cell_clicked(self, row: int, _col: int) -> None:
        item = self.table.item(row, 0)
        if item is not None:
            s_idx = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(s_idx, int):
                self.slot_jump_requested.emit(self._current_group_idx, s_idx)

    def refresh(self) -> None:
        if not self.isVisible() or self._data_provider is None:
            return
        try:
            g_idx, slots, characters, real_leader_keys = self._data_provider()
        except Exception:
            return
        self._current_group_idx = g_idx
        now = time.monotonic()

        # Chỉ hiển thị các ô đang mở (nếu chưa mở ô nào thì hiển thị 4 ô đầu)
        open_indices = [i for i, sl in enumerate(slots) if sl.is_open]
        show_indices = open_indices if open_indices else list(range(min(4, len(slots))))

        busy_cnt = 0
        self.table.setUpdatesEnabled(False)
        try:
            if self.table.rowCount() != len(show_indices):
                self.table.setRowCount(len(show_indices))
            for r, s_idx in enumerate(show_indices):
                sl = slots[s_idx]
                sk = f"G{g_idx + 1}S{s_idx + 1}"
                ch = characters.get(sk)
                is_ldr = sk in real_leader_keys
                name_txt = (f"👑 {ch.name}" if (ch and ch.name) else (f"👑 {sl.display_name}")) if is_ldr else (
                    ch.name if (ch and ch.name) else sl.display_name
                )
                map_txt = ch.map_name if (ch and ch.map_id >= 0) else ("Đang vào..." if sl.is_open else "Chưa mở")
                ch_txt = f"K{ch.channel}" if (ch and ch.channel > 0) else "-"

                pk_rem = self._pk_until.get(sk, 0.0) - now
                cb_rem = self._combat_until.get(sk, 0.0) - now
                gt_rem = self._gather_until.get(sk, 0.0) - now
                if not sl.is_open:
                    delay_txt, delay_col = "⚫ Chờ", "#6e7681"
                elif gt_rem > 0.1:
                    delay_txt, delay_col = f"🌿 Vận {gt_rem:.1f}s", "#56d364"
                    busy_cnt += 1
                elif pk_rem > 0.1:
                    delay_txt, delay_col = f"🩸 PK {pk_rem:.1f}s", "#f85149"
                    busy_cnt += 1
                elif cb_rem > 0.1:
                    delay_txt, delay_col = f"⚔ {cb_rem:.1f}s", "#d29922"
                    busy_cnt += 1
                else:
                    delay_txt, delay_col = "🟢 Rảnh", "#3fb950"

                it0 = self.table.item(r, 0) or QTableWidgetItem()
                it0.setText(name_txt)
                it0.setData(Qt.ItemDataRole.UserRole, s_idx)
                it0.setForeground(QColor("#f2cc60" if is_ldr else "#e6edf3"))
                if self.table.item(r, 0) is None:
                    self.table.setItem(r, 0, it0)

                it1 = self.table.item(r, 1) or QTableWidgetItem()
                it1.setText(map_txt)
                it1.setForeground(QColor("#c9d1d9"))
                if self.table.item(r, 1) is None:
                    self.table.setItem(r, 1, it1)

                it2 = self.table.item(r, 2) or QTableWidgetItem()
                it2.setText(ch_txt)
                it2.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it2.setForeground(QColor("#79c0ff"))
                if self.table.item(r, 2) is None:
                    self.table.setItem(r, 2, it2)

                it3 = self.table.item(r, 3) or QTableWidgetItem()
                it3.setText(delay_txt)
                it3.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                it3.setForeground(QColor(delay_col))
                if self.table.item(r, 3) is None:
                    self.table.setItem(r, 3, it3)
        finally:
            self.table.setUpdatesEnabled(True)

        self.lbl_summary.setText(f"{len(open_indices)} mở · {busy_cnt} đang delay")
