from diag_logger import log_suppressed
import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    import winsound
except ImportError:
    winsound = None

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from group_grid_widget import GroupGridWidget
from packet_decoder import CharacterState

_BASE_DIR = Path(__file__).resolve().parent.parent


def _fmt_lt(v: float) -> str:
    iv = int(round(v))
    if iv <= 0:
        return "—"
    if iv >= 1_000_000:
        return f"{iv / 1_000_000:.2f}M"
    if iv >= 10_000:
        return f"{iv / 1_000:.1f}K"
    return f"{iv:,}"


def _eval_market_price(m: Optional[dict]) -> Tuple[int, str, str]:
    """
    Trả về (đơn_giá_thanh_khoản, nhãn_gợi_ý, mã_màu) từ dữ liệu Chợ 0x73:
    - Ưu tiên bid_price (bán ngay); nếu không có bid thì lấy min(avg_price, ask_price) tránh ảo giá.
    """
    if not m:
        return 0, "", ""
    bp = int(m.get("bid_price", 0) or 0)
    bq = int(m.get("bid_qty", 0) or 0)
    ap = int(m.get("ask_price", 0) or 0)
    aq = int(m.get("ask_qty", 0) or 0)
    avg = int(round(float(m.get("avg_price", 0) or 0)))

    if bp > 0 and bq > 0:
        unit = bp
    else:
        cands = [p for p in (avg, ap) if p > 0]
        unit = min(cands) if cands else 0

    tag, color = "", ""
    if aq == 0 and bq > 0:
        tag, color = "🔥 CHÁY HÀNG", "#ff7b72"
    elif bp > 0 and bq > 0 and (avg <= 0 or bp >= int(avg * 0.9)):
        tag, color = "⚡ XẢ NGAY", "#f2cc60"
    elif ap > 0 and bp > 0 and ap >= int(bp * 1.25):
        tag, color = "📈 NÊN TREO", "#58a6ff"
    return unit, tag, color


