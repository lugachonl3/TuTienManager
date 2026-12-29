from diag_logger import log_suppressed
import hashlib
import json
import re
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional
from urllib.parse import urlparse

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app_context import AppContext
from modules.base_module import BaseModule
from ws_hook import extract_utf8_strings, unpack_de_subpackets

# Tập opcode mà PacketDecoder đã biết / xử lý -> dùng cho Unknown Opcode Profiler (❓ Gói lạ)
_KNOWN_RECV_OPCODES = {
    0x00, 0x01, 0x02, 0x03, 0x05, 0x06, 0x0F,
    0x43, 0x44, 0x45, 0x46, 0x47, 0x48, 0x49, 0x4A, 0x4B, 0x4C, 0x4D, 0x4E, 0x4F,
    0x51, 0x52, 0x58, 0x59, 0x5A, 0x5B, 0x5C, 0x5D, 0x5E, 0x5F,
    0x61, 0x62, 0x66, 0x73, 0x7B, 0x81, 0x82, 0x96, 0x97, 0xA3, 0xAA, 0xB5, 0xC4, 0xDE, 0xF5,
}
_KNOWN_SEND_OPCODES = {
    0x00, 0x01, 0x02, 0x03, 0x05, 0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x0F,
    0x11, 0x12, 0x13, 0x14, 0x15, 0x1A, 0x28, 0x80,
}

# Các opcode nhịp nền bị lọc bỏ khi bật chế độ 🎯 Soi thao tác (Action Diff)
_DIFF_NOISE_RECV = {0x00, 0x01, 0x02, 0x03, 0x05, 0x0F, 0x46, 0x4A, 0x58, 0xAA}
_DIFF_NOISE_SEND = {0x00, 0x01, 0x02, 0x03, 0x05, 0x09, 0x0F}


