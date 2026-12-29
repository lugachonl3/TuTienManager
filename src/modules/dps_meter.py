"""
TuTienManager — Combat Meter Pro (v7.56 · Giai Đoạn 3)
Đo DPS realtime trực tiếp từ gói RECV 0x4C + tên 377 kỹ năng chính chủ (combat.json):
- Tách chi tiết từng kỹ năng: Tỷ trọng %, Non-Crit TB, Crit TB, Bội số Crit, Crit%, Hits/s.
- Tính DPS Chuẩn Hóa tại Crit Cap (mặc định 50% — loại bỏ hoàn toàn nhiễu RNG Crit khi test cọc gỗ 15–30s!).
- Hỗ trợ Lưu Mốc A -> Đổi đồ -> So sánh trực tiếp Mốc B vs Mốc A (% tăng/giảm sát thương thật!).
"""
from __future__ import annotations

import copy
import time
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from app_context import AppContext
from knowledge_engine import load_official_wiki_data
from modules.base_module import BaseModule


def _fmt_num(val: float) -> str:
    if val >= 1_000_000_000:
        return f"{val / 1_000_000_000:.2f}B"
    if val >= 1_000_000:
        return f"{val / 1_000_000:.2f}M"
    if val >= 1_000:
        return f"{val / 1_000:.1f}k"
    return f"{int(round(val))}"


def compute_session_metrics(sess: dict, crit_cap_pct: float = 50.0) -> dict:
    """
    Tính toàn bộ chỉ số DPS thực & DPS chuẩn hóa tại crit_cap_pct (mặc định 50%) từ 1 phiên đo.
    Công thức chuẩn hóa cho từng kỹ năng:
        E[dmg_per_hit @ cap] = cap * avg_crit + (1 - cap) * avg_noncrit
        DPS_norm = sum_skills( hits_per_sec * E[dmg_per_hit @ cap] )
    """
    t0 = float(sess.get("first_ts", 0.0) or 0.0)
    t1 = float(sess.get("last_ts", 0.0) or 0.0)
    dur = max(0.5, t1 - t0) if (t0 > 0.0 and t1 >= t0) else 0.0
    skills: Dict[int, dict] = sess.get("skills") or {}
    cap = max(0.0, min(1.0, float(crit_cap_pct) / 100.0))

    total_dmg = 0
    total_hits = 0
    true_crits = 0
    true_trials = 0  # chỉ tính flag 0 & 1 (bỏ flag=8 DoT/proc không crit)
    dps_norm_total = 0.0
    skill_rows: List[dict] = []

    for sid, st in skills.items():
        n_nc = int(st.get("n_nc", 0))
        s_nc = int(st.get("s_nc", 0))
        n_cr = int(st.get("n_cr", 0))
        s_cr = int(st.get("s_cr", 0))
        n_f8 = int(st.get("n_f8", 0))
        s_f8 = int(st.get("s_f8", 0))
        h_cnt = n_nc + n_cr + n_f8
        if h_cnt <= 0:
            continue
        tot_s = s_nc + s_cr + s_f8
        total_dmg += tot_s
        total_hits += h_cnt
        true_crits += n_cr
        true_trials += n_nc + n_cr

        avg_nc = (s_nc / n_nc) if n_nc > 0 else 0.0
        avg_cr = (s_cr / n_cr) if n_cr > 0 else 0.0
        avg_f8 = (s_f8 / n_f8) if n_f8 > 0 else 0.0
        crit_mult = (avg_cr / avg_nc) if (avg_nc > 0 and avg_cr > 0) else 0.0
        crit_pct = (n_cr * 100.0 / (n_nc + n_cr)) if (n_nc + n_cr) > 0 else 0.0
        hps = (h_cnt / dur) if dur > 0 else 0.0

        # Tính DPS chuẩn hóa tại crit_cap cho riêng chiêu này
        if dur > 0:
            main_hps = (n_nc + n_cr) / dur
            f8_dps = (s_f8 / dur) if n_f8 > 0 else 0.0
            if n_nc > 0 and n_cr > 0:
                exp_hit = cap * avg_cr + (1.0 - cap) * avg_nc
                sk_dps_norm = main_hps * exp_hit + f8_dps
            elif n_cr > 0:
                sk_dps_norm = main_hps * avg_cr + f8_dps
            else:
                sk_dps_norm = main_hps * avg_nc + f8_dps
        else:
            sk_dps_norm = 0.0
        dps_norm_total += sk_dps_norm

        skill_rows.append(
            {
                "skill_id": sid,
                "hits": h_cnt,
                "hps": hps,
                "crit_pct": crit_pct,
                "avg_nc": avg_nc,
                "avg_cr": avg_cr,
                "avg_f8": avg_f8,
                "crit_mult": crit_mult,
                "total_dmg": tot_s,
                "dps_norm": sk_dps_norm,
            }
        )

    skill_rows.sort(key=lambda r: r["total_dmg"], reverse=True)
    for r in skill_rows:
        r["share_pct"] = (r["total_dmg"] * 100.0 / total_dmg) if total_dmg > 0 else 0.0

    raw_dps = (total_dmg / dur) if dur > 0 else 0.0
    overall_crit_pct = (true_crits * 100.0 / true_trials) if true_trials > 0 else 0.0
    overall_hps = (total_hits / dur) if dur > 0 else 0.0

    return {
        "dur": dur,
        "total_dmg": total_dmg,
        "total_hits": total_hits,
        "raw_dps": raw_dps,
        "dps_norm": dps_norm_total,
        "crit_pct": overall_crit_pct,
        "hps": overall_hps,
        "crit_cap": crit_cap_pct,
        "skills": skill_rows,
    }