class OverviewWidget(QWidget):
    """
    Khung 📊 Tổng (toàn màn hình) gồm 2 tab:
    1. 👥 Trạng thái acc (realtime)
    2. 📦 Tổng Kho × 📈 Chợ (3 thẻ KPI, lọc 🔥 Xả Lời Ngay, định giá thanh khoản thật & ngăn 🏆 Nhật ký Nổ Hũ)
    """

    jump_to_slot_requested = Signal(int, int)  # group_idx, slot_idx
    market_scan_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._item_names: Dict[int, str] = self._load_item_names()
        self._warehouse_cache: Dict[str, List[dict]] = self._load_warehouse_cache()
        self._market_prices: Dict[int, dict] = {}
        self._market_updated_at: str = ""
        self._load_market_cache()
        self._jackpots: List[dict] = self._load_jackpot_history()
        self._jackpot_dedup: Dict[Tuple[str, str], float] = {}

        self._warehouse_dirty: bool = True
        self._inv_filter_mode: str = "all"  # all | unbound | sell_now
        self._last_refresh_ts: float = 0.0
        self._last_rows: list = []
        self._last_char_states: Dict[str, CharacterState] = {}

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(3000)
        self._save_timer.timeout.connect(self._save_warehouse_cache)

        self._jp_save_timer = QTimer(self)
        self._jp_save_timer.setSingleShot(True)
        self._jp_save_timer.setInterval(3000)
        self._jp_save_timer.timeout.connect(self._save_jackpot_history)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        self.tabs = QTabWidget()
        self.tabs.setStyleSheet(
            "QTabBar::tab { padding: 5px 12px; font-size: 12px; font-weight: bold; }"
        )

        self._build_accounts_tab()
        self._build_warehouse_tab()
        self.tabs.currentChanged.connect(self._on_tab_changed)

        layout.addWidget(self.tabs, 1)
        self._render_jackpot_list()

    @staticmethod
    def _load_item_names() -> Dict[int, str]:
        p = _BASE_DIR / "assets" / "wiki_items.json"
        if not p.exists():
            return {}
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            items = data.get("items", data) if isinstance(data, dict) else data
            return {int(x["id"]): str(x["n"]) for x in items if "id" in x and "n" in x}
        except Exception:
            return {}

    @staticmethod
    def _load_warehouse_cache() -> Dict[str, List[dict]]:
        p = _BASE_DIR / "memory" / "warehouse_cache.json"
        if not p.exists():
            return {}
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_warehouse_cache(self) -> None:
        p = _BASE_DIR / "memory" / "warehouse_cache.json"
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(self._warehouse_cache, ensure_ascii=False), encoding="utf-8")
        except Exception as _exc:
            log_suppressed('overview_widget._save_warehouse_cache', _exc)

    def _load_market_cache(self) -> None:
        p = _BASE_DIR / "memory" / "market_cache.json"
        if not p.exists():
            return
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            self._market_updated_at = str(data.get("updated_at", ""))
            raw_prices = data.get("prices", {})
            self._market_prices = {int(k): v for k, v in raw_prices.items() if str(k).isdigit()}
        except Exception as _exc:
            log_suppressed('overview_widget._load_market_cache', _exc)

    @staticmethod
    def _load_jackpot_history() -> List[dict]:
        p = _BASE_DIR / "memory" / "jackpot_history.json"
        if not p.exists():
            return []
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _save_jackpot_history(self) -> None:
        p = _BASE_DIR / "memory" / "jackpot_history.json"
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(self._jackpots[:200], ensure_ascii=False), encoding="utf-8")
        except Exception as _exc:
            log_suppressed('overview_widget._save_jackpot_history', _exc)

    @staticmethod
    def _table_style() -> str:
        return (
            "QTableWidget { background-color: #11161d; alternate-background-color: #161c24; "
            "color: #e6edf3; gridline-color: #2b323c; border: 1px solid #30363d; border-radius: 4px; }"
            "QHeaderView::section { background-color: #1e242d; color: #9ecbff; padding: 5px; "
            "border: 1px solid #30363d; font-weight: bold; }"
        )

    def _build_accounts_tab(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)

        header = QHBoxLayout()
        title = QLabel("📊 Bảng Tổng Nhân Vật (Realtime)")
        title.setStyleSheet("font-size: 13px; font-weight: bold; color: #9ecbff;")
        self.lbl_counts = QLabel("0 nhân vật đang hoạt động")
        self.lbl_counts.setStyleSheet("color: #8b949e; font-size: 12px;")
        header.addWidget(title)
        header.addWidget(self.lbl_counts)
        header.addStretch()
        lay.addLayout(header)

        self.table = QTableWidget(0, 11)
        self.table.setHorizontalHeaderLabels(
            [
                "Nhóm",
                "Tên nhân vật",
                "Trạng thái",
                "Cảnh giới",
                "Linh thạch",
                "Bản đồ · Khu",
                "Tự đánh (H)",
                "Theo ĐT",
                "HP / MP",
                "Ô túi",
                "Thao tác",
            ]
        )
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for c in (0, 9, 10):
            self.table.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setStyleSheet(self._table_style())
        lay.addWidget(self.table, 1)

        self.tabs.addTab(page, "👥 Trạng thái acc")

    def _build_warehouse_tab(self) -> None:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)

        # 1. Hàng KPI 3 thẻ số liệu (F-Pattern: liếc 1 giây thấy ngay tài sản & nổ hũ)
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)

        self.lbl_kpi_total = QLabel("💰 Tài sản bán được: — LT")
        self.lbl_kpi_total.setStyleSheet(
            "background-color: #13221a; color: #7ee787; border: 1px solid #2ea043; "
            "border-radius: 5px; padding: 5px 10px; font-weight: bold; font-size: 12px;"
        )

        self.lbl_kpi_instant = QLabel("⚡ Xả ngay thu về: — LT")
        self.lbl_kpi_instant.setStyleSheet(
            "background-color: #261f10; color: #f2cc60; border: 1px solid #9e6a03; "
            "border-radius: 5px; padding: 5px 10px; font-weight: bold; font-size: 12px;"
        )

        self.btn_kpi_jackpot = QPushButton("🏆 Nổ hũ hôm nay: 0 món ▾")
        self.btn_kpi_jackpot.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_kpi_jackpot.setToolTip("Bấm để mở / thu gọn ngăn Nhật ký Nổ Hũ bên dưới")
        self.btn_kpi_jackpot.setStyleSheet(
            "QPushButton { background-color: #21162c; color: #d2a8ff; border: 1px solid #8957e5; "
            "border-radius: 5px; padding: 5px 10px; font-weight: bold; font-size: 12px; }"
            "QPushButton:hover { background-color: #2d1e3d; }"
        )
        self.btn_kpi_jackpot.clicked.connect(self._toggle_jackpot_panel)

        kpi_row.addWidget(self.lbl_kpi_total, 1)
        kpi_row.addWidget(self.lbl_kpi_instant, 1)
        kpi_row.addWidget(self.btn_kpi_jackpot, 1)
        lay.addLayout(kpi_row)

        # 2. Hàng tìm kiếm + 3 pill lọc + nút Quét Chợ tại chỗ
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.ed_inv_search = QLineEdit()
        self.ed_inv_search.setPlaceholderText("🔍 Tìm tên vật phẩm xuyên tất cả tài khoản (VD: Cổ Thành Âm Ngọc, Thanh Linh Thảo)...")
        self.ed_inv_search.textChanged.connect(self._render_warehouse)
        bar.addWidget(self.ed_inv_search, 1)

        self._inv_filter_grp = QButtonGroup(self)
        self._inv_filter_grp.setExclusive(True)
        for idx, (mode, txt) in enumerate(
            (("all", "Tất cả"), ("unbound", "🔓 Không khóa"), ("sell_now", "🔥 Xả Lời Ngay"))
        ):
            btn = QPushButton(txt)
            btn.setCheckable(True)
            btn.setChecked(mode == "all")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, m=mode: self._set_inv_filter(m))
            self._inv_filter_grp.addButton(btn, idx)
            bar.addWidget(btn)

        btn_scan_mkt = QPushButton("🔄 Quét Chợ")
        btn_scan_mkt.setObjectName("PrimaryBtn")
        btn_scan_mkt.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_scan_mkt.setToolTip("Cập nhật bảng giá Chợ mới nhất để định giá chính xác Tổng Kho")
        btn_scan_mkt.clicked.connect(self.market_scan_requested.emit)
        bar.addWidget(btn_scan_mkt)
        lay.addLayout(bar)

        self.lbl_inv_summary = QLabel("Chưa có dữ liệu túi đồ (tự cập nhật khi nhân vật vào map)")
        self.lbl_inv_summary.setStyleSheet("color: #8b949e; font-size: 11px;")
        lay.addWidget(self.lbl_inv_summary)

        # 3. Bảng Tổng Kho 6 cột cố định (không ResizeToContents -> mượt < 10ms!)
        self.inv_table = QTableWidget(0, 6)
        self.inv_table.setHorizontalHeaderLabels(
            ["Tên vật phẩm", "Tổng / Bán", "Giá Chợ", "Tổng GT (LT)", "Gợi ý", "Phân bổ theo tài khoản"]
        )
        self.inv_table.setAlternatingRowColors(True)
        self.inv_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.inv_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.inv_table.verticalHeader().setVisible(False)
        self.inv_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        for col, width in ((1, 85), (2, 78), (3, 95), (4, 102)):
            self.inv_table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.inv_table.setColumnWidth(col, width)
        self.inv_table.setColumnWidth(0, 210)
        self.inv_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.inv_table.setStyleSheet(self._table_style())
        lay.addWidget(self.inv_table, 1)

        # 4. Ngăn gập gọn 🏆 Nhật ký Nổ Hũ ở đáy tab Tổng Kho
        self.jackpot_frame = QFrame()
        self.jackpot_frame.setStyleSheet(
            "QFrame { background-color: #131822; border: 1px solid #30363d; border-radius: 5px; }"
        )
        jp_lay = QVBoxLayout(self.jackpot_frame)
        jp_lay.setContentsMargins(6, 4, 6, 4)
        jp_lay.setSpacing(3)

        jp_hdr = QHBoxLayout()
        jp_hdr.setSpacing(8)
        lbl_jp = QLabel("🏆 Nhật ký Nổ Hũ (Nguyên liệu đột phá & Đồ cực phẩm)")
        lbl_jp.setStyleSheet("color: #f2cc60; font-weight: bold; font-size: 11px; border: none;")
        self.chk_jp_sound = QCheckBox("🔊 Ting")
        self.chk_jp_sound.setChecked(True)
        self.chk_jp_sound.setStyleSheet("font-size: 11px; border: none;")
        self.chk_jp_fragments = QCheckBox("+ Mảnh")
        self.chk_jp_fragments.setChecked(False)
        self.chk_jp_fragments.setToolTip("Bật nếu muốn báo thêm cả Mảnh đột phá & Linh Dược Bách Niên")
        self.chk_jp_fragments.setStyleSheet("font-size: 11px; border: none;")
        btn_jp_clear = QPushButton("🗑 Xóa")
        btn_jp_clear.setFixedHeight(20)
        btn_jp_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_jp_clear.clicked.connect(self._clear_jackpots)

        jp_hdr.addWidget(lbl_jp)
        jp_hdr.addStretch()
        jp_hdr.addWidget(self.chk_jp_sound)
        jp_hdr.addWidget(self.chk_jp_fragments)
        jp_hdr.addWidget(btn_jp_clear)
        jp_lay.addLayout(jp_hdr)

        self.jp_list = QListWidget()
        self.jp_list.setMaximumHeight(92)
        self.jp_list.setStyleSheet(
            "QListWidget { background-color: #0d1117; color: #e6edf3; border: 1px solid #263040; font-size: 11px; }"
        )
        jp_lay.addWidget(self.jp_list)
        lay.addWidget(self.jackpot_frame)

        self.tabs.addTab(page, "📦 Tổng Kho")

    def _toggle_jackpot_panel(self) -> None:
        self.jackpot_frame.setVisible(not self.jackpot_frame.isVisible())

    def _set_inv_filter(self, mode: str) -> None:
        self._inv_filter_mode = mode
        self._render_warehouse()

    def _clear_jackpots(self) -> None:
        self._jackpots.clear()
        self._render_jackpot_list()
        self._save_jackpot_history()

    def update_market_prices(self, price_map: Dict[int, dict], updated_at: str) -> None:
        """Nhận bảng giá Chợ mới nhất từ MarketScannerModule để định giá Tổng Kho & Toast Nổ Hũ."""
        # Chuẩn hóa key về int vì Qt Signal(dict, str) tự chuyển dict key int -> str
        self._market_prices = {
            int(k): v for k, v in (price_map or {}).items() if str(k).isdigit() and isinstance(v, dict)
        }
        self._market_updated_at = updated_at
        self._warehouse_dirty = True
        if self.tabs.currentIndex() == 1:
            self._render_warehouse()

    JACKPOT_MIN_BID_PRICE = 30_000  # Chỉ báo Nổ Hũ khi giá cầu mua trên Chợ >= 30.000 linh thạch

    def record_jackpot(self, slot_name: str, drop: dict) -> Optional[dict]:
        """
        Ghi nhận 1 lần Nổ Hũ từ gói 0x51 -> liên kết trực tiếp giá cầu mua Chợ (>= 30.000 LT) để loại sạch đồ rác!
        """
        tier = str(drop.get("tier", "S"))
        if tier == "A" and not self.chk_jp_fragments.isChecked():
            return None

        name = str(drop.get("name", "")).strip()
        qty = int(drop.get("qty", 1) or 1)
        iid = int(drop.get("item_id", 0) or 0)

        mkt = self._market_prices.get(iid)
        bid_p = int((mkt or {}).get("bid_price", 0) or 0)
        avg_p = int((mkt or {}).get("avg_price", 0) or 0)
        ref_unit = bid_p if bid_p > 0 else avg_p
        est_val = ref_unit * qty
        # Lọc cứng theo giá cầu mua Chợ: chỉ báo những món có giá trị >= 30.000 linh thạch
        if est_val < self.JACKPOT_MIN_BID_PRICE:
            return None

        now = time.monotonic()
        dkey = (slot_name, name.lower())
        if now - self._jackpot_dedup.get(dkey, 0.0) < 2.0:
            return None
        self._jackpot_dedup[dkey] = now

        _u, tag, _ = _eval_market_price(mkt)
        today = datetime.now().strftime("%Y-%m-%d")
        ts = datetime.now().strftime("%H:%M:%S")

        entry = {
            "date": today,
            "time": ts,
            "char": slot_name,
            "item_id": iid,
            "name": name,
            "qty": qty,
            "tier": tier,
            "est_val": est_val,
            "tag": tag,
        }
        self._jackpots.insert(0, entry)
        if len(self._jackpots) > 200:
            del self._jackpots[200:]
        self._render_jackpot_list()
        if not self._jp_save_timer.isActive():
            self._jp_save_timer.start()

        if self.chk_jp_sound.isChecked():
            try:
                from modules.boss_radar import play_sfx_profile
                play_sfx_profile("loot_glisten")
            except Exception as _exc:
                log_suppressed('overview_widget.record_jackpot', _exc)

        price_part = f" · ~{_fmt_lt(est_val)} LT" if est_val > 0 else ""
        tag_part = f" ({tag})" if tag else ""
        is_purple = any(k in name.lower() for k in ("đạo văn", "thiên niên", "truyền kỳ", "tiên cốt"))
        accent = "#bc8cff" if is_purple else "#f2cc60"
        return {
            "title": f"✨ NỔ HŨ · [{slot_name}]",
            "body": f"+{qty} {name}{price_part}{tag_part}",
            "accent_color": accent,
        }

    def _render_jackpot_list(self) -> None:
        today = datetime.now().strftime("%Y-%m-%d")
        today_cnt = 0
        today_val = 0
        for e in self._jackpots:
            if e.get("date") == today:
                today_cnt += 1
                today_val += int(e.get("est_val", 0) or 0)
        val_txt = f" (~{_fmt_lt(today_val)} LT)" if today_val > 0 else ""
        self.btn_kpi_jackpot.setText(f"🏆 Nổ hũ hôm nay: {today_cnt} món{val_txt} ▾")

        self.jp_list.clear()
        for e in self._jackpots[:40]:
            val_s = f" · ~{_fmt_lt(e.get('est_val', 0))} LT" if e.get("est_val", 0) > 0 else ""
            tag_s = f" [{e['tag']}]" if e.get("tag") else ""
            it = QListWidgetItem(f"[{e.get('time', '')}] [{e.get('char', '')}] +{e.get('qty', 1)} {e.get('name', '')}{val_s}{tag_s}")
            it.setForeground(QColor("#f2cc60") if e.get("tier") == "S" else QColor("#9ecbff"))
            self.jp_list.addItem(it)

    def sync_inventory_cache(
        self,
        char_states: Dict[str, CharacterState],
        groups: Optional[List[GroupGridWidget]] = None,
    ) -> None:
        """Cập nhật cache Tổng Kho từ túi chính (0x44, riêng từng nhân vật) và kho phụ dùng chung tài khoản (0xce/0xcf, slot=-1)."""
        slot_to_account: Dict[str, str] = {}
        if groups:
            for g_idx, gw in enumerate(groups):
                for s_idx, sl in enumerate(gw.slots):
                    sk = f"G{g_idx + 1}S{s_idx + 1}"
                    uname = str(getattr(sl, "username", "") or "").strip().lower()
                    slot_to_account[sk] = f"user:{uname}" if uname else f"slot:{sk}"

        changed = False
        for sk, ch in char_states.items():
            if ch and ch.name and (ch.inventory or ch.specialty_inventory):
                acc_key = slot_to_account.get(sk, "")
                combined = [it for it in ch.inventory if int(it.get("slot", 0)) >= 0]
                if ch.specialty_inventory:
                    main_ids = {int(it["item_id"]) for it in combined}
                    dedup_sh: Dict[tuple, int] = {}
                    for sit in ch.specialty_inventory:
                        iid = int(sit["item_id"])
                        qty = int(sit["qty"])
                        bnd = bool(sit.get("bound", False))
                        if iid > 0 and qty > 0 and iid not in main_ids:
                            k = (iid, bnd)
                            if qty > dedup_sh.get(k, 0):
                                dedup_sh[k] = qty
                    for (iid, bnd), qty in sorted(dedup_sh.items()):
                        entry = {"item_id": iid, "qty": qty, "slot": -1, "bound": bnd, "shared": True}
                        if acc_key:
                            entry["account"] = acc_key
                        combined.append(entry)
                if self._warehouse_cache.get(ch.name) != combined:
                    self._warehouse_cache[ch.name] = combined
                    changed = True
                # Nếu nhân vật khác trong cùng tài khoản (đổi nhân vật) đang giữ bản sao kho chung cũ -> giữ lại túi riêng, gỡ bản sao kho chung cũ!
                if acc_key and ch.specialty_inventory:
                    for other_name, other_inv in list(self._warehouse_cache.items()):
                        if other_name == ch.name:
                            continue
                        if any(it.get("account") == acc_key and (int(it.get("slot", 0)) == -1 or it.get("shared")) for it in other_inv):
                            cleaned = [it for it in other_inv if not (int(it.get("slot", 0)) == -1 or it.get("shared"))]
                            if cleaned != other_inv:
                                self._warehouse_cache[other_name] = cleaned
                                changed = True
        if changed:
            self._warehouse_dirty = True
            if not self._save_timer.isActive():
                self._save_timer.start()

    def _on_tab_changed(self, idx: int) -> None:
        if idx == 1 and self._warehouse_dirty:
            self._render_warehouse()

    def refresh(
        self,
        groups: List[GroupGridWidget],
        char_states: Dict[str, CharacterState],
        auto_helper=None,
        force: bool = False,
    ) -> None:
        self._last_char_states = char_states
        self.sync_inventory_cache(char_states, groups=groups)

        now = time.monotonic()
        if not force and (now - self._last_refresh_ts) < 1.0:
            return
        self._last_refresh_ts = now

        rows = []
        for g_idx, gw in enumerate(groups):
            for s_idx, slot in enumerate(gw.slots):
                slot_key = f"G{g_idx + 1}S{s_idx + 1}"
                ch = char_states.get(slot_key)
                if slot.is_open or (ch is not None and ch.name):
                    rows.append((g_idx, s_idx, slot_key, slot, ch))
        self._last_rows = rows

        cur_tab = self.tabs.currentIndex()
        if cur_tab == 0:
            self._render_accounts(rows, auto_helper)
        elif cur_tab == 1:
            if self._warehouse_dirty:
                self._render_warehouse()

    def _render_accounts(self, rows, auto_helper=None) -> None:
        self.lbl_counts.setText(f"{len(rows)} nhân vật đang hoạt động")
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setRowCount(len(rows))
            leader_key = auto_helper.get_leader_slot_key() if auto_helper is not None else ""

            for r, (g_idx, s_idx, slot_key, slot, ch) in enumerate(rows):
                name = ch.name if (ch and ch.name) else slot.display_name
                realm = ch.realm if (ch and ch.tier > 0) else "—"
                stones = f"{ch.spirit_stones:,}" if (ch and ch.name) else "—"

                if ch and ch.map_id >= 0:
                    loc = f"{ch.map_name}" + (f" · Khu {ch.channel}" if ch.channel > 0 else "")
                else:
                    loc = "—"

                auto_text = "🟢 Đang bật" if (ch and ch.auto_combat) else "⚪ Tắt"
                if slot_key == leader_key:
                    follow_text = "👑 Đội trưởng"
                elif auto_helper is not None and auto_helper.is_following(slot_key):
                    follow_text = "🏃 Đang theo"
                else:
                    follow_text = "⚪ Tắt"
                hp_mp = f"{ch.hp} / {ch.mp}" if (ch and (ch.hp > 0 or ch.mp > 0)) else "—"
                bag_txt = f"{ch.bag_used} ô" if (ch and ch.bag_used > 0) else "—"
                if ch and ch.thien_duyen >= 0:
                    bag_txt = f"{bag_txt} · 🍀{ch.thien_duyen}/300" if bag_txt != "—" else f"🍀{ch.thien_duyen}/300"
                status_map = {"running": "🟢 Đang chạy", "loading": "🟡 Đang tải", "error": "🔴 Lỗi", "idle": "⚪ Đóng"}
                status_text = status_map.get(slot.state, slot.state)

                values = [
                    f"Nhóm {g_idx + 1}",
                    name,
                    status_text,
                    realm,
                    stones,
                    loc,
                    auto_text,
                    follow_text,
                    hp_mp,
                    bag_txt,
                ]
                for c, val in enumerate(values):
                    item = QTableWidgetItem(val)
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self.table.setItem(r, c, item)

                btn_go = QPushButton("Xem 1")
                btn_go.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_go.clicked.connect(
                    lambda _=False, g=g_idx, s=s_idx: self.jump_to_slot_requested.emit(g, s)
                )
                self.table.setCellWidget(r, 10, btn_go)
        finally:
            self.table.setUpdatesEnabled(True)

    def _render_warehouse(self) -> None:
        q = self.ed_inv_search.text().strip().lower()
        mode = self._inv_filter_mode

        agg: Dict[int, dict] = {}

        def _add_item(iid: int, qty: int, bound: bool, owner_label: str) -> None:
            rec = agg.setdefault(
                iid,
                {
                    "name": self._item_names.get(iid, f"Item #{iid}"),
                    "total": 0,
                    "unbound": 0,
                    "by_char": {},
                },
            )
            rec["total"] += qty
            if not bound:
                rec["unbound"] += qty
            rec["by_char"][owner_label] = rec["by_char"].get(owner_label, 0) + qty

        # 1. Cộng túi chính (slot >= 0) riêng của từng nhân vật & tách kho đặc biệt dùng chung (slot == -1 / shared)
        shared_by_char: Dict[str, Dict[tuple, int]] = {}
        acc_by_char: Dict[str, str] = {}
        active_names = {ch.name for ch in self._last_char_states.values() if ch and ch.name}

        for char_name, inv in self._warehouse_cache.items():
            sh_map: Dict[tuple, int] = {}
            acc_tag = ""
            for it in inv:
                iid = int(it["item_id"])
                qty = int(it["qty"])
                if iid <= 0 or qty <= 0:
                    continue
                bound = bool(it.get("bound", False))
                is_shared = (int(it.get("slot", 0)) == -1) or bool(it.get("shared", False))
                if is_shared:
                    if not acc_tag and it.get("account"):
                        acc_tag = str(it["account"])
                    k = (iid, bound)
                    if qty > sh_map.get(k, 0):
                        sh_map[k] = qty
                else:
                    _add_item(iid, qty, bound, char_name)
            if sh_map:
                shared_by_char[char_name] = sh_map
                if acc_tag:
                    acc_by_char[char_name] = acc_tag

        # 2. Gom nhóm kho đặc biệt dùng chung theo cùng tài khoản (theo tag account hoặc trùng >= 50% cặp (item_id, qty))
        # -> mỗi tài khoản CHỈ cộng kho dùng chung ĐÚNG 1 LẦN (chống dupe hoàn toàn khi đổi nhân vật!)
        sh_names = list(shared_by_char.keys())
        parent = {n: n for n in sh_names}

        def _find(x: str) -> str:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        def _union(a: str, b: str) -> None:
            ra, rb = _find(a), _find(b)
            if ra != rb:
                parent[rb] = ra

        for i in range(len(sh_names)):
            for j in range(i + 1, len(sh_names)):
                na, nb = sh_names[i], sh_names[j]
                aa, ab = acc_by_char.get(na, ""), acc_by_char.get(nb, "")
                if aa and ab and aa == ab:
                    _union(na, nb)
                    continue
                va, vb = shared_by_char[na], shared_by_char[nb]
                min_len = min(len(va), len(vb))
                if min_len >= 5:
                    exact = sum(1 for k, qv in va.items() if vb.get(k) == qv)
                    if exact / min_len >= 0.50:
                        _union(na, nb)

        clusters: Dict[str, List[str]] = {}
        for n in sh_names:
            clusters.setdefault(_find(n), []).append(n)

        for members in clusters.values():
            # Ưu tiên nhân vật đang online (có dữ liệu mới nhất), sau đó tới bản có nhiều mục kho nhất
            rep = max(members, key=lambda n: (1 if n in active_names else 0, len(shared_by_char[n])))
            lbl = f"Kho chung ({rep})" if len(members) > 1 else rep
            for (iid, bound), qty in shared_by_char[rep].items():
                _add_item(iid, qty, bound, lbl)

        total_sellable_val = 0
        total_instant_cash = 0
        rows = []

        for iid, rec in agg.items():
            m = self._market_prices.get(iid)
            unit_price, tag, tag_color = _eval_market_price(m)
            unbound = rec["unbound"]
            est_val = unbound * unit_price
            bp = int(m.get("bid_price", 0) or 0) if m else 0
            bq = int(m.get("bid_qty", 0) or 0) if m else 0
            instant_val = min(unbound, bq) * bp if (unbound > 0 and bp > 0 and bq > 0) else 0

            total_sellable_val += est_val
            total_instant_cash += instant_val

            if mode == "unbound" and unbound <= 0:
                continue
            if mode == "sell_now" and not (unbound > 0 and bp > 0 and bq > 0):
                continue
            if q and (q not in rec["name"].lower() and q not in str(iid)):
                continue

            rec["unit_price"] = unit_price
            rec["est_val"] = est_val
            rec["instant_val"] = instant_val
            rec["tag"] = tag
            rec["tag_color"] = tag_color
            rows.append((iid, rec))

        if mode == "sell_now":
            rows.sort(key=lambda x: (1 if x[1]["tag"] == "🔥 CHÁY HÀNG" else 0, x[1]["instant_val"], x[1]["est_val"]), reverse=True)
        else:
            rows.sort(key=lambda x: (x[1]["est_val"], x[1]["total"], x[1]["name"]), reverse=True)

        self.lbl_kpi_total.setText(f"💰 Tài sản bán được: {_fmt_lt(total_sellable_val)} LT")
        self.lbl_kpi_instant.setText(f"⚡ Xả ngay thu về: {_fmt_lt(total_instant_cash)} LT")
        mkt_note = f" · Giá Chợ: {self._market_updated_at}" if self._market_updated_at else " · Chưa quét Chợ (bấm 🔄 Quét Chợ)"
        self.lbl_inv_summary.setText(
            f"📦 {len(rows)} loại vật phẩm trên {len(self._warehouse_cache)} tài khoản{mkt_note}"
        )

        self._warehouse_dirty = False
        self.inv_table.setUpdatesEnabled(False)
        try:
            self.inv_table.setRowCount(len(rows))
            bold = QFont()
            bold.setBold(True)
            for r, (_iid, rec) in enumerate(rows):
                c0 = QTableWidgetItem(rec["name"])
                c0.setFont(bold)

                qty_txt = f"{rec['total']:,} / {rec['unbound']:,}" if rec["unbound"] > 0 else f"{rec['total']:,} (Khóa)"
                c1 = QTableWidgetItem(qty_txt)
                c1.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                c1.setForeground(QColor("#7ee787") if rec["unbound"] > 0 else QColor("#8b949e"))

                c2 = QTableWidgetItem(_fmt_lt(rec["unit_price"]))
                c2.setTextAlignment(Qt.AlignmentFlag.AlignCenter)

                val_show = rec["instant_val"] if mode == "sell_now" else rec["est_val"]
                c3 = QTableWidgetItem(_fmt_lt(val_show))
                c3.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if val_show > 0:
                    c3.setForeground(QColor("#f2cc60"))
                    c3.setFont(bold)

                c4 = QTableWidgetItem(rec["tag"])
                c4.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if rec["tag_color"]:
                    c4.setForeground(QColor(rec["tag_color"]))
                    c4.setFont(bold)

                dist = " · ".join(
                    f"{cn}: {cnt:,}" for cn, cnt in sorted(rec["by_char"].items(), key=lambda kv: kv[1], reverse=True)
                )
                c5 = QTableWidgetItem(dist)

                self.inv_table.setItem(r, 0, c0)
                self.inv_table.setItem(r, 1, c1)
                self.inv_table.setItem(r, 2, c2)
                self.inv_table.setItem(r, 3, c3)
                self.inv_table.setItem(r, 4, c4)
                self.inv_table.setItem(r, 5, c5)
        finally:
            self.inv_table.setUpdatesEnabled(True)