class WsInspectorModule(BaseModule):
    """Trung tâm đọc & chẩn đoán dữ liệu thụ động (100% Read-Only): WS 4MB, HTTP fetch/XHR, Action Diff, Unknown Opcode Profiler & Live State."""

    module_id = "ws_inspector"
    title = "🔍 WS"
    AUTO_ROTATE_LIMIT = 4000
    MAX_HEX_SAVE_BYTES = 4_194_304  # 4 MB đồng bộ với ws_hook.py

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(context, parent)
        self._recording = False
        self._action_diff = False
        self._profile_unknown = False
        self._target_slot_key: str = ""  # VD: "G1S4"
        self._packets: Deque[Dict[str, Any]] = deque(maxlen=self.AUTO_ROTATE_LIMIT)
        self._total_seen = 0
        self._saved_chunks = 0
        self._unknown_stats: Dict[str, Dict[str, Any]] = {}  # "RECV:0x??" -> {count, last_ts, samples: [...]}
        self._unk_dirty = False
        self._http_saved_hashes: set[str] = set()
        self._state_snapshot_provider: Optional[Callable[[str], dict]] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(4)

        # Thanh chọn Tab chung cho cả 3 sub-tab
        row_slot = QHBoxLayout()
        row_slot.setSpacing(4)
        lbl_t = QLabel("Tab:")
        lbl_t.setStyleSheet("font-size: 11px; color: #8b949e;")
        self.cmb_slot = QComboBox()
        self.cmb_slot.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_slot.setMinimumContentsLength(6)
        self.cmb_slot.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.cmb_slot.currentIndexChanged.connect(self._on_target_changed)
        row_slot.addWidget(lbl_t, 0)
        row_slot.addWidget(self.cmb_slot, 1)
        root.addLayout(row_slot)

        self.sub_tabs = QTabWidget()
        self.sub_tabs.setStyleSheet("QTabBar::tab { padding: 3px 6px; font-size: 10px; }")
        root.addWidget(self.sub_tabs, 1)

        # ---------------- Sub-tab 1: 📡 Ghi gói + 🎯 Soi thao tác ----------------
        tab_rec = QWidget()
        layout = QVBoxLayout(tab_rec)
        layout.setContentsMargins(3, 4, 3, 3)
        layout.setSpacing(4)

        self.lbl_info = QLabel("⏸ Đã tạm dừng (0/4000 gói)")
        self.lbl_info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_info.setStyleSheet("color: #8b949e; font-weight: bold; font-size: 10px;")
        layout.addWidget(self.lbl_info)

        self.chk_auto_rotate = QCheckBox("✂ Tự cắt mỗi 4.000 gói")
        self.chk_auto_rotate.setChecked(True)
        self.chk_auto_rotate.setStyleSheet("color: #7ee787; font-size: 10px; font-weight: 600;")
        self.chk_auto_rotate.setToolTip("Khi đạt 4.000 gói: tự lưu thành file riêng, xóa bộ đệm và tiếp tục ghi liên tục")
        layout.addWidget(self.chk_auto_rotate)

        row1 = QHBoxLayout()
        row1.setSpacing(3)
        self.btn_toggle = QPushButton("● Ghi")
        self.btn_toggle.setToolTip("Bắt đầu / Tạm dừng ghi toàn bộ gói WebSocket của tab đang chọn")
        self.btn_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle.clicked.connect(self._toggle_recording)

        self.btn_diff = QPushButton("🎯 Soi")
        self.btn_diff.setCheckable(True)
        self.btn_diff.setToolTip(
            "Chế độ Soi thao tác (Action Diff): lọc bỏ 99% gói nhiễu nền (tọa độ 10Hz, ping, bước đi)\n"
            "để chỉ in đúng gói tin phát sinh từ thao tác bạn vừa bấm!"
        )
        self.btn_diff.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_diff.toggled.connect(self._toggle_action_diff)

        btn_mark = QPushButton("🔖 Mốc")
        btn_mark.setToolTip("Chèn ghi chú đánh dấu mốc thao tác vừa làm")
        btn_mark.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_mark.clicked.connect(self._insert_marker)

        row1.addWidget(self.btn_toggle, 1)
        row1.addWidget(self.btn_diff, 1)
        row1.addWidget(btn_mark, 1)
        layout.addLayout(row1)

        row2 = QHBoxLayout()
        row2.setSpacing(4)
        btn_save = QPushButton("💾 Lưu mẫu")
        btn_save.setObjectName("PrimaryBtn")
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save.clicked.connect(lambda _c=False: self._save_capture(auto_cut=False))

        btn_clear = QPushButton("🗑 Xóa")
        btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear.clicked.connect(self._clear_buffer)

        row2.addWidget(btn_save, 1)
        row2.addWidget(btn_clear, 1)
        layout.addLayout(row2)

        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setMaximumBlockCount(160)
        self.preview.setPlaceholderText("Chọn tab rồi bấm '● Ghi' hoặc '🎯 Soi' để bắt gói tin...")
        self.preview.setStyleSheet(
            "QPlainTextEdit { background-color: #0d1117; color: #c9d1d9; "
            "border: 1px solid #2b323c; font-family: Consolas, monospace; font-size: 10px; }"
        )
        layout.addWidget(self.preview, 1)

        # Quản lý danh sách file capture trong memory/captures/
        cap_hdr = QHBoxLayout()
        cap_hdr.setSpacing(3)
        self.lbl_cap_hdr = QLabel("📁 File gói (0)")
        self.lbl_cap_hdr.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_cap_hdr.setStyleSheet("color: #9ecbff; font-weight: bold; font-size: 10px;")
        btn_cap_ref = QPushButton("🔄")
        btn_cap_ref.setFixedSize(30, 22)
        btn_cap_ref.setToolTip("Tải lại danh sách file gói tin")
        btn_cap_ref.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cap_ref.clicked.connect(self.refresh_capture_files)

        btn_cap_del = QPushButton("🗑")
        btn_cap_del.setFixedSize(30, 22)
        btn_cap_del.setToolTip("Xóa file gói tin đang chọn")
        btn_cap_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cap_del.clicked.connect(self._delete_selected_capture)

        btn_cap_prune = QPushButton("🧹 Dọn")
        btn_cap_prune.setFixedHeight(22)
        btn_cap_prune.setToolTip("Giữ lại 10 file mới nhất, xóa các file cũ hơn")
        btn_cap_prune.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cap_prune.clicked.connect(self._prune_old_captures)

        cap_hdr.addWidget(self.lbl_cap_hdr, 1)
        cap_hdr.addWidget(btn_cap_ref, 0)
        cap_hdr.addWidget(btn_cap_del, 0)
        cap_hdr.addWidget(btn_cap_prune, 0)
        layout.addLayout(cap_hdr)

        self.cap_list = QListWidget()
        self.cap_list.setMaximumHeight(105)
        self.cap_list.setStyleSheet(
            "QListWidget { background-color: #0d1117; color: #c9d1d9; "
            "border: 1px solid #2b323c; font-size: 10px; }"
        )
        layout.addWidget(self.cap_list)
        self.sub_tabs.addTab(tab_rec, "📡 Ghi")

        # ---------------- Sub-tab 2: ❓ Gói lạ (Unknown Opcode Profiler) ----------------
        tab_unk = QWidget()
        u_lay = QVBoxLayout(tab_unk)
        u_lay.setContentsMargins(3, 4, 3, 3)
        u_lay.setSpacing(4)

        self.chk_profile_unk = QCheckBox("Bật soi opcode lạ")
        self.chk_profile_unk.setChecked(False)
        self.chk_profile_unk.setStyleSheet("color: #f2cc60; font-size: 10px; font-weight: bold;")
        self.chk_profile_unk.setToolTip(
            "Tự bóc gói con trong 0xDE và thống kê mọi opcode chưa được PacketDecoder giải mã.\n"
            "Tắt mặc định để không tốn CPU khi treo nhiều acc."
        )
        self.chk_profile_unk.toggled.connect(self._on_profile_unk_toggled)
        u_lay.addWidget(self.chk_profile_unk)

        self.lbl_unk_summary = QLabel("⏸ Đang tắt · 0 opcode lạ")
        self.lbl_unk_summary.setStyleSheet("color: #8b949e; font-size: 10px;")
        u_lay.addWidget(self.lbl_unk_summary)

        self.unk_table = QTableWidget(0, 3)
        self.unk_table.setHorizontalHeaderLabels(["Opcode", "Lần", "Mẫu"])
        self.unk_table.verticalHeader().setVisible(False)
        self.unk_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.unk_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.unk_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.unk_table.setStyleSheet(
            "QTableWidget { background-color: #0d1117; color: #c9d1d9; border: 1px solid #2b323c; font-size: 10px; }"
            "QHeaderView::section { background-color: #161b22; color: #8b949e; font-size: 10px; font-weight: bold; border: none; padding: 2px; }"
        )
        uh = self.unk_table.horizontalHeader()
        uh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        uh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        uh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.unk_table.setColumnWidth(0, 68)
        self.unk_table.setColumnWidth(1, 38)
        u_lay.addWidget(self.unk_table, 1)

        u_btns = QHBoxLayout()
        u_btns.setSpacing(3)
        btn_u_copy = QPushButton("📋 Copy")
        btn_u_copy.setToolTip("Copy mẫu hex + chuỗi của opcode đang chọn")
        btn_u_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_u_copy.clicked.connect(self._copy_selected_unknown)

        btn_u_export = QPushButton("💾 Xuất")
        btn_u_export.setToolTip("Xuất toàn bộ báo cáo opcode lạ ra memory/captures/")
        btn_u_export.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_u_export.clicked.connect(self._export_unknown_report)

        btn_u_clr = QPushButton("🗑 Xóa")
        btn_u_clr.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_u_clr.clicked.connect(self._clear_unknown_stats)

        u_btns.addWidget(btn_u_copy, 1)
        u_btns.addWidget(btn_u_export, 1)
        u_btns.addWidget(btn_u_clr, 1)
        u_lay.addLayout(u_btns)
        self.sub_tabs.addTab(tab_unk, "❓ Gói lạ")

        # ---------------- Sub-tab 3: 🧠 Trạng thái & Client Cache ----------------
        tab_st = QWidget()
        s_lay = QVBoxLayout(tab_st)
        s_lay.setContentsMargins(3, 4, 3, 3)
        s_lay.setSpacing(4)

        s_btns = QHBoxLayout()
        s_btns.setSpacing(4)
        btn_snap = QPushButton("🔄 Chụp")
        btn_snap.setObjectName("PrimaryBtn")
        btn_snap.setToolTip("Đọc tức thì toàn bộ dữ liệu tool đang nắm của tab đang chọn")
        btn_snap.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_snap.clicked.connect(self._refresh_live_state)

        btn_copy_st = QPushButton("📋 Copy")
        btn_copy_st.setToolTip("Copy nội dung JSON đang hiển thị vào clipboard")
        btn_copy_st.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_copy_st.clicked.connect(self._copy_state_json)

        s_btns.addWidget(btn_snap, 1)
        s_btns.addWidget(btn_copy_st, 0)
        s_lay.addLayout(s_btns)

        self.state_view = QPlainTextEdit()
        self.state_view.setReadOnly(True)
        self.state_view.setPlaceholderText("Bấm '🔄 Chụp trạng thái' để xem dữ liệu sống của nhân vật, hoặc bấm 1 file bên dưới để xem Client Cache...")
        self.state_view.setStyleSheet(
            "QPlainTextEdit { background-color: #0d1117; color: #c9d1d9; "
            "border: 1px solid #2b323c; font-family: Consolas, monospace; font-size: 10px; }"
        )
        s_lay.addWidget(self.state_view, 1)

        c_hdr = QHBoxLayout()
        c_hdr.setSpacing(3)
        self.lbl_cache_hdr = QLabel("🌐 Client Cache (0)")
        self.lbl_cache_hdr.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_cache_hdr.setStyleSheet("color: #7ee787; font-weight: bold; font-size: 10px;")

        btn_c_ref = QPushButton("🔄")
        btn_c_ref.setFixedSize(30, 22)
        btn_c_ref.setToolTip("Tải lại danh sách file HTTP fetch/XHR trong memory/client_cache/")
        btn_c_ref.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_c_ref.clicked.connect(self.refresh_client_cache)

        btn_c_clr = QPushButton("🗑")
        btn_c_clr.setFixedSize(30, 22)
        btn_c_clr.setToolTip("Xóa file Client Cache đang chọn")
        btn_c_clr.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_c_clr.clicked.connect(self._delete_selected_cache)

        c_hdr.addWidget(self.lbl_cache_hdr, 1)
        c_hdr.addWidget(btn_c_ref, 0)
        c_hdr.addWidget(btn_c_clr, 0)
        s_lay.addLayout(c_hdr)

        self.cache_list = QListWidget()
        self.cache_list.setMaximumHeight(105)
        self.cache_list.setStyleSheet(
            "QListWidget { background-color: #0d1117; color: #c9d1d9; "
            "border: 1px solid #2b323c; font-size: 10px; }"
        )
        self.cache_list.itemClicked.connect(self._on_cache_item_clicked)
        s_lay.addWidget(self.cache_list)
        self.sub_tabs.addTab(tab_st, "🧠 Trạng thái")

    def set_state_snapshot_provider(self, fn: Callable[[str], dict]) -> None:
        self._state_snapshot_provider = fn

    def on_attach(self) -> None:
        self.context.ws_packet_received.connect(self._on_ws_packet)
        self.context.http_resource_captured.connect(self._on_http_resource)
        self.refresh_slots()
        self.refresh_capture_files()
        self.refresh_client_cache()

    def refresh_slots(self) -> None:
        prev = self._target_slot_key
        self.cmb_slot.blockSignals(True)
        self.cmb_slot.clear()
        for g_idx, grp in enumerate(self.context.get_groups()):
            for s_idx, slot in enumerate(grp.slots):
                sk = f"G{g_idx + 1}S{s_idx + 1}"
                self.cmb_slot.addItem(f"{sk} - {slot.display_name}", sk)
        if prev:
            for i in range(self.cmb_slot.count()):
                if self.cmb_slot.itemData(i) == prev:
                    self.cmb_slot.setCurrentIndex(i)
                    break
        self._target_slot_key = str(self.cmb_slot.currentData() or "")
        self.cmb_slot.blockSignals(False)
        self._update_counter()

    def _on_target_changed(self) -> None:
        self._target_slot_key = str(self.cmb_slot.currentData() or "")
        self._update_counter()

    def _toggle_recording(self) -> None:
        self._recording = not self._recording
        if self._recording:
            self.btn_toggle.setText("⏸ Dừng")
            self.lbl_info.setStyleSheet("color: #f85149; font-weight: bold; font-size: 10px;")
        else:
            self.btn_toggle.setText("● Ghi")
            if self._action_diff:
                self.btn_diff.blockSignals(True)
                self.btn_diff.setChecked(False)
                self.btn_diff.blockSignals(False)
                self._action_diff = False
            self.lbl_info.setStyleSheet("color: #8b949e; font-weight: bold; font-size: 10px;")
        self._update_counter()

    def _toggle_action_diff(self, checked: bool) -> None:
        self._action_diff = bool(checked)
        if self._action_diff:
            self.btn_diff.setStyleSheet(
                "QPushButton { background-color: #9e6a03; color: #ffffff; font-weight: bold; border-radius: 3px; }"
            )
            if not self._recording:
                self._recording = True
                self.btn_toggle.setText("⏸ Dừng")
            self.lbl_info.setStyleSheet("color: #f2cc60; font-weight: bold; font-size: 10px;")
            self.preview.appendPlainText("--- 🎯 BẬT SOI THAO TÁC (lọc bỏ 0x46 / 0x09 / 0x0f / 0x58) ---")
        else:
            self.btn_diff.setStyleSheet("")
            self.lbl_info.setStyleSheet(
                "color: #f85149; font-weight: bold; font-size: 10px;"
                if self._recording
                else "color: #8b949e; font-weight: bold; font-size: 10px;"
            )
        self._update_counter()

    def _update_counter(self) -> None:
        if self._action_diff:
            prefix = "🎯 Đang soi"
        elif self._recording:
            prefix = "● Đang ghi"
        else:
            prefix = "⏸ Tạm dừng"
        tgt = f" [{self._target_slot_key}]" if self._target_slot_key else ""
        cut_txt = f" · {self._saved_chunks}f" if self._saved_chunks > 0 else ""
        self.lbl_info.setText(f"{prefix}{tgt} ({len(self._packets)}/{self.AUTO_ROTATE_LIMIT}{cut_txt})")

    def _insert_marker(self) -> None:
        note, ok = QInputDialog.getText(
            self, "Đánh dấu mốc thao tác", "Mô tả thao tác vừa thực hiện (vd: Nhặt Thiên Tứ, Mở M):"
        )
        cleaned = note.strip()
        if ok and cleaned:
            now = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            self._packets.append({"time": now, "type": "MARKER", "note": cleaned})
            self.preview.appendPlainText(f"--- [{now}] MỐC: {cleaned} ---")
            self._update_counter()

    # ---------------- Unknown Opcode Profiler ----------------
    def _on_profile_unk_toggled(self, checked: bool) -> None:
        self._profile_unknown = bool(checked)
        self._render_unknown_table()

    def _profile_subpackets(self, direction: str, raw: bytes, now_str: str) -> None:
        known = _KNOWN_SEND_OPCODES if direction == "SEND" else _KNOWN_RECV_OPCODES
        subs = unpack_de_subpackets(raw) if direction != "SEND" else [raw]
        changed = False
        for sub in subs:
            if not sub:
                continue
            op_i = sub[0]
            if op_i in known:
                continue
            key = f"{direction}:0x{op_i:02x}"
            ent = self._unknown_stats.get(key)
            if ent is None:
                ent = {"dir": direction, "op": f"0x{op_i:02x}", "count": 0, "last_ts": now_str, "samples": []}
                self._unknown_stats[key] = ent
            ent["count"] += 1
            ent["last_ts"] = now_str
            if len(ent["samples"]) < 3 or ent["count"] % 25 == 0:
                strs = extract_utf8_strings(sub)[:4]
                sample = {
                    "time": now_str,
                    "len": len(sub),
                    "strings": strs,
                    "hex": sub[:512].hex(" "),
                }
                if len(ent["samples"]) >= 3:
                    ent["samples"].pop(0)
                ent["samples"].append(sample)
            changed = True
        if changed:
            self._render_unknown_table()

    def _render_unknown_table(self) -> None:
        st_lbl = "🟢 Đang soi" if self._profile_unknown else "⏸ Đang tắt"
        self.lbl_unk_summary.setText(f"{st_lbl} · {len(self._unknown_stats)} opcode lạ")
        items = sorted(self._unknown_stats.items(), key=lambda kv: (-kv[1]["count"], kv[0]))
        self.unk_table.setRowCount(len(items))
        for r, (key, ent) in enumerate(items):
            c0 = QTableWidgetItem(f"{ent['dir'][0]} {ent['op']}")
            c0.setData(Qt.ItemDataRole.UserRole, key)
            c0.setForeground(QColor("#f2cc60"))
            c1 = QTableWidgetItem(str(ent["count"]))
            c1.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            last_s = ent["samples"][-1] if ent["samples"] else {}
            s_txt = " | ".join(last_s.get("strings") or []) or f"{last_s.get('len', 0)}B · {str(last_s.get('hex', ''))[:24]}"
            c2 = QTableWidgetItem(s_txt)
            c2.setToolTip(f"{key} ({ent['count']} lần)\nMới nhất: {ent['last_ts']}\n{s_txt}")
            self.unk_table.setItem(r, 0, c0)
            self.unk_table.setItem(r, 1, c1)
            self.unk_table.setItem(r, 2, c2)
            self.unk_table.setRowHeight(r, 21)

    def _copy_selected_unknown(self) -> None:
        row = self.unk_table.currentRow()
        if row < 0:
            return
        it = self.unk_table.item(row, 0)
        key = it.data(Qt.ItemDataRole.UserRole) if it else None
        if not key or key not in self._unknown_stats:
            return
        txt = json.dumps(self._unknown_stats[key], ensure_ascii=False, indent=2)
        QApplication.clipboard().setText(txt)
        self.context.log("WS Inspector", f"📋 Đã copy mẫu opcode lạ {key} vào clipboard.")

    def _export_unknown_report(self) -> None:
        if not self._unknown_stats:
            return
        captures_dir = Path(self.context.config.base_dir) / "memory" / "captures"
        captures_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = captures_dir / f"unknown_opcodes_{ts}.json"
        out_path.write_text(json.dumps(self._unknown_stats, ensure_ascii=False, indent=2), encoding="utf-8")
        self.context.log("WS Inspector", f"💾 Đã xuất {len(self._unknown_stats)} opcode lạ -> {out_path.name}")
        self.refresh_capture_files()

    def _clear_unknown_stats(self) -> None:
        self._unknown_stats.clear()
        self._render_unknown_table()

    # ---------------- WS Packet Handler ----------------
    def _on_ws_packet(self, group_idx: int, slot_idx: int, direction: str, raw: bytes) -> None:
        if not raw:
            return
        sk = f"G{group_idx + 1}S{slot_idx + 1}"
        if self._target_slot_key and sk != self._target_slot_key:
            return
        now = datetime.now().strftime("%H:%M:%S.%f")[:-3]

        if self._profile_unknown:
            self._profile_subpackets(direction, raw, now)

        if not self._recording:
            return

        self._total_seen += 1
        op_byte = raw[0]
        opcode = f"0x{op_byte:02x}"
        length = len(raw)

        # Chế độ 🎯 Soi thao tác (Action Diff): lọc bỏ 99% gói nhịp nền & bóc thẳng 0xDE!
        if self._action_diff:
            if direction == "SEND" and op_byte in _DIFF_NOISE_SEND:
                return
            if direction != "SEND":
                subs = unpack_de_subpackets(raw)
                kept = [s for s in subs if s and s[0] not in _DIFF_NOISE_RECV]
                if not kept:
                    return
                for sub in kept:
                    sop = f"0x{sub[0]:02x}"
                    s_strs = extract_utf8_strings(sub)
                    self._packets.append(
                        {
                            "time": now,
                            "slot": sk,
                            "dir": direction,
                            "op": sop,
                            "len": len(sub),
                            "strings": s_strs,
                            "hex": sub[:self.MAX_HEX_SAVE_BYTES].hex(" "),
                        }
                    )
                    s_preview = " | ".join(s_strs[:3]) if s_strs else sub[:24].hex(" ")
                    self.preview.appendPlainText(f"[{now}] {direction} {sop} ({len(sub)}B): {s_preview}")
                self._update_counter()
                return

        if length <= 7 and self._total_seen > 20 and opcode in ("0x00", "0x01", "0x02", "0x03"):
            return

        strings = extract_utf8_strings(raw)

        if direction == "SEND" and opcode in ("0x01", "0x02"):
            hex_preview = "<redacted>"
            strings = ["<redacted>"]
        else:
            hex_preview = raw[:self.MAX_HEX_SAVE_BYTES].hex(" ")

        self._packets.append(
            {
                "time": now,
                "slot": sk,
                "dir": direction,
                "op": opcode,
                "len": length,
                "strings": strings,
                "hex": hex_preview,
            }
        )

        if strings or self._action_diff:
            sample = " | ".join(strings[:3]) if strings else raw[:24].hex(" ")
            self.preview.appendPlainText(f"[{now}] {direction} {opcode} ({length}B): {sample}")

        if self.chk_auto_rotate.isChecked() and len(self._packets) >= self.AUTO_ROTATE_LIMIT:
            self._save_capture(auto_cut=True)
            return

        if len(self._packets) % 10 == 0 or strings:
            self._update_counter()

    # ---------------- HTTP fetch / XHR Passive Client Cache ----------------
    def _client_cache_dir(self) -> Path:
        d = Path(self.context.config.base_dir) / "memory" / "client_cache"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _on_http_resource(self, group_idx: int, slot_idx: int, method: str, status: int, url: str, body_text: str) -> None:
        if not body_text:
            return
        try:
            h8 = hashlib.sha256(body_text.encode("utf-8", errors="ignore")).hexdigest()[:8]
            parsed = urlparse(url)
            raw_path = (parsed.path or "root").strip("/") or "root"
            slug = re.sub(r"[^0-9A-Za-z._-]+", "_", raw_path)[-48:]
            dedup_key = f"{slug}_{h8}"
            if dedup_key in self._http_saved_hashes:
                return
            self._http_saved_hashes.add(dedup_key)
            ext = ".json" if (slug.lower().endswith(".json") or body_text.lstrip().startswith(("{", "["))) else ".txt"
            if slug.lower().endswith(ext):
                slug = slug[: -len(ext)]
            out_path = self._client_cache_dir() / f"{slug}_{h8}{ext}"
            if not out_path.exists():
                out_path.write_text(body_text, encoding="utf-8")
                self.refresh_client_cache()
        except Exception as _exc:
            log_suppressed('ws_inspector._on_http_resource', _exc)

    def refresh_client_cache(self) -> None:
        cdir = self._client_cache_dir()
        files = sorted(cdir.glob("*.*"), key=lambda p: p.stat().st_mtime, reverse=True)
        self.cache_list.clear()
        self.lbl_cache_hdr.setText(f"🌐 Client Cache ({len(files)})")
        for f in files[:40]:
            sz_kb = f.stat().st_size / 1024.0
            it = QListWidgetItem(f"{f.name} ({sz_kb:.1f}KB)")
            it.setData(Qt.ItemDataRole.UserRole, str(f))
            self.cache_list.addItem(it)

    def _on_cache_item_clicked(self, item: QListWidgetItem) -> None:
        fpath = item.data(Qt.ItemDataRole.UserRole)
        if not fpath:
            return
        try:
            p = Path(fpath)
            txt = p.read_text(encoding="utf-8", errors="replace")
            if p.suffix.lower() == ".json" and len(txt) <= 250_000:
                try:
                    txt = json.dumps(json.loads(txt), ensure_ascii=False, indent=2)
                except Exception as _exc:
                    log_suppressed('ws_inspector._on_cache_item_clicked', _exc)
            if len(txt) > 60_000:
                txt = txt[:60_000] + f"\n\n... (còn {len(txt) - 60_000:,} ký tự — xem file gốc tại {p.name})"
            self.state_view.setPlainText(txt)
        except Exception as exc:
            self.state_view.setPlainText(f"Không đọc được file: {exc}")

    def _delete_selected_cache(self) -> None:
        item = self.cache_list.currentItem()
        if item is None:
            return
        fpath = item.data(Qt.ItemDataRole.UserRole)
        if fpath:
            try:
                Path(fpath).unlink(missing_ok=True)
            except Exception as _exc:
                log_suppressed('ws_inspector._delete_selected_cache', _exc)
        self.refresh_client_cache()

    # ---------------- Live State Viewer ----------------
    def _refresh_live_state(self) -> None:
        if self._state_snapshot_provider is None:
            self.state_view.setPlainText("(Chưa gắn bộ đọc trạng thái sống)")
            return
        sk = self._target_slot_key or "G1S1"
        try:
            snap = self._state_snapshot_provider(sk)
            self.state_view.setPlainText(json.dumps(snap, ensure_ascii=False, indent=2))
        except Exception as exc:
            self.state_view.setPlainText(f"Lỗi chụp trạng thái: {exc}")

    def _copy_state_json(self) -> None:
        txt = self.state_view.toPlainText().strip()
        if txt:
            QApplication.clipboard().setText(txt)
            self.context.log("WS Inspector", "📋 Đã copy JSON trạng thái vào clipboard.")

    # ---------------- Buffer & Capture File Manager ----------------
    def _clear_buffer(self) -> None:
        self._packets.clear()
        self._total_seen = 0
        self._saved_chunks = 0
        self.preview.clear()
        self._update_counter()

    def _get_target_char_slug(self) -> str:
        txt = self.cmb_slot.currentText() if hasattr(self, "cmb_slot") else ""
        if " - " in txt:
            nm = txt.split(" - ", 1)[1].strip()
        elif " · " in txt:
            nm = txt.split(" · ", 1)[1].strip()
        else:
            nm = txt.strip()
        slug = re.sub(r"[^0-9A-Za-zÀ-ỹ_]+", "_", nm).strip("_")
        return slug[:24] if slug else "unknown"

    def refresh_capture_files(self) -> None:
        captures_dir = Path(self.context.config.base_dir) / "memory" / "captures"
        captures_dir.mkdir(parents=True, exist_ok=True)
        files = sorted(captures_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        self.cap_list.clear()
        self.lbl_cap_hdr.setText(f"📁 File gói ({len(files)})")
        for f in files[:30]:
            sz_mb = f.stat().st_size / (1024 * 1024)
            label = f"{f.name} ({sz_mb:.1f}MB)" if sz_mb >= 0.1 else f"{f.name} ({f.stat().st_size // 1024}KB)"
            it = QListWidgetItem(label)
            it.setData(Qt.ItemDataRole.UserRole, str(f))
            self.cap_list.addItem(it)

    def _delete_selected_capture(self) -> None:
        item = self.cap_list.currentItem()
        if item is None:
            return
        fpath = item.data(Qt.ItemDataRole.UserRole)
        if fpath:
            try:
                Path(fpath).unlink(missing_ok=True)
                self.context.log("WS Inspector", f"🗑 Đã xóa file gói tin: {Path(fpath).name}")
            except Exception as exc:
                self.context.log("WS Inspector", f"Không xóa được file: {exc}")
        self.refresh_capture_files()

    def _prune_old_captures(self) -> None:
        captures_dir = Path(self.context.config.base_dir) / "memory" / "captures"
        files = sorted(captures_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        removed = 0
        for f in files[10:]:
            try:
                f.unlink(missing_ok=True)
                removed += 1
            except Exception as _exc:
                log_suppressed('ws_inspector._prune_old_captures', _exc)
        self.context.log("WS Inspector", f"🧹 Đã dọn {removed} file gói tin cũ (giữ lại 10 file mới nhất).")
        self.refresh_capture_files()

    def _save_capture(self, auto_cut: bool = False) -> None:
        if not self._packets:
            self.context.log("WS Inspector", "Chưa có gói tin nào trong bộ đệm để lưu.")
            return
        captures_dir = Path(self.context.config.base_dir) / "memory" / "captures"
        captures_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        char_slug = self._get_target_char_slug()
        slot_tag = self._target_slot_key or "ALL"
        mode_tag = "_diff" if self._action_diff else ""
        if auto_cut:
            self._saved_chunks += 1
            out_path = captures_dir / f"ws_{char_slug}_{slot_tag}{mode_tag}_{ts}_p{self._saved_chunks:02d}.json"
        else:
            out_path = captures_dir / f"ws_{char_slug}_{slot_tag}{mode_tag}_{ts}.json"
        saved_count = len(self._packets)
        payload = {
            "captured_at": datetime.now().isoformat(),
            "target_slot": slot_tag,
            "character_name": char_slug,
            "action_diff": self._action_diff,
            "chunk_index": self._saved_chunks if auto_cut else 0,
            "total_seen": self._total_seen,
            "saved_count": saved_count,
            "packets": list(self._packets),
        }
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        if auto_cut:
            self._packets.clear()
            self.context.log("WS Inspector", f"✂ Đã tự cắt & lưu {saved_count} gói ({char_slug}) -> {out_path.name}")
            self.preview.appendPlainText(f"✂ Tự cắt lưu file #{self._saved_chunks}: {out_path.name}")
            self._update_counter()
        else:
            self.context.log("WS Inspector", f"Đã lưu {saved_count} gói ({char_slug}) vào: {out_path.name}")
            self.preview.appendPlainText(f"✔ Đã lưu: memory/captures/{out_path.name}")
        try:
            all_caps = sorted(captures_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
            for old_f in all_caps[20:]:
                old_f.unlink(missing_ok=True)
        except Exception as _exc:
            log_suppressed('ws_inspector._save_capture', _exc)
        self.refresh_capture_files()
