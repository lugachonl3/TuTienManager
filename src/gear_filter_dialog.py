"""
TuTienManager — PoE-Trade Style Gear Filter Builder Dialog (v7.55)
Cho phép tạo / sửa / bật tắt không giới hạn các bộ lọc trang bị theo nhóm điều kiện:
- AND (phải có tất cả dòng), COUNT (khớp ít nhất N dòng), NOT (loại trừ dòng)
- Lọc theo Ô trang bị, Giá trần, Số dòng (Min/Max), Bậc C1..C5, Khoảng giá trị Min..Max, Full C5.
"""
from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from gear_filter_engine import (
    GEAR_SLOTS,
    get_all_filterable_affixes,
    get_starter_rules,
    new_blank_rule,
)


class GearFilterDialog(QDialog):
    """Hộp thoại dựng Bộ Lọc Trang Bị kiểu PoE Trade (0 clipping, lưu tự do)."""

    def __init__(self, rules: List[dict], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("🎯 Bộ Lọc Trang Bị Nâng Cao (PoE-Style Filter · Hoán Bảo Đài & Chợ Trời)")
        self.resize(960, 620)
        self.setMinimumSize(860, 520)
        self._rules: List[dict] = copy.deepcopy(rules or [])
        self._cur_idx: int = -1
        self._loading_rule: bool = False
        self._all_affixes = get_all_filterable_affixes("")
        self._build_ui()
        self._refresh_rule_list(select_idx=0 if self._rules else -1)

    def get_rules(self) -> List[dict]:
        self._commit_current_rule()
        return copy.deepcopy(self._rules)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        hint = QLabel(
            "💡 Chạy ngầm đồng thời trên cả Hoán Bảo Đài (0x81) & Chợ Trời (0x9B). "
            "Hỗ trợ nhóm AND (phải có đủ), COUNT (khớp ≥ N dòng), NOT (loại trừ) với bậc C1–C5 & khoảng Min–Max."
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #8b949e; font-size: 11px;")
        root.addWidget(hint)

        body = QHBoxLayout()
        body.setSpacing(10)

        # --- Cột trái: Danh sách bộ lọc ---
        left = QVBoxLayout()
        left.setSpacing(6)
        lbl_l = QLabel("Danh sách bộ lọc:")
        lbl_l.setStyleSheet("color: #c9d1d9; font-weight: bold; font-size: 11px;")
        left.addWidget(lbl_l)

        self.lst_rules = QListWidget()
        self.lst_rules.setFixedWidth(250)
        self.lst_rules.setStyleSheet(
            "QListWidget { background-color: #0d1117; border: 1px solid #30363d; font-size: 11px; }"
            "QListWidget::item { padding: 5px 4px; }"
            "QListWidget::item:selected { background-color: #1f3554; color: #f0f6fc; }"
        )
        self.lst_rules.currentRowChanged.connect(self._on_select_rule)
        self.lst_rules.itemChanged.connect(self._on_rule_check_changed)
        left.addWidget(self.lst_rules, 1)

        l_btns = QHBoxLayout()
        l_btns.setSpacing(4)
        btn_new = QPushButton("+ Mới")
        btn_new.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_new.clicked.connect(self._on_new_rule)
        btn_dup = QPushButton("📋 Chép")
        btn_dup.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_dup.clicked.connect(self._on_dup_rule)
        btn_del = QPushButton("🗑 Xóa")
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.clicked.connect(self._on_del_rule)
        l_btns.addWidget(btn_new)
        l_btns.addWidget(btn_dup)
        l_btns.addWidget(btn_del)
        left.addLayout(l_btns)

        btn_tpl = QPushButton("↺ Thêm lại bộ mẫu gợi ý")
        btn_tpl.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_tpl.setStyleSheet("font-size: 10px; color: #79c0ff;")
        btn_tpl.clicked.connect(self._on_restore_templates)
        left.addWidget(btn_tpl)
        body.addLayout(left)

        # --- Cột phải: Trình dựng bộ lọc kiểu PoE ---
        self.right_scroll = QScrollArea()
        self.right_scroll.setWidgetResizable(True)
        self.right_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.right_panel = QWidget()
        self.right_lay = QVBoxLayout(self.right_panel)
        self.right_lay.setContentsMargins(6, 4, 6, 6)
        self.right_lay.setSpacing(8)

        # Hàng 1: Tên + Giá trần
        r1 = QHBoxLayout()
        r1.setSpacing(6)
        r1.addWidget(QLabel("Tên lọc:"))
        self.ed_name = QLineEdit()
        self.ed_name.setPlaceholderText("VD: Nhẫn C5 STCM + 2 dòng Công")
        r1.addWidget(self.ed_name, 1)
        r1.addWidget(QLabel("Giá trần (LT):"))
        self.spn_max_price = QSpinBox()
        self.spn_max_price.setRange(0, 999_999_999)
        self.spn_max_price.setSingleStep(50_000)
        self.spn_max_price.setSpecialValueText("Không giới hạn")
        self.spn_max_price.setFixedWidth(120)
        r1.addWidget(self.spn_max_price)
        self.right_lay.addLayout(r1)

        # Hàng 2: Ô trang bị (Checkbox 2 hàng x 4 cột)
        slot_box = QFrame()
        slot_box.setStyleSheet("QFrame { background-color: #101620; border: 1px solid #2b384c; border-radius: 4px; }")
        sl_lay = QVBoxLayout(slot_box)
        sl_lay.setContentsMargins(6, 5, 6, 5)
        sl_lay.setSpacing(4)
        sl_hdr = QLabel("Ô trang bị (bỏ trống hết = áp dụng cho MỌI ô):")
        sl_hdr.setStyleSheet("color: #8b949e; font-size: 10px; border: none;")
        sl_lay.addWidget(sl_hdr)
        grid = QGridLayout()
        grid.setSpacing(4)
        self._slot_checks: Dict[str, QCheckBox] = {}
        for idx, sname in enumerate(GEAR_SLOTS):
            cb = QCheckBox(sname)
            cb.setStyleSheet("font-size: 11px; border: none;")
            self._slot_checks[sname] = cb
            grid.addWidget(cb, idx // 4, idx % 4)
        sl_lay.addLayout(grid)
        self.right_lay.addWidget(slot_box)

        # Hàng 3a: Số dòng (Min/Max)
        r3a = QHBoxLayout()
        r3a.setSpacing(8)
        r3a.addWidget(QLabel("Số dòng:"))
        self.spn_min_lines = QSpinBox()
        self.spn_min_lines.setRange(0, 8)
        self.spn_min_lines.setSpecialValueText("Min: bất kỳ")
        self.spn_min_lines.setFixedWidth(104)
        self.spn_max_lines = QSpinBox()
        self.spn_max_lines.setRange(0, 8)
        self.spn_max_lines.setSpecialValueText("Max: bất kỳ")
        self.spn_max_lines.setFixedWidth(104)
        r3a.addWidget(self.spn_min_lines)
        r3a.addWidget(self.spn_max_lines)
        r3a.addStretch()
        self.right_lay.addLayout(r3a)

        # Hàng 3b: Số dòng C5 & Full C5 (tách hàng riêng để không bao giờ chồng/ép ngang)
        r3b = QHBoxLayout()
        r3b.setSpacing(10)
        r3b.addWidget(QLabel("Số dòng C5 ≥"))
        self.spn_min_c5 = QSpinBox()
        self.spn_min_c5.setRange(0, 8)
        self.spn_min_c5.setFixedWidth(64)
        r3b.addWidget(self.spn_min_c5)

        self.chk_all_c5 = QCheckBox("💎 Full C5 (mọi dòng đều C5)")
        self.chk_all_c5.setStyleSheet("color: #f2cc60; font-weight: bold;")
        r3b.addWidget(self.chk_all_c5)
        r3b.addStretch()
        self.right_lay.addLayout(r3b)

        # Hàng 4: Tiêu đề Nhóm Điều Kiện (PoE Stat Groups)
        ghdr = QHBoxLayout()
        lbl_g = QLabel("Nhóm điều kiện dòng (kiểu PoE Trade):")
        lbl_g.setStyleSheet("color: #79c0ff; font-weight: bold; font-size: 11px;")
        btn_add_grp = QPushButton("+ Thêm Nhóm (AND / COUNT / NOT)")
        btn_add_grp.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add_grp.setStyleSheet("color: #3fb950; font-weight: bold; font-size: 10px; padding: 3px 8px;")
        btn_add_grp.clicked.connect(self._on_add_group)
        ghdr.addWidget(lbl_g)
        ghdr.addStretch()
        ghdr.addWidget(btn_add_grp)
        self.right_lay.addLayout(ghdr)

        self.groups_container = QVBoxLayout()
        self.groups_container.setSpacing(6)
        self.right_lay.addLayout(self.groups_container)
        self.right_lay.addStretch()

        self.right_scroll.setWidget(self.right_panel)
        body.addWidget(self.right_scroll, 1)
        root.addLayout(body, 1)

        # Chân hộp thoại: Lưu & Đóng
        foot = QHBoxLayout()
        foot.addStretch()
        btn_ok = QPushButton("💾 Lưu & Áp dụng")
        btn_ok.setObjectName("PrimaryBtn")
        btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ok.clicked.connect(self.accept)
        btn_cancel = QPushButton("Hủy")
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.clicked.connect(self.reject)
        foot.addWidget(btn_ok)
        foot.addWidget(btn_cancel)
        root.addLayout(foot)

    def _refresh_rule_list(self, select_idx: int = -1) -> None:
        self.lst_rules.blockSignals(True)
        self.lst_rules.clear()
        for r in self._rules:
            it = QListWidgetItem(str(r.get("name") or "Bộ lọc"))
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if r.get("enabled", True) else Qt.CheckState.Unchecked)
            self.lst_rules.addItem(it)
        self.lst_rules.blockSignals(False)
        if 0 <= select_idx < len(self._rules):
            self.lst_rules.setCurrentRow(select_idx)
            self._load_rule_into_editor(select_idx)
        else:
            self._cur_idx = -1
            self.right_panel.setEnabled(False)

    def _on_rule_check_changed(self, item: QListWidgetItem) -> None:
        row = self.lst_rules.row(item)
        if 0 <= row < len(self._rules):
            self._rules[row]["enabled"] = item.checkState() == Qt.CheckState.Checked

    def _on_select_rule(self, row: int) -> None:
        if self._loading_rule:
            return
        self._commit_current_rule()
        self._load_rule_into_editor(row)

    def _commit_current_rule(self) -> None:
        if self._cur_idx < 0 or self._cur_idx >= len(self._rules):
            return
        r = self._rules[self._cur_idx]
        nm = self.ed_name.text().strip() or "Bộ lọc"
        r["name"] = nm
        r["max_price"] = int(self.spn_max_price.value())
        r["slots"] = [s for s, cb in self._slot_checks.items() if cb.isChecked()]
        r["min_lines"] = int(self.spn_min_lines.value())
        r["max_lines"] = int(self.spn_max_lines.value())
        r["min_c5_count"] = int(self.spn_min_c5.value())
        r["all_c5"] = bool(self.chk_all_c5.isChecked())
        # Cập nhật lại tên trong QListWidget
        it = self.lst_rules.item(self._cur_idx)
        if it is not None and it.text() != nm:
            self.lst_rules.blockSignals(True)
            it.setText(nm)
            self.lst_rules.blockSignals(False)

    def _load_rule_into_editor(self, row: int) -> None:
        self._loading_rule = True
        try:
            self._cur_idx = row
            if row < 0 or row >= len(self._rules):
                self.right_panel.setEnabled(False)
                return
            self.right_panel.setEnabled(True)
            r = self._rules[row]
            self.ed_name.setText(str(r.get("name") or ""))
            self.spn_max_price.setValue(int(r.get("max_price", 0) or 0))
            sel_slots = set(r.get("slots") or [])
            for s, cb in self._slot_checks.items():
                cb.setChecked(s in sel_slots)
            self.spn_min_lines.setValue(int(r.get("min_lines", 0) or 0))
            self.spn_max_lines.setValue(int(r.get("max_lines", 0) or 0))
            self.spn_min_c5.setValue(int(r.get("min_c5_count", 0) or 0))
            self.chk_all_c5.setChecked(bool(r.get("all_c5", False)))
            self._rebuild_groups_ui()
        finally:
            self._loading_rule = False

    def _clear_layout(self, lay: QVBoxLayout) -> None:
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            elif item.layout() is not None:
                self._clear_layout(item.layout())

    def _rebuild_groups_ui(self) -> None:
        self._clear_layout(self.groups_container)
        if self._cur_idx < 0 or self._cur_idx >= len(self._rules):
            return
        groups = self._rules[self._cur_idx].setdefault("groups", [])
        for g_idx, grp in enumerate(groups):
            card = QFrame()
            card.setStyleSheet(
                "QFrame { background-color: #111824; border: 1px solid #30363d; border-radius: 5px; }"
            )
            clay = QVBoxLayout(card)
            clay.setContentsMargins(6, 6, 6, 6)
            clay.setSpacing(4)

            hdr = QHBoxLayout()
            hdr.setSpacing(6)
            cmb_mode = QComboBox()
            cmb_mode.addItem("AND (Phải có TẤT CẢ)", "AND")
            cmb_mode.addItem("COUNT (Khớp ≥ N dòng)", "COUNT")
            cmb_mode.addItem("NOT (Loại bỏ nếu có)", "NOT")
            cur_mode = str(grp.get("mode") or "AND").upper()
            mi = cmb_mode.findData(cur_mode)
            if mi >= 0:
                cmb_mode.setCurrentIndex(mi)

            spn_cnt = QSpinBox()
            spn_cnt.setRange(1, 10)
            spn_cnt.setPrefix("≥ ")
            spn_cnt.setValue(max(1, int(grp.get("min_count", 1) or 1)))
            spn_cnt.setVisible(cur_mode == "COUNT")
            spn_cnt.setFixedWidth(58)

            def _on_mode_chg(_i, g_ref=grp, cm=cmb_mode, sp=spn_cnt):
                m_val = str(cm.currentData() or "AND")
                g_ref["mode"] = m_val
                sp.setVisible(m_val == "COUNT")

            cmb_mode.currentIndexChanged.connect(_on_mode_chg)
            spn_cnt.valueChanged.connect(lambda v, g_ref=grp: g_ref.__setitem__("min_count", int(v)))

            btn_add_st = QPushButton("+ Thêm dòng")
            btn_add_st.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_add_st.setStyleSheet("font-size: 10px; padding: 2px 6px; color: #79c0ff;")
            btn_add_st.clicked.connect(lambda _=False, gi=g_idx: self._on_add_stat(gi))

            btn_rm_g = QPushButton("✕")
            btn_rm_g.setFixedWidth(28)
            btn_rm_g.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_rm_g.setToolTip("Xóa nhóm điều kiện này")
            btn_rm_g.clicked.connect(lambda _=False, gi=g_idx: self._on_del_group(gi))

            hdr.addWidget(cmb_mode)
            hdr.addWidget(spn_cnt)
            hdr.addStretch()
            hdr.addWidget(btn_add_st)
            hdr.addWidget(btn_rm_g)
            clay.addLayout(hdr)

            for s_idx, st in enumerate(grp.setdefault("stats", [])):
                srow = QHBoxLayout()
                srow.setSpacing(6)

                cmb_aff = QComboBox()
                cmb_aff.setEditable(True)
                cmb_aff.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
                cmb_aff.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                cmb_aff.setMinimumContentsLength(18)
                cmb_aff.setMinimumWidth(190)
                for aid, anm, aside in self._all_affixes:
                    tag = f"[{aside[:1]}] " if aside else ""
                    cmb_aff.addItem(f"{tag}{anm} (#{aid})", aid)
                cur_aid = int(st.get("affix_id", 102) or 102)
                ai = cmb_aff.findData(cur_aid)
                if ai >= 0:
                    cmb_aff.setCurrentIndex(ai)
                comp = QCompleter(cmb_aff.model(), cmb_aff)
                comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
                comp.setFilterMode(Qt.MatchFlag.MatchContains)
                cmb_aff.setCompleter(comp)
                cmb_aff.currentIndexChanged.connect(
                    lambda _i, st_ref=st, ca=cmb_aff: st_ref.__setitem__("affix_id", int(ca.currentData() or 0))
                )

                cmb_tier = QComboBox()
                cmb_tier.setFixedWidth(68)
                for t_v in range(1, 6):
                    cmb_tier.addItem(f"≥ C{t_v}", t_v)
                ti = cmb_tier.findData(int(st.get("min_tier", 5) or 5))
                if ti >= 0:
                    cmb_tier.setCurrentIndex(ti)
                cmb_tier.currentIndexChanged.connect(
                    lambda _i, st_ref=st, ct=cmb_tier: st_ref.__setitem__("min_tier", int(ct.currentData() or 1))
                )

                spn_min = QDoubleSpinBox()
                spn_min.setRange(0, 99999)
                spn_min.setDecimals(1)
                spn_min.setSpecialValueText("Min")
                spn_min.setValue(float(st.get("min_val", 0) or 0))
                spn_min.setFixedWidth(72)
                spn_min.valueChanged.connect(lambda v, st_ref=st: st_ref.__setitem__("min_val", float(v)))

                spn_max = QDoubleSpinBox()
                spn_max.setRange(0, 99999)
                spn_max.setDecimals(1)
                spn_max.setSpecialValueText("Max")
                spn_max.setValue(float(st.get("max_val", 0) or 0))
                spn_max.setFixedWidth(72)
                spn_max.valueChanged.connect(lambda v, st_ref=st: st_ref.__setitem__("max_val", float(v)))

                btn_rm_s = QPushButton("✕")
                btn_rm_s.setFixedWidth(28)
                btn_rm_s.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_rm_s.clicked.connect(lambda _=False, gi=g_idx, si=s_idx: self._on_del_stat(gi, si))

                srow.addWidget(cmb_aff, 1)
                srow.addWidget(cmb_tier)
                srow.addWidget(spn_min)
                srow.addWidget(spn_max)
                srow.addWidget(btn_rm_s)
                clay.addLayout(srow)

            self.groups_container.addWidget(card)

    def _on_new_rule(self) -> None:
        self._commit_current_rule()
        self._rules.append(new_blank_rule(f"Bộ lọc #{len(self._rules) + 1}"))
        self._refresh_rule_list(select_idx=len(self._rules) - 1)

    def _on_dup_rule(self) -> None:
        self._commit_current_rule()
        if 0 <= self._cur_idx < len(self._rules):
            dup = copy.deepcopy(self._rules[self._cur_idx])
            dup["id"] = new_blank_rule()["id"]
            dup["name"] = f"{dup.get('name', 'Lọc')} (Bản sao)"
            self._rules.append(dup)
            self._refresh_rule_list(select_idx=len(self._rules) - 1)

    def _on_del_rule(self) -> None:
        if 0 <= self._cur_idx < len(self._rules):
            self._rules.pop(self._cur_idx)
            self._cur_idx = -1
            self._refresh_rule_list(select_idx=min(0, len(self._rules) - 1) if self._rules else -1)

    def _on_restore_templates(self) -> None:
        self._commit_current_rule()
        existing_ids = {str(r.get("id") or "") for r in self._rules}
        added = 0
        for tpl in get_starter_rules():
            if tpl["id"] not in existing_ids:
                self._rules.append(tpl)
                added += 1
        self._refresh_rule_list(select_idx=0 if self._rules else -1)
        QMessageBox.information(self, "Bộ mẫu gợi ý", f"Đã bổ sung {added} bộ lọc mẫu chưa có!")

    def _on_add_group(self) -> None:
        if 0 <= self._cur_idx < len(self._rules):
            self._commit_current_rule()
            self._rules[self._cur_idx].setdefault("groups", []).append(
                {"mode": "COUNT", "min_count": 1, "stats": [{"affix_id": 102, "min_tier": 5, "min_val": 0, "max_val": 0}]}
            )
            self._rebuild_groups_ui()

    def _on_del_group(self, g_idx: int) -> None:
        if 0 <= self._cur_idx < len(self._rules):
            grps = self._rules[self._cur_idx].get("groups") or []
            if 0 <= g_idx < len(grps):
                grps.pop(g_idx)
                self._rebuild_groups_ui()

    def _on_add_stat(self, g_idx: int) -> None:
        if 0 <= self._cur_idx < len(self._rules):
            grps = self._rules[self._cur_idx].get("groups") or []
            if 0 <= g_idx < len(grps):
                grps[g_idx].setdefault("stats", []).append(
                    {"affix_id": 102, "min_tier": 5, "min_val": 0, "max_val": 0}
                )
                self._rebuild_groups_ui()

    def _on_del_stat(self, g_idx: int, s_idx: int) -> None:
        if 0 <= self._cur_idx < len(self._rules):
            grps = self._rules[self._cur_idx].get("groups") or []
            if 0 <= g_idx < len(grps):
                sts = grps[g_idx].get("stats") or []
                if 0 <= s_idx < len(sts):
                    sts.pop(s_idx)
                    self._rebuild_groups_ui()