class CombatMeterModule(BaseModule):
    """Module 📊 DPS — Đo sát thương theo chiêu, Chuẩn hóa 50% Crit Cap & So sánh Mốc A/B."""

    module_id = "dps_meter"
    title = "📊 DPS"

    def __init__(self, context: AppContext, parent=None) -> None:
        super().__init__(context, parent)
        self._skill_names: Dict[int, str] = self._load_skill_names()
        self._sessions: Dict[str, dict] = {}  # slot_key -> {first_ts, last_ts, skills: {sid: {...}}}
        self._snapshots_a: Dict[str, dict] = {}  # slot_key -> computed metrics snapshot A
        self._recording: bool = True
        self._slot_keys: List[str] = []

        self._build_ui()

        self._ui_timer = QTimer(self)
        self._ui_timer.setInterval(500)
        self._ui_timer.timeout.connect(self._refresh_ui)
        self._ui_timer.start()

    @staticmethod
    def _load_skill_names() -> Dict[int, str]:
        wd = load_official_wiki_data()
        out: Dict[int, str] = {0: "Trạng thái / DoT"}
        for k, meta in (wd.get("skills") or {}).items():
            try:
                sid = int(k)
                nm = str(meta.get("name") or "").strip()
                if nm:
                    out[sid] = nm
            except Exception:
                continue
        return out

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(4)

        # Hàng 1: Chọn nhân vật + Nút Tạm dừng / Reset
        r1 = QHBoxLayout()
        r1.setSpacing(4)
        self.cmb_slot = QComboBox()
        self.cmb_slot.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.cmb_slot.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_slot.setMinimumContentsLength(5)
        self.cmb_slot.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.cmb_slot.setStyleSheet("font-size: 10px;")
        self.cmb_slot.currentIndexChanged.connect(lambda _i: self._refresh_ui(force=True))

        self.btn_toggle = QPushButton("⏸")
        self.btn_toggle.setFixedWidth(30)
        self.btn_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle.setToolTip("Tạm dừng / Tiếp tục ghi nhận sát thương")
        self.btn_toggle.clicked.connect(self._on_toggle_recording)

        btn_rst = QPushButton("↺")
        btn_rst.setFixedWidth(30)
        btn_rst.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_rst.setToolTip("Reset phiên đo DPS hiện tại của acc đang chọn về 0")
        btn_rst.clicked.connect(self._on_reset_session)

        r1.addWidget(self.cmb_slot, 1)
        r1.addWidget(self.btn_toggle)
        r1.addWidget(btn_rst)
        root.addLayout(r1)

        # Hàng 2: Crit Cap % + Lưu Mốc A + Xóa Mốc A
        r2 = QHBoxLayout()
        r2.setSpacing(4)
        lbl_cc = QLabel("Crit:")
        lbl_cc.setStyleSheet("color: #8b949e; font-size: 10px;")
        self.spn_crit_cap = QSpinBox()
        self.spn_crit_cap.setRange(1, 100)
        self.spn_crit_cap.setValue(50)
        self.spn_crit_cap.setSuffix("%")
        self.spn_crit_cap.setToolTip("Tỉ lệ Chí mạng chuẩn hóa (mặc định 50% Crit Cap) để triệt nhiễu RNG khi so sánh đồ")
        self.spn_crit_cap.valueChanged.connect(lambda _v: self._refresh_ui(force=True))

        self.btn_save_a = QPushButton("📌 Mốc A")
        self.btn_save_a.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save_a.setStyleSheet("color: #f2cc60; font-weight: bold; font-size: 10px; padding: 2px 6px;")
        self.btn_save_a.setToolTip("Lưu kết quả hiện tại làm Mốc A, rồi Reset để đổi đồ & đo Mốc B so sánh trực tiếp!")
        self.btn_save_a.clicked.connect(self._on_save_snapshot_a)

        self.btn_clr_a = QPushButton("✕")
        self.btn_clr_a.setFixedWidth(30)
        self.btn_clr_a.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clr_a.setToolTip("Xóa Mốc A")
        self.btn_clr_a.clicked.connect(self._on_clear_snapshot_a)

        r2.addWidget(lbl_cc)
        r2.addWidget(self.spn_crit_cap)
        r2.addWidget(self.btn_save_a, 1)
        r2.addWidget(self.btn_clr_a)
        root.addLayout(r2)

        # Khung KPI tổng quan
        kpi_box = QFrame()
        kpi_box.setStyleSheet(
            "QFrame { background-color: #101620; border: 1px solid #2b384c; border-radius: 4px; }"
        )
        klay = QVBoxLayout(kpi_box)
        klay.setContentsMargins(6, 5, 6, 5)
        klay.setSpacing(2)

        self.lbl_dps_norm = QLabel("🎯 DPS@50%: —")
        self.lbl_dps_norm.setStyleSheet("color: #3fb950; font-weight: bold; font-size: 12px; border: none;")
        self.lbl_dps_raw = QLabel("DPS thực: — · TG: 0.0s · Crit: —")
        self.lbl_dps_raw.setStyleSheet("color: #c9d1d9; font-size: 10px; border: none;")
        self.lbl_compare = QLabel("")
        self.lbl_compare.setWordWrap(True)
        self.lbl_compare.setVisible(False)
        self.lbl_compare.setStyleSheet("color: #d2a8ff; font-weight: bold; font-size: 10px; border: none;")

        klay.addWidget(self.lbl_dps_norm)
        klay.addWidget(self.lbl_dps_raw)
        klay.addWidget(self.lbl_compare)
        root.addWidget(kpi_box)

        # Bảng chi tiết từng kỹ năng (5 cột gọn, 0 cắt lề trong sidebar 294px)
        self.tbl_skills = QTableWidget(0, 5)
        self.tbl_skills.setHorizontalHeaderLabels(["Chiêu", "%", "Thường", "Crit", "DPS50"])
        self.tbl_skills.verticalHeader().setVisible(False)
        self.tbl_skills.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl_skills.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl_skills.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_skills.setStyleSheet(
            "QTableWidget { background-color: #0d1117; border: 1px solid #30363d; font-size: 10px; gridline-color: #21262d; }"
            "QHeaderView::section { background-color: #161b22; color: #c9d1d9; border: 1px solid #21262d; padding: 2px; font-size: 10px; font-weight: bold; }"
        )
        hdr = self.tbl_skills.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col_i, w_px in ((1, 34), (2, 48), (3, 52), (4, 52)):
            hdr.setSectionResizeMode(col_i, QHeaderView.ResizeMode.Fixed)
            self.tbl_skills.setColumnWidth(col_i, w_px)
        root.addWidget(self.tbl_skills, 1)

        lbl_tip = QLabel("💡 Rê chuột vào từng dòng chiêu để xem Bội số Crit, Hits/s & % so với Mốc A.")
        lbl_tip.setWordWrap(True)
        lbl_tip.setStyleSheet("color: #8b949e; font-size: 10px;")
        root.addWidget(lbl_tip)

    def on_attach(self) -> None:
        self.context.active_group_changed.connect(lambda _g: self.refresh_slots())
        self.refresh_slots()

    def refresh_slots(self) -> None:
        prev_sk = self._current_slot_key()
        self.cmb_slot.blockSignals(True)
        self.cmb_slot.clear()
        self._slot_keys.clear()
        for g_i, gw in enumerate(self.context.get_groups()):
            for s_i, sl in enumerate(gw.slots):
                if sl.is_open:
                    sk = f"G{g_i + 1}S{s_i + 1}"
                    self._slot_keys.append(sk)
                    self.cmb_slot.addItem(f"{sk} · {sl.display_name}", sk)
        if not self._slot_keys:
            self.cmb_slot.addItem("(Chưa mở acc)", "")
        else:
            idx = self.cmb_slot.findData(prev_sk)
            self.cmb_slot.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_slot.blockSignals(False)

    def _current_slot_key(self) -> str:
        return str(self.cmb_slot.currentData() or "")

    def handle_combat_hits(self, slot_key: str, hits: List[dict]) -> None:
        """Nhận danh sách nhát đánh RECV 0x4C của nhân vật slot_key (0% overhead khi rỗng)."""
        if not self._recording or not hits:
            return
        now = time.monotonic()
        sess = self._sessions.get(slot_key)
        # Tự động reset phiên mới nếu ngừng đánh quá 20 giây (tiện đánh cọc nhiều lượt liên tiếp!)
        if sess is None or (now - float(sess.get("last_ts", 0.0))) > 20.0:
            sess = {"first_ts": now, "last_ts": now, "skills": {}}
            self._sessions[slot_key] = sess
        sess["last_ts"] = now
        sk_map: Dict[int, dict] = sess["skills"]
        for h in hits:
            sid = int(h.get("skill_id", 0) or 0)
            dmg = int(h.get("dmg", 0) or 0)
            cr = int(h.get("crit", 0) or 0)
            if dmg <= 0:
                continue
            st = sk_map.get(sid)
            if st is None:
                st = {"n_nc": 0, "s_nc": 0, "n_cr": 0, "s_cr": 0, "n_f8": 0, "s_f8": 0}
                sk_map[sid] = st
            if cr == 1:
                st["n_cr"] += 1
                st["s_cr"] += dmg
            elif cr == 0:
                st["n_nc"] += 1
                st["s_nc"] += dmg
            else:
                st["n_f8"] += 1
                st["s_f8"] += dmg

    def _on_toggle_recording(self) -> None:
        self._recording = not self._recording
        self.btn_toggle.setText("⏸" if self._recording else "▶")
        self.btn_toggle.setStyleSheet("" if self._recording else "color: #f2cc60; font-weight: bold;")

    def _on_reset_session(self) -> None:
        sk = self._current_slot_key()
        if sk:
            self._sessions.pop(sk, None)
        self._refresh_ui(force=True)

    def _on_save_snapshot_a(self) -> None:
        sk = self._current_slot_key()
        if not sk or sk not in self._sessions:
            return
        cap = float(self.spn_crit_cap.value())
        m_a = compute_session_metrics(self._sessions[sk], cap)
        if m_a["total_hits"] <= 0:
            return
        self._snapshots_a[sk] = copy.deepcopy(m_a)
        # Tự động reset phiên hiện tại để người chơi đổi đồ & đo Mốc B ngay!
        self._sessions.pop(sk, None)
        self.context.log(
            "Đo DPS",
            f"📌 [{sk}] Đã lưu Mốc A: DPS@{int(cap)}% = {_fmt_num(m_a['dps_norm'])}/s (thực {_fmt_num(m_a['raw_dps'])}/s, {m_a['dur']:.1f}s). Đổi đồ & đánh tiếp để so sánh Mốc B!",
        )
        self._refresh_ui(force=True)

    def _on_clear_snapshot_a(self) -> None:
        sk = self._current_slot_key()
        if sk:
            self._snapshots_a.pop(sk, None)
        self._refresh_ui(force=True)

    def _refresh_ui(self, force: bool = False) -> None:
        if not force and not self.isVisible():
            return
        sk = self._current_slot_key()
        cap = float(self.spn_crit_cap.value())
        snap_a = self._snapshots_a.get(sk) if sk else None
        sess = self._sessions.get(sk) if sk else None

        if not sess:
            self.lbl_dps_norm.setText(f"🎯 DPS@{int(cap)}%: —")
            self.lbl_dps_raw.setText("Đánh quái hoặc cọc gỗ để bắt đầu đo...")
            if snap_a is not None:
                self.lbl_compare.setVisible(True)
                self.lbl_compare.setText(
                    f"📌 Mốc A: DPS@{int(snap_a['crit_cap'])}% = {_fmt_num(snap_a['dps_norm'])}/s ({snap_a['dur']:.1f}s) — Đang chờ Mốc B..."
                )
            else:
                self.lbl_compare.setVisible(False)
            self.tbl_skills.setRowCount(0)
            return

        m = compute_session_metrics(sess, cap)
        self.lbl_dps_norm.setText(f"🎯 DPS@{int(cap)}%: {_fmt_num(m['dps_norm'])}/s")
        self.lbl_dps_raw.setText(
            f"Thực: {_fmt_num(m['raw_dps'])}/s · {m['dur']:.1f}s · Crit: {m['crit_pct']:.1f}% · {m['hps']:.1f} h/s"
        )

        # So sánh Mốc B (hiện tại) vs Mốc A (đã lưu)
        a_by_sid: Dict[int, dict] = {}
        if snap_a is not None and snap_a["dps_norm"] > 0:
            diff_pct = (m["dps_norm"] - snap_a["dps_norm"]) * 100.0 / snap_a["dps_norm"]
            sign = "+" if diff_pct >= 0 else ""
            col = "#3fb950" if diff_pct >= 0 else "#ff7b72"
            self.lbl_compare.setVisible(True)
            self.lbl_compare.setStyleSheet(f"color: {col}; font-weight: bold; font-size: 10px; border: none;")
            self.lbl_compare.setText(
                f"⚖ So với Mốc A ({_fmt_num(snap_a['dps_norm'])}/s): {sign}{diff_pct:.1f}% DPS chuẩn hóa!"
            )
            a_by_sid = {r["skill_id"]: r for r in snap_a.get("skills") or []}
        else:
            self.lbl_compare.setVisible(False)

        rows = m["skills"][:20]
        self.tbl_skills.setRowCount(len(rows))
        for r_i, sk_r in enumerate(rows):
            sid = sk_r["skill_id"]
            sname = self._skill_names.get(sid, f"Skill #{sid}")
            vals = (
                sname,
                f"{sk_r['share_pct']:.0f}%",
                _fmt_num(sk_r["avg_nc"]) if sk_r["avg_nc"] > 0 else "—",
                _fmt_num(sk_r["avg_cr"]) if sk_r["avg_cr"] > 0 else "—",
                _fmt_num(sk_r["dps_norm"]),
            )
            tip_lines = [
                f"{sname} (ID #{sid})",
                f"Số nhát: {sk_r['hits']} ({sk_r['hps']:.2f} hit/s) · Crit: {sk_r['crit_pct']:.1f}%",
                f"Non-Crit TB: {sk_r['avg_nc']:,.0f} · Crit TB: {sk_r['avg_cr']:,.0f} ({sk_r['crit_mult']:.2f}x)",
                f"Tổng ST: {sk_r['total_dmg']:,} ({sk_r['share_pct']:.1f}%) · DPS@{int(cap)}%: {sk_r['dps_norm']:,.0f}/s",
            ]
            if sid in a_by_sid:
                ar = a_by_sid[sid]
                if ar["avg_nc"] > 0 and sk_r["avg_nc"] > 0:
                    d_nc = (sk_r["avg_nc"] - ar["avg_nc"]) * 100.0 / ar["avg_nc"]
                    tip_lines.append(f"So Mốc A · Non-Crit: {d_nc:+.1f}%")
                if ar["avg_cr"] > 0 and sk_r["avg_cr"] > 0:
                    d_cr = (sk_r["avg_cr"] - ar["avg_cr"]) * 100.0 / ar["avg_cr"]
                    tip_lines.append(f"So Mốc A · Crit: {d_cr:+.1f}%")
            tip_txt = "\n".join(tip_lines)

            for c_i, txt in enumerate(vals):
                it = QTableWidgetItem(txt)
                it.setToolTip(tip_txt)
                if c_i >= 1:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if c_i == 4:
                    it.setForeground(QColor("#3fb950"))
                elif c_i == 3:
                    it.setForeground(QColor("#f2cc60"))
                self.tbl_skills.setItem(r_i, c_i, it)
