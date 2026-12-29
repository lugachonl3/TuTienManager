from diag_logger import log_suppressed
import json
import math
import random
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QCompleter,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app_context import AppContext
from feature_verifier import get_verifier
from gear_filter_dialog import GearFilterDialog
from gear_filter_engine import (
    _TENTH_SCALE_IDS,
    evaluate_all_rules,
    load_gear_filters,
    parse_full_gear,
    render_gear_card_html,
    save_gear_filters,
)
from modules.base_module import BaseModule
from packet_decoder import encode_zigzag_varint


# 9 hạng mục quét Icon trên thảm Sạp từ xa (RECV 0x9B 0x00, bỏ qua 100% trang bị thường ef_gear_*)
_BAZAAR_ICON_CATEGORIES: Tuple[Tuple[str, str, str], ...] = (
    ("red_rune", "🔴 Linh Văn Đỏ", "#ff7b72"),
    ("red_gear", "🔥 Đồ Đỏ / TK", "#ff6b6b"),
    ("beast_egg", "🥚 Trứng / Thú", "#f2cc60"),
    ("essence_top", "💎 Tinh Hoa Th.", "#79c0ff"),
    ("rune_top", "💠 Ấn Thượng", "#d2a8ff"),
    ("craft_rare", "✨ Đá / Uyên", "#56d364"),
    ("tien_khu", "📜 Đạo Văn TK", "#ffa657"),
    ("na_boss_mat", "🐉 NL Nguyên Anh", "#a5d6ff"),
    ("treasure_herb", "🔮 Pháp Bảo/Thảo", "#e3b341"),
)
_BAZAAR_ICON_CAT_META: Dict[str, Tuple[str, str]] = {k: (lbl, col) for k, lbl, col in _BAZAAR_ICON_CATEGORIES}

_CRAFT_RARE_TOKENS = (
    "gc_omen_",
    "gc_stone_",
    "uyen_tinh",
    "tay_uyen_lo",
    "tao_hoa_thach",
    "dinh_uyen_sa",
    "tay_luyen_thach",
    "gc_core_",
    "sat_uyen_phu",
)
_NA_BOSS_MAT_TOKENS = (
    "na_boss_",
    "na_chau_",
    "na_linh_dan",
    "cuong_phong_vu",
    "than_cot_tuy",
    "hu_hoa_tinh",
    "quy_khu_tran_chau",
    "van_yeu_linh_moc",
    "tinh_ha_sa",
    "nguyen_khi_thach",
    "thuan_tinh_hoa",
    "hac_trach_giao_chau",
    "kim_hoan_xa_dam",
    "son_tieu_hon_cot",
    "phong_linh_tinh",
    "co_thanh_am_ngoc",
)


def _classify_bazaar_icon(icon_path: str) -> Optional[str]:
    """Phân loại icon trên thảm sạp (RECV 0x9B 0x00) thành 1 trong 9 hạng mục, bỏ qua 100% ef_gear_* & Linh Văn thường (ef_lv_* không có _do_)."""
    nm = str(icon_path or "").strip().lower().rsplit("/", 1)[-1]
    if not nm or nm.startswith("ef_gear_"):
        return None
    if nm.startswith("ef_lv_do_") or "hop_linh_van_do" in nm or "linh_van_do" in nm:
        return "red_rune"
    if nm.startswith("ef_lv_"):
        # Linh Văn thường (vd ef_lv_hut_huyet, ef_lv_no_sau, ef_lv_chi_mang...) -> tuyệt đối KHÔNG nhầm thành Linh Văn Đỏ!
        return None
    if nm.startswith("ef_item_do_"):
        return "red_gear"
    if nm.startswith("ef_egg_") or "thu_dan_" in nm or "trung_" in nm:
        return "beast_egg"
    if "gc_essence_" in nm and nm.endswith("_thuong"):
        return "essence_top"
    if "gc_rune_" in nm and nm.endswith("_thuong"):
        return "rune_top"
    if any(tok in nm for tok in _CRAFT_RARE_TOKENS):
        return "craft_rare"
    if nm.startswith("ef_tk_"):
        return "tien_khu"
    if any(tok in nm for tok in _NA_BOSS_MAT_TOKENS):
        return "na_boss_mat"
    if (
        nm.startswith("ef_item_tc_")
        or "uyen_chu_nhan" in nm
        or "uyen_hach_lenh" in nm
        or (nm.startswith("ef_herb_") and (nm.endswith("_bn") or nm.endswith("_tn")))
    ):
        return "treasure_herb"
    return None


def _pretty_icon_name(icon_path: str) -> str:
    """Chuyển tên file icon (vd Icons/ef_item_do_nghich_menh_lien) thành tên dễ đọc."""
    nm = str(icon_path or "").strip().rsplit("/", 1)[-1]
    for pref in (
        "ef_item_do_",
        "ef_item_gc_essence_",
        "ef_item_gc_rune_",
        "ef_item_gc_omen_",
        "ef_item_gc_stone_",
        "ef_item_tc_",
        "ef_item_",
        "ef_egg_",
        "ef_lv_do_",
        "ef_lv_",
        "ef_tk_",
        "ef_herb_",
    ):
        if nm.startswith(pref):
            nm = nm[len(pref) :]
            break
    return " ".join(w.capitalize() for w in nm.split("_") if w) or icon_path


def _fmt_price(v: int) -> str:
    if v <= 0:
        return "—"
    if v >= 1_000_000:
        return f"{v / 1_000_000:.2f}M"
    if v >= 1_000:
        return f"{v / 1_000:.1f}K"
    return str(v)


class _SmoothHitsList(QListWidget):
    """QListWidget cuộn siêu mượt theo pixel (~1.2 dòng mỗi nấc lăn chuột) + hỗ trợ hover Rich-Text Tooltip thẻ trang bị."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(14)

    def wheelEvent(self, event: QWheelEvent) -> None:
        dy = event.angleDelta().y()
        if dy != 0:
            sb = self.verticalScrollBar()
            step = max(16, int(abs(dy) * 0.25))
            sb.setValue(sb.value() - (step if dy > 0 else -step))
            event.accept()
            return
        super().wheelEvent(event)


# Tọa độ lưới 4 hàng × 5 cột của 20 sạp bày hàng tại Tứ Hải Phường Thị (map_id = 82), đo thực tế từ SEND 0x09 + 15 f8 07
_BAZAAR_STALL_XY: Dict[int, Tuple[int, int]] = {
    row * 5 + col: (x_c, y_r)
    for row, y_r in enumerate((1850, 2500, 3120, 3650))
    for col, x_c in enumerate((720, 1500, 2270, 3510, 4450))
}


def _bazaar_direction(px: float, py: float, sx: float, sy: float) -> str:
    """Tính phương hướng 8 chiều (Bắc/Đông Bắc/Đông/...) của sạp (sx, sy) so với vị trí nhân vật (px, py)."""
    dx = sx - px
    dy = sy - py
    dist = math.hypot(dx, dy)
    if dist < 240.0:
        return "ngay cạnh bạn"
    # Hệ tọa độ game: +X là Đông, -X là Tây, -Y là Bắc, +Y là Nam
    ang = math.degrees(math.atan2(dy, dx))
    if -22.5 <= ang < 22.5:
        return "hướng Đông"
    if 22.5 <= ang < 67.5:
        return "hướng Đông Nam"
    if 67.5 <= ang < 112.5:
        return "hướng Nam"
    if 112.5 <= ang < 157.5:
        return "hướng Tây Nam"
    if ang >= 157.5 or ang < -157.5:
        return "hướng Tây"
    if -157.5 <= ang < -112.5:
        return "hướng Tây Bắc"
    if -112.5 <= ang < -67.5:
        return "hướng Bắc"
    return "hướng Đông Bắc"


class MarketScannerModule(BaseModule):
    """
    Module 📈 Quét Chợ (1 gói SEND 0x1a 04 00 00 -> RECV 0x73 04 trả toàn bộ ~229 món):
    - 🔥 Cầu mua cao / Cháy hàng (sắp theo tổng vốn đặt mua, nổi bật đỏ món treo bán = 0).
    - 💰 Chênh lệch lớn (Spread % giữa treo bán & đặt mua để lướt sóng).
    - ⚡ Bán chạy nhất (Top Volume thanh khoản cao).
    """

    module_id = "market_scanner"
    title = "📈 Chợ"

    market_updated = Signal(dict, str)  # {item_id: {bid_price, bid_qty, ask_price, ask_qty, avg_price, vol}}, ts
    market_alert_triggered = Signal(str, str, str, str, int)  # (tag_key, short_label, toast_title, detail, count_inc)

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(context, parent)
        self.cfg: Dict[str, Any] = self.context.get_module_config(
            self.module_id,
            {
                "watch_enabled": False,
                "watchlist": [],
                "watch_red_runes": False,
                "watch_talismans": False,
                "watch_essences": False,
                "auto_buy_enabled": False,
                "auto_buy_slot": "",
                "auto_buy_keep_lt": 0,
                "bazaar_min_hdb_price": 200000,
                "bazaar_min_disc_pct": 25,
                "bazaar_icon_scan_enabled": True,
                "bazaar_icon_cats": ["red_rune", "red_gear", "beast_egg"],
            },
        )
        self._item_names: Dict[int, str] = self._load_item_names()
        self._name_to_id: Dict[str, int] = {v.lower(): k for k, v in self._item_names.items()}
        self._items: List[dict] = []
        self._price_by_id: Dict[int, int] = {}  # item_id -> giá tham chiếu (LT) từ Chợ (loại trừ trang bị 20000..29999)
        self._load_cached_market_prices()
        self._last_hist_save_ts: float = 0.0
        self._prev_ask_state: Dict[int, tuple] = {}  # item_id -> (ask_qty, ask_price)
        self._seen_stall_lids: Set[int] = set()
        self._bought_lids: Set[int] = set()
        self._autobuy_miss_seen: Set[Tuple[int, str]] = set()  # (lid, reason) chống lặp lịch sử bỏ lỡ
        self._pending_buy: Dict[str, List[dict]] = {}  # slot_key -> FIFO list[{lid, iid, name, price, ts}]
        self._slot_lt: Dict[str, int] = {}  # slot_key -> spirit_stones
        self._last_0x73_ids: Set[int] = set()
        self._last_gfilter_toast_ts: float = 0.0
        # Quét Chợ Trời (Tứ Hải Phường Thị, map 82, RECV 0x9B / SEND 15 f8 07)
        # Hỗ trợ cả 2 chế độ: Cách A (tự đi 1 vòng chữ Z quét sạch 20 sạp) & Cách B (tự đọc ngầm khi bạn đi ngang gần sạp)
        self._bazaar_stalls: Dict[int, dict] = {}
        self._bazaar_alerted: Set[Tuple[int, int, int]] = set()  # (stall_id, lid, price)
        self._bazaar_scanned_ts: Dict[int, float] = {}  # stall_id -> monotonic ts đã quét xong
        self._bazaar_fail_ts: Dict[int, float] = {}  # stall_id -> monotonic ts bị server báo 'Lại gần sạp hơn'
        self._bazaar_pending_close: Dict[str, Tuple[int, float]] = {}  # slot_key -> (sid, expire_ts)
        self._bazaar_player_pos: Dict[str, Tuple[float, float]] = {}  # slot_key -> (px, py)
        self._bazaar_player_map: Dict[str, int] = {}  # slot_key -> map_id
        self._bazaar_last_passive_ts: Dict[str, float] = {}
        self._bazaar_hdb_refreshed_ts: float = 0.0
        self._bazaar_walk_active: bool = False
        self._bazaar_scan_slot_key: str = ""
        self._bazaar_scan_queue: List[int] = []
        self._bazaar_scan_slot: Any = None
        self._bazaar_walk_cur_sid: Optional[int] = None
        self._bazaar_walk_start_ts: float = 0.0
        self._bazaar_walk_open_sent_ts: float = 0.0
        self._bazaar_walk_open_tries: int = 0
        self._bazaar_walk_req_dist: float = 290.0
        self._bazaar_walk_last_dash_ts: float = 0.0
        self._bazaar_walk_stuck_pos: Tuple[float, float, float] = (0.0, 0.0, 0.0)
        self._bazaar_walk_slide_until: Tuple[float, int] = (0.0, 1)
        self._bazaar_scan_done_cnt: int = 0
        self._bazaar_scan_total_cnt: int = 0
        self._bazaar_scan_hits: int = 0
        self._gear_filters: List[dict] = load_gear_filters()
        self._user_last_hdb_0x80: Dict[str, Tuple[bytes, float]] = {}  # slot_key -> (raw_0x80_bytes, monotonic_ts)
        self._tool_sent_0x80: Dict[str, List[Tuple[float, bytes]]] = {}  # slot_key -> [(ts, raw_bytes)]
        self._bazaar_icon_alerted: Set[Tuple[int, str, str]] = set()  # (stall_id, seller, icon_path)
        self._my_hdb_lids: Set[int] = set()  # listing_id của chính các acc mình đang treo trên HBĐ (loại trừ 100%)
        self._bz_active_slot_key: str = ""
        self._bz_active_slot_name: str = ""
        self._bazaar_scan_timer = QTimer(self)
        self._bazaar_scan_timer.setInterval(95)
        self._bazaar_scan_timer.timeout.connect(self._tick_bazaar_scan)

        self._bazaar_icon_timer = QTimer(self)
        self._bazaar_icon_timer.setInterval(20000)  # Quét icon thảm sạp mỗi 20s khi có acc ở map 82
        self._bazaar_icon_timer.timeout.connect(self._tick_bazaar_icon_scan)
        self._bazaar_icon_timer.start()

        self._watch_timer = QTimer(self)
        self._watch_timer.setSingleShot(True)
        self._watch_timer.timeout.connect(self._tick_watch_scan)

        self._build_ui()
        if bool(self.cfg.get("watch_enabled", False)):
            self._schedule_next_watch(3000)

    def _load_item_names(self) -> Dict[int, str]:
        try:
            p = Path(self.context.config.base_dir) / "assets" / "wiki_items.json"
            if not p.exists():
                return {}
            data = json.loads(p.read_text(encoding="utf-8"))
            raw = data.get("items", data) if isinstance(data, dict) else data
            names: Dict[int, str] = {}
            if isinstance(raw, list):
                for it in raw:
                    if isinstance(it, dict) and isinstance(it.get("id"), int):
                        names[it["id"]] = it.get("n") or it.get("name") or f"Item #{it['id']}"
            return names
        except Exception:
            return {}

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(4)

        # Hàng 1: Nút Quét Chợ ngay + Công tắc Canh Chợ + Trạng thái cập nhật
        top = QHBoxLayout()
        top.setSpacing(4)
        btn_scan = QPushButton("🔄 Quét")
        btn_scan.setObjectName("PrimaryBtn")
        btn_scan.setStyleSheet("padding: 2px 6px; font-size: 10px;")
        btn_scan.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_scan.setToolTip("Quét giá sàn Hoán Bảo Đài (0x73)")
        btn_scan.clicked.connect(self._request_market_scan)

        self.btn_bazaar = QPushButton("🏪 Sạp")
        self.btn_bazaar.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_bazaar.setStyleSheet("color: #f2cc60; font-weight: bold; padding: 2px 6px; font-size: 10px;")
        self.btn_bazaar.setToolTip(
            "Quét Chợ Trời (Tứ Hải Phường Thị, map 82):\n"
            "• Cách A (Bấm nút này): Tự chạy 1 vòng chữ Z qua toàn bộ sạp đang bày để đọc giá & báo kèo (bấm lần nữa để dừng).\n"
            "• Cách B (Tự động): Khi bạn tự đi dạo trong Chợ Trời, đi ngang gần sạp nào tool tự đọc ngầm & đóng ngay (150ms)!"
        )
        self.btn_bazaar.clicked.connect(self._request_bazaar_scan)

        self.chk_watch = QCheckBox("🔔 Canh Chợ")
        self.chk_watch.setChecked(bool(self.cfg.get("watch_enabled", False)))
        self.chk_watch.setStyleSheet("color: #ffa657; font-weight: bold; font-size: 10px;")
        self.chk_watch.setToolTip("Tự động quét nền cả Sàn (0x73) & Sạp cá nhân (0x81 - Linh Văn Đỏ/Trang bị) mỗi ~25s và báo Sticker Tag ngay khi có hàng!")
        self.chk_watch.toggled.connect(self._on_watch_toggled)

        self.lbl_info = QLabel("Chưa quét")
        self.lbl_info.setStyleSheet("color: #8b949e; font-size: 10px;")

        top.addWidget(btn_scan)
        top.addWidget(self.btn_bazaar)
        top.addWidget(self.chk_watch)
        top.addStretch()
        root.addLayout(top)

        # Hàng 1b: Nút mở Bộ Lọc Trang Bị Nâng Cao (PoE-style) + trạng thái
        top2 = QHBoxLayout()
        top2.setSpacing(4)
        self.btn_gear_filter = QPushButton("🎯 Lọc Đồ")
        self.btn_gear_filter.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_gear_filter.setStyleSheet("color: #d2a8ff; font-weight: bold; font-size: 10px; padding: 2px 6px;")
        self.btn_gear_filter.setToolTip(
            "Mở Bộ Lọc Trang Bị Nâng Cao kiểu PoE Trade (AND / COUNT / NOT, C1–C5, Min–Max):\n"
            "Tự quét & báo ngay trên CẢ Hoán Bảo Đài (0x81) lẫn Chợ Trời (0x9B)!"
        )
        self.btn_gear_filter.clicked.connect(self._open_gear_filter_dialog)
        self._update_gear_filter_btn_label()
        top2.addWidget(self.btn_gear_filter)
        top2.addWidget(self.lbl_info, 1)
        root.addLayout(top2)

        # Khung Danh sách Canh Chợ (Watchlist: Phù Đồng Khí, Thiên Lý Hành Vân...)
        watch_box = QFrame()
        watch_box.setStyleSheet(
            "QFrame { background-color: #101620; border: 1px solid #2b384c; border-radius: 4px; }"
        )
        wb_lay = QVBoxLayout(watch_box)
        wb_lay.setContentsMargins(4, 4, 4, 4)
        wb_lay.setSpacing(3)

        add_row = QHBoxLayout()
        add_row.setSpacing(3)
        self.ed_watch_name = QLineEdit()
        self.ed_watch_name.setMinimumWidth(80)
        self.ed_watch_name.setPlaceholderText("Tên món canh (vd Thiên Lý Hành Vân)...")
        self.ed_watch_name.setStyleSheet("font-size: 10px; padding: 2px 4px;")
        completer = QCompleter(sorted(set(self._item_names.values())), self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.ed_watch_name.setCompleter(completer)

        self.ed_watch_max = QLineEdit()
        self.ed_watch_max.setPlaceholderText("Giá trần")
        self.ed_watch_max.setFixedWidth(56)
        self.ed_watch_max.setToolTip("Giá tối đa muốn mua (LT). Để trống = báo mọi giá.")
        self.ed_watch_max.setStyleSheet("font-size: 10px; padding: 2px 4px;")

        btn_add_w = QPushButton("+")
        btn_add_w.setFixedWidth(28)
        btn_add_w.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add_w.setToolTip("Thêm vào danh sách Canh Chợ")
        btn_add_w.clicked.connect(self._on_add_watch_item)

        add_row.addWidget(self.ed_watch_name, 1)
        add_row.addWidget(self.ed_watch_max)
        add_row.addWidget(btn_add_w)
        wb_lay.addLayout(add_row)

        # Lưới 2 cột chọn nhanh cả nhóm (không bao giờ chèn ép ngang!)
        from PySide6.QtWidgets import QGridLayout as _QGridLayout
        preset_grid = _QGridLayout()
        preset_grid.setContentsMargins(0, 0, 0, 0)
        preset_grid.setSpacing(4)
        self.chk_w_red = QCheckBox("🔴 Linh Văn Đỏ")
        self.chk_w_red.setChecked(bool(self.cfg.get("watch_red_runes", False)))
        self.chk_w_red.setStyleSheet("color: #ff7b72; font-size: 10px; font-weight: bold;")
        self.chk_w_red.setToolTip("1 gói 0x80 cat=0x08 quét TOÀN BỘ Linh Văn Đỏ trên Sạp cá nhân — báo ngay khi có viên mới đăng!")
        self.chk_w_red.toggled.connect(lambda c: self._on_preset_toggled("watch_red_runes", c))

        self.chk_w_phu = QCheckBox("📜 Phù")
        self.chk_w_phu.setChecked(bool(self.cfg.get("watch_talismans", False)))
        self.chk_w_phu.setStyleSheet("color: #d2a8ff; font-size: 10px; font-weight: bold;")
        self.chk_w_phu.setToolTip("Báo ngay khi có bất kỳ loại Phù nào (Phù Đồng Khí, Phù Tinh Tả...) vừa được treo bán mới trên Sàn")
        self.chk_w_phu.toggled.connect(lambda c: self._on_preset_toggled("watch_talismans", c))

        self.chk_w_th = QCheckBox("💎 Tinh Hoa")
        self.chk_w_th.setChecked(bool(self.cfg.get("watch_essences", False)))
        self.chk_w_th.setStyleSheet("color: #79c0ff; font-size: 10px; font-weight: bold;")
        self.chk_w_th.setToolTip("Báo ngay khi có Tinh Hoa vừa được treo bán mới trên Sàn")
        self.chk_w_th.toggled.connect(lambda c: self._on_preset_toggled("watch_essences", c))

        preset_grid.addWidget(self.chk_w_red, 0, 0)
        preset_grid.addWidget(self.chk_w_phu, 0, 1)
        preset_grid.addWidget(self.chk_w_th, 1, 0)
        wb_lay.addLayout(preset_grid)

        # Hàng Tự mua Linh Văn Đỏ (tách 2 hàng gọn thoáng, không bị cắt chữ!)
        buy_row = QHBoxLayout()
        buy_row.setSpacing(4)
        self.chk_auto_buy = QCheckBox("🛒 Tự mua LVĐ")
        self.chk_auto_buy.setChecked(bool(self.cfg.get("auto_buy_enabled", False)))
        self.chk_auto_buy.setStyleSheet("color: #ff7b72; font-size: 10px; font-weight: bold;")
        self.chk_auto_buy.setToolTip(
            "CHỈ tự mua Linh Văn Đỏ (7700..7799, đồ lẻ Sạp cá nhân)\n"
            "• Phải khớp tên trong danh sách Canh Chợ\n"
            "• Bắt buộc phải nhập Giá trần > 0 (để trống sẽ KHÔNG mua)\n"
            "• Tuyệt đối không mua đồ xếp chồng (0x73)"
        )
        self.chk_auto_buy.toggled.connect(self._on_auto_buy_toggled)

        self.cmb_buyer = QComboBox()
        self.cmb_buyer.setStyleSheet("font-size: 10px; padding: 1px 4px;")
        self.cmb_buyer.setToolTip("Chọn nhân vật dùng Linh Thạch để tự mua Linh Văn Đỏ")
        self.cmb_buyer.currentIndexChanged.connect(self._on_buyer_changed)

        btn_ref_buyer = QPushButton("↻")
        btn_ref_buyer.setFixedWidth(28)
        btn_ref_buyer.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ref_buyer.setToolTip("Làm mới danh sách nhân vật đang mở")
        btn_ref_buyer.clicked.connect(self._refresh_buyer_combo)

        buy_row.addWidget(self.chk_auto_buy)
        buy_row.addWidget(self.cmb_buyer, 1)
        buy_row.addWidget(btn_ref_buyer)
        wb_lay.addLayout(buy_row)

        keep_row = QHBoxLayout()
        keep_row.setSpacing(4)
        lbl_keep = QLabel("Giữ tối thiểu (LT):")
        lbl_keep.setStyleSheet("color: #8b949e; font-size: 10px;")
        self.ed_keep_lt = QLineEdit()
        keep_v = int(self.cfg.get("auto_buy_keep_lt", 0) or 0)
        if keep_v > 0:
            self.ed_keep_lt.setText(str(keep_v))
        self.ed_keep_lt.setPlaceholderText("Không giới hạn")
        self.ed_keep_lt.setMinimumWidth(48)
        self.ed_keep_lt.setStyleSheet("font-size: 10px; padding: 1px 4px;")
        self.ed_keep_lt.setToolTip("Ngưỡng Linh Thạch tối thiểu phải giữ lại (để trống = không giới hạn)")
        self.ed_keep_lt.editingFinished.connect(self._on_keep_lt_changed)
        keep_row.addWidget(lbl_keep)
        keep_row.addWidget(self.ed_keep_lt, 1)
        wb_lay.addLayout(keep_row)

        jp_row = QHBoxLayout()
        jp_row.setSpacing(4)
        lbl_jp = QLabel("🎰 Nổ Hũ ≥ (LT):")
        lbl_jp.setStyleSheet("color: #f2cc60; font-size: 10px; font-weight: bold;")
        self.ed_jackpot_lt = QLineEdit()
        jp_v = int(self.cfg.get("jackpot_min_price", 100000) or 0)
        if jp_v > 0:
            self.ed_jackpot_lt.setText(str(jp_v))
        self.ed_jackpot_lt.setPlaceholderText("0 = Tắt")
        self.ed_jackpot_lt.setMinimumWidth(48)
        self.ed_jackpot_lt.setStyleSheet("font-size: 10px; padding: 1px 4px;")
        self.ed_jackpot_lt.setToolTip("Tự báo Nổ Hũ khi nhặt bất kỳ vật phẩm nào (trừ trang bị) có giá Chợ ≥ mốc này (mặc định 100.000 LT)")
        self.ed_jackpot_lt.editingFinished.connect(self._on_jackpot_lt_changed)
        jp_row.addWidget(lbl_jp)
        jp_row.addWidget(self.ed_jackpot_lt, 1)
        wb_lay.addLayout(jp_row)

        bz_row = QHBoxLayout()
        bz_row.setSpacing(3)
        lbl_bz = QLabel("🏪 Sạp ≥:")
        lbl_bz.setStyleSheet("color: #3fb950; font-size: 10px; font-weight: bold;")
        self.ed_bz_min_price = QLineEdit()
        bz_p = int(self.cfg.get("bazaar_min_hdb_price", 200000) or 0)
        if bz_p > 0:
            self.ed_bz_min_price.setText(str(bz_p))
        self.ed_bz_min_price.setPlaceholderText("0 = Tắt")
        self.ed_bz_min_price.setMinimumWidth(48)
        self.ed_bz_min_price.setStyleSheet("font-size: 10px; padding: 1px 4px;")
        self.ed_bz_min_price.setToolTip(
            "Giá Hoán Bảo Đài tối thiểu (LT) để báo kèo hời Chợ Trời (mặc định 200.000 LT; nhập 0 để tắt báo kèo rẻ)"
        )
        self.ed_bz_min_price.editingFinished.connect(self._on_bz_deal_cfg_changed)

        lbl_bzd = QLabel("Rẻ ≥")
        lbl_bzd.setStyleSheet("color: #8b949e; font-size: 10px;")
        self.ed_bz_min_disc = QLineEdit()
        bz_d = int(self.cfg.get("bazaar_min_disc_pct", 25) or 0)
        if bz_d > 0:
            self.ed_bz_min_disc.setText(str(bz_d))
        self.ed_bz_min_disc.setPlaceholderText("25")
        self.ed_bz_min_disc.setFixedWidth(34)
        self.ed_bz_min_disc.setStyleSheet("font-size: 10px; padding: 1px 3px;")
        self.ed_bz_min_disc.setToolTip("Mức rẻ hơn Hoán Bảo Đài tối thiểu (%) để báo kèo hời Chợ Trời (mặc định 25%)")
        self.ed_bz_min_disc.editingFinished.connect(self._on_bz_deal_cfg_changed)

        lbl_bzp = QLabel("%")
        lbl_bzp.setStyleSheet("color: #8b949e; font-size: 10px;")

        bz_row.addWidget(lbl_bz)
        bz_row.addWidget(self.ed_bz_min_price, 1)
        bz_row.addWidget(lbl_bzd)
        bz_row.addWidget(self.ed_bz_min_disc)
        bz_row.addWidget(lbl_bzp)
        wb_lay.addLayout(bz_row)
        self._refresh_buyer_combo()

        self.watch_list = QListWidget()
        self.watch_list.setMinimumWidth(0)
        self.watch_list.setMaximumHeight(68)
        self.watch_list.setStyleSheet(
            "QListWidget { background-color: #0d1117; border: 1px solid #21262d; font-size: 10px; }"
        )
        self.watch_list.setToolTip("Bấm đúp vào 1 dòng để xóa khỏi danh sách Canh Chợ")
        self.watch_list.itemDoubleClicked.connect(self._on_remove_watch_item)
        wb_lay.addWidget(self.watch_list)
        root.addWidget(watch_box)

        # Khung Quét Icon Thảm Sạp Từ Xa (RECV 0x9B 0x00 · 20s/lần · 9 hạng mục, bỏ qua trang bị thường)
        icon_box = QFrame()
        icon_box.setStyleSheet(
            "QFrame { background-color: #101620; border: 1px solid #2b384c; border-radius: 4px; }"
        )
        ic_lay = QVBoxLayout(icon_box)
        ic_lay.setContentsMargins(5, 4, 5, 4)
        ic_lay.setSpacing(3)

        ic_hdr = QHBoxLayout()
        ic_hdr.setSpacing(4)
        self.chk_bz_icon_scan = QCheckBox("👁 Quét Icon Sạp (20s)")
        self.chk_bz_icon_scan.setChecked(bool(self.cfg.get("bazaar_icon_scan_enabled", True)))
        self.chk_bz_icon_scan.setStyleSheet("font-size: 10px; font-weight: bold; color: #79c0ff;")
        self.chk_bz_icon_scan.setToolTip(
            "Khi có bất kỳ acc nào đứng ở Chợ Trời (Map 82), tự quét icon trên thảm mọi sạp mỗi 20s (bỏ qua trang bị thường) và báo theo các hạng mục đã chọn."
        )
        self.chk_bz_icon_scan.toggled.connect(self._on_bz_icon_scan_toggled)
        self.btn_bz_icon_toggle = QPushButton("▾ Chọn loại")
        self.btn_bz_icon_toggle.setCheckable(True)
        self.btn_bz_icon_toggle.setChecked(False)
        self.btn_bz_icon_toggle.setStyleSheet(
            "QPushButton { font-size: 10px; padding: 1px 6px; background: #1c2430; color: #8b949e; border: 1px solid #30363d; border-radius: 3px; }"
            "QPushButton:checked { color: #e6edf3; border-color: #58a6ff; }"
        )
        self.btn_bz_icon_toggle.toggled.connect(self._on_bz_icon_panel_toggled)
        self.chk_mkt_catch_log = QCheckBox("📝 Log")
        self.chk_mkt_catch_log.setChecked(bool(self.cfg.get("market_catch_log", True)))
        self.chk_mkt_catch_log.setStyleSheet("font-size: 10px; color: #8b949e;")
        self.chk_mkt_catch_log.setToolTip("Ghi nhật ký chẩn đoán riêng cho Chợ (memory/logs/market_catch_YYYYMMDD.log) để dễ tra cứu lỗi quét Icon / HBĐ")
        self.chk_mkt_catch_log.toggled.connect(self._on_mkt_catch_log_toggled)
        btn_open_mlog = QPushButton("📂")
        btn_open_mlog.setFixedWidth(24)
        btn_open_mlog.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_open_mlog.setStyleSheet("font-size: 10px; padding: 1px;")
        btn_open_mlog.setToolTip("Mở file Catch Log Chợ hôm nay (memory/logs/market_catch_YYYYMMDD.log)")
        btn_open_mlog.clicked.connect(self._open_mkt_catch_log)
        ic_hdr.addWidget(self.chk_bz_icon_scan, 1)
        ic_hdr.addWidget(self.chk_mkt_catch_log)
        ic_hdr.addWidget(btn_open_mlog)
        ic_hdr.addWidget(self.btn_bz_icon_toggle)
        ic_lay.addLayout(ic_hdr)

        self.lbl_bz_live = QLabel("⚪ Chưa có nhân vật ở Chợ Trời")
        self.lbl_bz_live.setStyleSheet("font-size: 10px; color: #8b949e; border: none;")
        ic_lay.addWidget(self.lbl_bz_live)

        self._bz_icon_grid_wrap = QWidget()
        self._bz_icon_grid_wrap.setVisible(False)
        ic_grid = QGridLayout(self._bz_icon_grid_wrap)
        ic_grid.setContentsMargins(2, 2, 2, 2)
        ic_grid.setHorizontalSpacing(4)
        ic_grid.setVerticalSpacing(2)
        saved_cats = set(self.cfg.get("bazaar_icon_cats") or ["red_rune", "red_gear", "beast_egg"])
        self._bz_icon_checks: Dict[str, QCheckBox] = {}
        for idx_c, (ckey, clbl, ccol) in enumerate(_BAZAAR_ICON_CATEGORIES):
            cb = QCheckBox(clbl)
            cb.setMinimumWidth(0)
            cb.setChecked(ckey in saved_cats)
            cb.setStyleSheet(f"font-size: 10px; color: {ccol};")
            cb.toggled.connect(lambda checked, k=ckey: self._on_bz_icon_cat_toggled(k, checked))
            self._bz_icon_checks[ckey] = cb
            ic_grid.addWidget(cb, idx_c // 2, idx_c % 2)
        ic_lay.addWidget(self._bz_icon_grid_wrap)
        root.addWidget(icon_box)

        # Khung Bảng Kèo Lọc Đồ & Chợ Trời (không bị trôi log!)
        hits_box = QFrame()
        hits_box.setStyleSheet(
            "QFrame { background-color: #101620; border: 1px solid #2b384c; border-radius: 4px; }"
        )
        hb_lay = QVBoxLayout(hits_box)
        hb_lay.setContentsMargins(4, 3, 4, 3)
        hb_lay.setSpacing(2)
        hb_hdr = QHBoxLayout()
        hb_hdr.setSpacing(4)
        lbl_hh = QLabel("🎯 Kèo Lọc Đồ:")
        lbl_hh.setStyleSheet("color: #d2a8ff; font-weight: bold; font-size: 10px; border: none;")
        self.btn_locate_hit = QPushButton("🔍 Tìm Chợ")
        self.btn_locate_hit.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_locate_hit.setToolTip(
            "1-click tìm ngay món đang chọn trong game:\n"
            "• Hoán Bảo Đài: gửi gói 0x80 lọc đúng Tên + 2 dòng chính (mở HĐB là thấy ngay!)\n"
            "• Chợ Trời: gửi gói 0x15 mở thẳng sạp chứa món đồ (khi đang ở Map 82)"
        )
        self.btn_locate_hit.setStyleSheet("color: #58a6ff; font-weight: bold; font-size: 10px; padding: 1px 6px;")
        self.btn_locate_hit.clicked.connect(self._on_locate_selected_hit)
        btn_clr_h = QPushButton("🧹")
        btn_clr_h.setFixedWidth(24)
        btn_clr_h.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clr_h.setToolTip("Xóa danh sách kèo đã báo")
        btn_clr_h.setStyleSheet("font-size: 10px; padding: 1px;")
        btn_clr_h.clicked.connect(self._on_clear_hits)
        hb_hdr.addWidget(lbl_hh, 1)
        hb_hdr.addWidget(self.btn_locate_hit)
        hb_hdr.addWidget(btn_clr_h)
        hb_lay.addLayout(hb_hdr)
        self.hits_list = _SmoothHitsList()
        self.hits_list.setMinimumWidth(0)
        self.hits_list.setMinimumHeight(128)
        self.hits_list.setMaximumHeight(176)
        self.hits_list.setStyleSheet(
            "QListWidget { background-color: #0d1117; border: 1px solid #21262d; font-size: 10px; }"
            "QListWidget::item { padding: 3px 4px; }"
            "QListWidget::item:hover { background-color: #1a2638; }"
            "QListWidget::item:selected { background-color: #1f3554; color: #f0f6fc; }"
            "QToolTip { background-color: #161310; color: #e6edf3; border: 1px solid #6b533b; padding: 0px; }"
        )
        self.hits_list.itemDoubleClicked.connect(lambda _it: self._on_locate_selected_hit())
        hb_lay.addWidget(self.hits_list)
        root.addWidget(hits_box)

        # Khung Lịch sử Tự mua / Bỏ lỡ (không đủ tiền, chạm ngưỡng giữ LT, mua thành công/thất bại...)
        ab_box = QFrame()
        ab_box.setStyleSheet(
            "QFrame { background-color: #101620; border: 1px solid #2b384c; border-radius: 4px; }"
        )
        ab_lay = QVBoxLayout(ab_box)
        ab_lay.setContentsMargins(4, 3, 4, 3)
        ab_lay.setSpacing(2)
        ab_hdr = QHBoxLayout()
        ab_hdr.setSpacing(4)
        lbl_ab = QLabel("🛒 Lịch sử Tự mua / Bỏ lỡ:")
        lbl_ab.setStyleSheet("color: #7ee787; font-weight: bold; font-size: 10px; border: none;")
        btn_clr_ab = QPushButton("🧹")
        btn_clr_ab.setFixedWidth(24)
        btn_clr_ab.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clr_ab.setToolTip("Xóa lịch sử tự mua / bỏ lỡ")
        btn_clr_ab.setStyleSheet("font-size: 10px; padding: 1px;")
        btn_clr_ab.clicked.connect(self._on_clear_autobuy_history)
        ab_hdr.addWidget(lbl_ab, 1)
        ab_hdr.addWidget(btn_clr_ab)
        ab_lay.addLayout(ab_hdr)
        self.autobuy_list = _SmoothHitsList()
        self.autobuy_list.setMinimumWidth(0)
        self.autobuy_list.setMinimumHeight(115)
        self.autobuy_list.setMaximumHeight(165)
        self.autobuy_list.setStyleSheet(
            "QListWidget { background-color: #0d1117; border: 1px solid #21262d; font-size: 10px; }"
            "QListWidget::item { padding: 3px 4px; }"
            "QListWidget::item:hover { background-color: #1a2638; }"
        )
        ab_lay.addWidget(self.autobuy_list)
        root.addWidget(ab_box)

        # Khung Quét món có người đang đặt mua trên Hoán Bảo Đài (xếp giá Mua từ Cao -> Thấp)
        bids_box = QFrame()
        bids_box.setStyleSheet(
            "QFrame { background-color: #101620; border: 1px solid #2b384c; border-radius: 4px; }"
        )
        bd_lay = QVBoxLayout(bids_box)
        bd_lay.setContentsMargins(4, 3, 4, 3)
        bd_lay.setSpacing(3)
        bd_hdr = QHBoxLayout()
        bd_hdr.setSpacing(4)
        self.lbl_bids_hdr = QLabel("💰 Đang đặt mua (Cao → Thấp):")
        self.lbl_bids_hdr.setStyleSheet("color: #f2cc60; font-weight: bold; font-size: 10px; border: none;")
        btn_scan_bids = QPushButton("🔄")
        btn_scan_bids.setFixedWidth(24)
        btn_scan_bids.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_scan_bids.setToolTip("Quét ngay danh sách món đang có người đặt mua trên Hoán Bảo Đài (0x73)")
        btn_scan_bids.setStyleSheet("font-size: 10px; padding: 1px;")
        btn_scan_bids.clicked.connect(self._request_market_scan)
        bd_hdr.addWidget(self.lbl_bids_hdr, 1)
        bd_hdr.addWidget(btn_scan_bids)
        bd_lay.addLayout(bd_hdr)

        self.ed_bid_search = QLineEdit()
        self.ed_bid_search.setMinimumWidth(60)
        self.ed_bid_search.setPlaceholderText("🔍 Lọc tên món đang đặt mua...")
        self.ed_bid_search.setStyleSheet("font-size: 10px; padding: 2px 4px;")
        self.ed_bid_search.textChanged.connect(lambda _t: self._render_active_bids())
        bd_lay.addWidget(self.ed_bid_search)

        self.bids_list = _SmoothHitsList()
        self.bids_list.setMinimumWidth(0)
        self.bids_list.setMinimumHeight(155)
        self.bids_list.setMaximumHeight(230)
        self.bids_list.setStyleSheet(
            "QListWidget { background-color: #0d1117; border: 1px solid #21262d; font-size: 10px; }"
            "QListWidget::item { padding: 3px 4px; }"
            "QListWidget::item:hover { background-color: #1a2638; }"
        )
        bd_lay.addWidget(self.bids_list)
        root.addWidget(bids_box)
        root.addStretch(1)

        self._render_watchlist()
        self._render_autobuy_history()
        self._render_active_bids()

    def on_shutdown(self) -> None:
        self._watch_timer.stop()

    def _on_watch_toggled(self, checked: bool) -> None:
        self.cfg["watch_enabled"] = bool(checked)
        self.context.save_module_config(self.module_id, self.cfg)
        if checked:
            self._schedule_next_watch(1200)
        else:
            self._watch_timer.stop()

    def _on_preset_toggled(self, key: str, checked: bool) -> None:
        self.cfg[key] = bool(checked)
        self.context.save_module_config(self.module_id, self.cfg)
        if checked and bool(self.cfg.get("watch_enabled", False)):
            self._schedule_next_watch(800)

    def _on_auto_buy_toggled(self, checked: bool) -> None:
        self.cfg["auto_buy_enabled"] = bool(checked)
        self.context.save_module_config(self.module_id, self.cfg)
        if checked:
            self._refresh_buyer_combo()
            buyer = str(self.cfg.get("auto_buy_slot", "") or "")
            self.context.log("Chợ", f"🛒 Đã BẬT tự mua Linh Văn Đỏ (acc mua: {buyer or 'chưa chọn'}).")

    def _on_buyer_changed(self, _idx: int) -> None:
        sk = str(self.cmb_buyer.currentData() or "")
        if sk != str(self.cfg.get("auto_buy_slot", "") or ""):
            self.cfg["auto_buy_slot"] = sk
            self.context.save_module_config(self.module_id, self.cfg)

    def _on_keep_lt_changed(self) -> None:
        digits = "".join(c for c in self.ed_keep_lt.text().strip() if c.isdigit())
        val = int(digits) if digits else 0
        self.cfg["auto_buy_keep_lt"] = val
        self.context.save_module_config(self.module_id, self.cfg)

    def _on_jackpot_lt_changed(self) -> None:
        digits = "".join(c for c in self.ed_jackpot_lt.text().strip() if c.isdigit())
        val = int(digits) if digits else 0
        self.cfg["jackpot_min_price"] = val
        self.context.save_module_config(self.module_id, self.cfg)

    def _on_bz_deal_cfg_changed(self) -> None:
        p_dig = "".join(c for c in self.ed_bz_min_price.text().strip() if c.isdigit())
        d_dig = "".join(c for c in self.ed_bz_min_disc.text().strip() if c.isdigit())
        min_p = int(p_dig) if p_dig else 0
        min_d = max(0, min(95, int(d_dig) if d_dig else 0))
        self.cfg["bazaar_min_hdb_price"] = min_p
        self.cfg["bazaar_min_disc_pct"] = min_d
        self.context.save_module_config(self.module_id, self.cfg)
        self._bazaar_alerted.clear()

    def _load_cached_market_prices(self) -> None:
        try:
            cache_p = Path(self.context.config.base_dir) / "memory" / "market_cache.json"
            if not cache_p.is_file():
                return
            data = json.loads(cache_p.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return
            # Định dạng chuẩn do update_market_summary ghi: {"updated_at": ..., "prices": {"<iid>": {...}}}
            prices_map = data.get("prices")
            if isinstance(prices_map, dict):
                for k_str, it in prices_map.items():
                    if not isinstance(it, dict):
                        continue
                    try:
                        iid = int(k_str)
                    except (TypeError, ValueError):
                        continue
                    if iid <= 0 or (20000 <= iid <= 29999):
                        continue
                    p_ref = int(it.get("avg_price", 0) or it.get("ask_price", 0) or it.get("bid_price", 0) or 0)
                    if p_ref > 0:
                        self._price_by_id[iid] = p_ref
            # Tương thích ngược nếu cache cũ lưu dạng list "items"
            items = data.get("items")
            if isinstance(items, list):
                for it in items:
                    if not isinstance(it, dict):
                        continue
                    iid = int(it.get("item_id", 0) or it.get("id", 0) or 0)
                    if iid <= 0 or (20000 <= iid <= 29999):
                        continue
                    p_ref = int(it.get("avg_price", 0) or it.get("ask_price", 0) or it.get("bid_price", 0) or 0)
                    if p_ref > 0:
                        self._price_by_id[iid] = p_ref
        except Exception as _exc:
            log_suppressed('market_scanner._load_cached_market_prices', _exc)

    def get_dynamic_jackpot_price(self, item_name: str, item_id: int = 0) -> int:
        """Trả về giá Chợ (LT) nếu vật phẩm (KHÔNG phải trang bị) đạt ngưỡng Nổ Hũ động; ngược lại trả về 0."""
        min_p = int(self.cfg.get("jackpot_min_price", 100000) or 0)
        if min_p <= 0:
            return 0
        low = str(item_name or "").strip().lower()
        if any(s in low for s in ("· luyện khí", "· trúc cơ", "· kim đan", "· nguyên anh", "· hóa thần")):
            return 0
        iid = int(item_id or 0)
        if iid <= 0 and low:
            iid = int(self._name_to_id.get(low, 0) or 0)
        if iid <= 0 or (20000 <= iid <= 29999):
            return 0
        p_ref = int(self._price_by_id.get(iid, 0) or 0)
        return p_ref if p_ref >= min_p else 0

    def _refresh_buyer_combo(self) -> None:
        saved = str(self.cfg.get("auto_buy_slot", "") or "")
        self.cmb_buyer.blockSignals(True)
        changed = False
        try:
            self.cmb_buyer.clear()
            found_idx = -1
            first_open_idx = -1
            for g_idx, grp in enumerate(self.context.get_groups()):
                for s_idx, sl in enumerate(getattr(grp, "slots", [])):
                    sk = getattr(sl, "slot_key", f"G{g_idx + 1}S{s_idx + 1}")
                    nm = getattr(sl, "display_name", sk)
                    is_open = bool(getattr(sl, "is_open", False))
                    dot = "●" if is_open else "○"
                    self.cmb_buyer.addItem(f"{dot} {nm}", sk)
                    idx_now = self.cmb_buyer.count() - 1
                    if is_open and first_open_idx < 0:
                        first_open_idx = idx_now
                    if sk == saved:
                        found_idx = idx_now
            if found_idx >= 0:
                self.cmb_buyer.setCurrentIndex(found_idx)
            elif self.cmb_buyer.count() > 0:
                pick_idx = first_open_idx if first_open_idx >= 0 else 0
                self.cmb_buyer.setCurrentIndex(pick_idx)
                new_sk = str(self.cmb_buyer.currentData() or "")
                if new_sk != saved:
                    self.cfg["auto_buy_slot"] = new_sk
                    changed = True
        finally:
            self.cmb_buyer.blockSignals(False)
        if changed:
            self.context.save_module_config(self.module_id, self.cfg)

    def _find_buyer_slot(self):
        target_sk = str(self.cfg.get("auto_buy_slot", "") or "")
        if not target_sk:
            return None, ""
        for g_idx, grp in enumerate(self.context.get_groups()):
            for s_idx, sl in enumerate(getattr(grp, "slots", [])):
                sk = getattr(sl, "slot_key", f"G{g_idx + 1}S{s_idx + 1}")
                if sk == target_sk:
                    return (sl if getattr(sl, "is_open", False) else None), sk
        return None, target_sk

    def update_slot_spirit_stones(self, slot_key: str, amount: int) -> None:
        self._slot_lt[slot_key] = int(amount)

    @staticmethod
    def _build_stall_buy_0x15(listing_id: int, price: int, flag: int = 0) -> bytes:
        """
        Gói mua 1 món lẻ trên Sạp cá nhân (xác thực từ ws_Megumi_G1S1_20261219_130622.json #92):
        15 da 01 03 <zz(listing_id)> <zz(flag=0)> <zz(price)>
        """
        return (
            b"\x15\xda\x01\x03"
            + encode_zigzag_varint(int(listing_id))
            + encode_zigzag_varint(int(flag))
            + encode_zigzag_varint(int(price))
        )

    def _prune_pending_buys(self, slot_key: str) -> List[dict]:
        """Loại bỏ các lệnh mua chờ ACK quá 15s (tránh treo giữ vốn ảo nếu rớt gói)."""
        now = time.monotonic()
        q = self._pending_buy.get(slot_key)
        if not q:
            return []
        alive = [p for p in q if (now - float(p.get("ts", 0.0))) < 15.0]
        if alive:
            self._pending_buy[slot_key] = alive
        else:
            self._pending_buy.pop(slot_key, None)
        return alive

    def handle_stall_buy_ack(self, slot_key: str, ok: bool) -> None:
        q = self._prune_pending_buys(slot_key)
        if not q:
            return
        info = q.pop(0)
        if not q:
            self._pending_buy.pop(slot_key, None)
        lid_key = str(info["lid"])
        ver = get_verifier()
        if ok:
            ver.step("MARKET_BUY", lid_key, "ACK_OK")
            # Đợi tối đa 3.5s để đối chiếu thêm thông báo 0x51/túi đồ xác nhận đúng tên & loại; nếu không có 0x51 riêng vẫn chốt PASS theo ACK+trừ LT
            def _finalize_if_still_pending(lk=lid_key, inf=dict(info)) -> None:
                if ver.get_meta("MARKET_BUY", lk) is not None:
                    ver.finish(
                        "MARKET_BUY",
                        lk,
                        "PASS",
                        f"ACK=OK · Đã mua {inf['name']} (#{inf['iid']}) giá {inf['price']:,} LT (mã #{inf['lid']})".replace(",", "."),
                    )
            QTimer.singleShot(3500, _finalize_if_still_pending)
            msg = f"✅ Đã mua thành công {info['name']} giá {info['price']:,} LT (mã #{info['lid']})!".replace(",", ".")
            self._append_autobuy_history(
                f"✅ Mua thành công: {info['name']} · {_fmt_price(int(info['price']))} LT",
                "#3fb950",
                msg,
            )
            self.context.log("Chợ", msg)
            self.context.show_toast("✅ Mua Linh Văn Đỏ thành công!", msg, accent_color="#56d364", timeout_ms=7000)
        else:
            ver.finish(
                "MARKET_BUY",
                lid_key,
                "FAIL",
                f"ACK=False cho {info['name']} (#{info['iid']}) giá {info['price']:,} LT (có thể đã bán hoặc thiếu LT)".replace(",", "."),
            )
            msg = f"❌ Mua thất bại {info['name']} giá {info['price']:,} LT (mã #{info['lid']} — có thể đã có người mua trước hoặc thiếu LT)".replace(",", ".")
            self._append_autobuy_history(
                f"❌ Mua thất bại: {info['name']} · {_fmt_price(int(info['price']))} LT",
                "#f85149",
                msg,
            )
            self.context.log("Chợ", msg)
            self.context.show_toast("⚠ Mua LVĐ thất bại", msg, accent_color="#f85149", timeout_ms=6000)

    def verify_buy_toast(self, slot_key: str, toast_text: str) -> None:
        """Đối chiếu thông báo 0x51 khi đồ về túi xem có khớp đúng tên & loại Linh Văn Đỏ vừa tự mua không."""
        low = (toast_text or "").lower()
        if not low:
            return
        ver = get_verifier()
        for lk, meta in ver.find_pending_by_feature("MARKET_BUY"):
            if meta.get("slot_key") != slot_key:
                continue
            exp_name = str(meta.get("name") or "")
            if exp_name and exp_name.lower() in low:
                ver.finish(
                    "MARKET_BUY",
                    lk,
                    "PASS",
                    f"Đối chiếu khớp 100% về túi: '{exp_name}' (#{meta.get('iid')}) giá {meta.get('price', 0):,} LT | 0x51='{toast_text[:80]}'".replace(",", "."),
                )

    def _schedule_next_watch(self, delay_ms: int = 0) -> None:
        if not bool(self.cfg.get("watch_enabled", False)):
            return
        ms = delay_ms if delay_ms > 0 else random.randint(22000, 29000)
        self._watch_timer.start(ms)

    def _on_add_watch_item(self) -> None:
        raw_name = self.ed_watch_name.text().strip()
        if not raw_name:
            return
        iid = self._name_to_id.get(raw_name.lower(), 0)
        disp_name = self._item_names.get(iid, raw_name)
        max_txt = "".join(c for c in self.ed_watch_max.text().strip() if c.isdigit())
        max_price = int(max_txt) if max_txt else 0
        wl: List[dict] = list(self.cfg.get("watchlist", []))
        wl = [x for x in wl if str(x.get("name", "")).lower() != disp_name.lower()]
        wl.append({"id": iid, "name": disp_name, "max_price": max_price})
        self.cfg["watchlist"] = wl
        self.context.save_module_config(self.module_id, self.cfg)
        self.ed_watch_name.clear()
        self.ed_watch_max.clear()
        self._render_watchlist()
        if bool(self.cfg.get("watch_enabled", False)):
            self._schedule_next_watch(800)

    def _on_remove_watch_item(self, item: QListWidgetItem) -> None:
        name_rm = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if not name_rm:
            return
        wl = [x for x in self.cfg.get("watchlist", []) if str(x.get("name", "")) != name_rm]
        self.cfg["watchlist"] = wl
        self.context.save_module_config(self.module_id, self.cfg)
        self._render_watchlist()

    def _render_watchlist(self) -> None:
        self.watch_list.clear()
        wl = self.cfg.get("watchlist", [])
        if not wl:
            it = QListWidgetItem("(Chưa canh món nào — thêm tên món ở trên)")
            it.setForeground(QColor("#6e7681"))
            self.watch_list.addItem(it)
            return
        for entry in wl:
            nm = str(entry.get("name", ""))
            mp = int(entry.get("max_price", 0) or 0)
            p_txt = f" ≤ {_fmt_price(mp)} LT" if mp > 0 else " (mọi giá)"
            it = QListWidgetItem(f"🔔 {nm}{p_txt}   [đúp để xóa]")
            it.setData(Qt.ItemDataRole.UserRole, nm)
            it.setForeground(QColor("#ffa657"))
            self.watch_list.addItem(it)

    @staticmethod
    def _build_stall_search_0x80(query_text: str) -> bytes:
        q = query_text.strip().encode("utf-8")[:60]
        return b"\x80\x01\x00\x00\x00\x00\x01" + bytes([len(q)]) + q + b"\x01\x00\x00\x00\x00\x00\x01\x08\x01"

    @staticmethod
    def _build_hdb_locate_0x80(item_name: str, extra: str = "", is_red_rune: bool = False) -> Tuple[bytes, str]:
        """
        Dựng gói SEND 0x80 0x01 lọc siêu chính xác món đồ trên Hoán Bảo Đài (xác thực từ capture 115230):
        80 01 | 00 00 00 00 | 01 <len><q_utf8> | 01 00 | <aff_cnt> [<zz(aid)><zz(min_v)>...] | 00 <sort=0> <page=0> 01 <cat> 01 00
        Trả về (raw_bytes, mô_tả_bộ_lọc).
        """
        q_clean = str(item_name or "").strip()
        q_bytes = q_clean.encode("utf-8")[:60]
        ex = str(extra or "").strip()
        if is_red_rune:
            cat = 0x08
        elif "~B" in ex:
            cat = 0x04
        elif ex.startswith("B"):
            cat = 0x02
        else:
            cat = 0x00

        aff_pairs: List[Tuple[int, int]] = []
        aff_desc: List[str] = []
        if ex and (ex.startswith("B") or "~B" in ex) and not is_red_rune:
            gear = parse_full_gear(ex, q_clean)
            if gear:
                normals = list(gear.get("normal_affixes") or [])
                # Ưu tiên dòng bậc cao & dòng số nguyên (không phải thang 0.1%) để truyền min_val chính xác 100%
                normals.sort(
                    key=lambda a: (
                        int(a.get("tier", 0)),
                        0 if int(a.get("id", 0)) in _TENTH_SCALE_IDS else 1,
                        float(a.get("val", 0.0)),
                    ),
                    reverse=True,
                )
                seen_ids: Set[int] = set()
                for a in normals:
                    aid = int(a.get("id", 0) or 0)
                    if aid <= 0 or aid in seen_ids:
                        continue
                    seen_ids.add(aid)
                    min_v = 0 if aid in _TENTH_SCALE_IDS else max(0, int(float(a.get("val", 0.0))))
                    aff_pairs.append((aid, min_v))
                    aff_desc.append(f"C{a.get('tier', 1)} {a.get('name', f'#{aid}')}" + (f" ≥ {min_v}" if min_v > 0 else ""))
                    if len(aff_pairs) >= 2:
                        break

        aff_buf = bytes([len(aff_pairs)])
        for aid, min_v in aff_pairs:
            aff_buf += encode_zigzag_varint(aid) + encode_zigzag_varint(min_v)

        pkt = (
            b"\x80\x01\x00\x00\x00\x00\x01"
            + bytes([len(q_bytes)])
            + q_bytes
            + b"\x01\x00"
            + aff_buf
            + b"\x00\x00\x00\x01"
            + bytes([cat])
            + b"\x01\x00"
        )
        desc = q_clean + (f" ({', '.join(aff_desc)})" if aff_desc else "")
        return pkt, desc

    def record_user_hdb_0x80(self, slot_key: str, raw: bytes) -> None:
        """Ghi nhớ gói SEND 0x80 0x01 do chính người chơi gửi để tự khôi phục đúng màn hình xem chợ sau khi Canh Chợ quét nền."""
        if not raw or len(raw) < 4 or raw[0] != 0x80 or raw[1] != 0x01:
            return
        now = time.monotonic()
        # Lọc bỏ các gói 0x80 do chính tool vừa gửi nền (trong 2.5s gần nhất)
        sent_q = self._tool_sent_0x80.get(slot_key)
        if sent_q:
            fresh = [(ts, b) for (ts, b) in sent_q if (now - ts) <= 2.5]
            matched_idx = -1
            for i, (_ts, b) in enumerate(fresh):
                if b == raw:
                    matched_idx = i
                    break
            if matched_idx >= 0:
                fresh.pop(matched_idx)
                self._tool_sent_0x80[slot_key] = fresh
                return
            self._tool_sent_0x80[slot_key] = fresh
        self._user_last_hdb_0x80[slot_key] = (bytes(raw), now)

    def _slot_to_key(self, sl: Any) -> str:
        """Ánh xạ an toàn GameSlotWidget -> 'G{g+1}S{s+1}' qua context.get_groups() (không giả định thuộc tính group_idx)."""
        if sl is None:
            return ""
        try:
            for g_idx, grp in enumerate(self.context.get_groups()):
                for s_idx, cand in enumerate(getattr(grp, "slots", [])):
                    if cand is sl:
                        return f"G{g_idx + 1}S{s_idx + 1}"
        except Exception as _exc:
            log_suppressed("market_scanner._slot_to_key", _exc)
        s_i = getattr(sl, "slot_index", None)
        return f"G1S{int(s_i) + 1}" if s_i is not None else ""

    def _send_hdb_0x80_bg(self, sl: Any, pkt: bytes) -> None:
        """Gửi gói 0x80 nền có đánh dấu để record_user_hdb_0x80 không ghi đè màn hình đang xem của người chơi."""
        if sl is None or not sl.is_open:
            return
        sk = self._slot_to_key(sl)
        now = time.monotonic()
        if sk:
            q = self._tool_sent_0x80.setdefault(sk, [])
            q[:] = [(ts, b) for (ts, b) in q if (now - ts) <= 3.0]
            q.append((now, bytes(pkt)))
        sl.send_ws_bytes(pkt)

    def _tick_watch_scan(self) -> None:
        if not bool(self.cfg.get("watch_enabled", False)):
            return
        wl = self.cfg.get("watchlist", [])
        want_red = bool(self.cfg.get("watch_red_runes", False))
        want_phu = bool(self.cfg.get("watch_talismans", False))
        want_th = bool(self.cfg.get("watch_essences", False))
        active_gfilters = [r for r in self._gear_filters if r.get("enabled", True)]
        open_slots = self.context.get_open_slots()
        if (wl or want_red or want_phu or want_th or active_gfilters) and open_slots:
            now = time.monotonic()
            # Ưu tiên chọn 1 acc KHÔNG đang mở Hoán Bảo Đài xem đồ (để không làm nhảy màn hình acc bạn đang lướt chợ!)
            sl = open_slots[0]
            for cand in open_slots:
                csk = self._slot_to_key(cand)
                u_rec = self._user_last_hdb_0x80.get(csk) if csk else None
                if u_rec is None or (now - u_rec[1]) > 180.0:
                    sl = cand
                    break
            sl_sk = self._slot_to_key(sl)
            sent_any_0x80 = False
            # 1. Quét Sàn đặt lệnh (0x1a 04 -> 0x73 04: Phù, Đá, Dược, Tinh Hoa...)
            if wl or want_phu or want_th:
                sl.send_ws_bytes(b"\x1a\x04\x00\x00")
            delay_ms = 550
            # 2. Nếu tick '🔴 Linh Văn Đỏ' -> 1 gói 0x80 cat=0x08 sort=0x02 (Mới đăng nhất!) để không bao giờ sót viên đắt mới treo!
            if want_red:
                pkt_red = b"\x80\x01\x00\x00\x00\x00\x01\x00\x01\x00\x00\x00\x02\x00\x01\x08\x01\x00"
                QTimer.singleShot(delay_ms, lambda s=sl, b=pkt_red: self._send_hdb_0x80_bg(s, b))
                delay_ms += 650
                sent_any_0x80 = True
            # 2b. Nếu có Bộ Lọc Trang Bị đang bật -> 1 gói siêu nhẹ cat=0x02, sort=0x02 (Mới đăng nhất), bỏ qua Đồ Đỏ!
            if active_gfilters:
                pkt_eq_new = b"\x80\x01\x00\x00\x00\x00\x01\x00\x01\x00\x00\x00\x02\x00\x01\x02\x01\x00"
                QTimer.singleShot(delay_ms, lambda s=sl, b=pkt_eq_new: self._send_hdb_0x80_bg(s, b))
                delay_ms += 650
                sent_any_0x80 = True
            self._mkt_catch_log(
                "HDB_SCAN",
                f"slot={sl_sk} red={int(want_red)} eq_filters={len(active_gfilters)} wl={len(wl)}",
            )
            # 3. Quét Sạp cá nhân (0x80 01 -> 0x81 01) cho các món lẻ không nằm trên Sàn
            for entry in wl:
                iid = int(entry.get("id", 0) or 0)
                nm = str(entry.get("name", "")).strip()
                if want_red and 7700 <= iid <= 7799:
                    continue
                if nm and (iid == 0 or iid not in self._last_0x73_ids):
                    pkt = self._build_stall_search_0x80(nm)
                    QTimer.singleShot(delay_ms, lambda s=sl, b=pkt: self._send_hdb_0x80_bg(s, b))
                    delay_ms += 650
                    sent_any_0x80 = True
            # 4. KHÔI PHỤC NGUYÊN HIỆN TRẠNG XEM CHỢ: nếu vừa gửi 0x80 trên acc bạn đang lướt HĐB -> tự phát lại đúng lệnh tìm kiếm cuối của bạn!
            if sent_any_0x80:
                u_rec = self._user_last_hdb_0x80.get(sl_sk)
                if u_rec is not None and (now - u_rec[1]) <= 600.0:
                    restore_pkt = u_rec[0]
                    QTimer.singleShot(delay_ms + 150, lambda s=sl, b=restore_pkt: self._send_hdb_0x80_bg(s, b))
        self._schedule_next_watch()

    def _check_watchlist_0x73(self, enriched: List[dict]) -> None:
        self._last_0x73_ids = {int(x["item_id"]) for x in enriched}
        wl = self.cfg.get("watchlist", [])
        want_phu = bool(self.cfg.get("watch_talismans", False))
        want_th = bool(self.cfg.get("watch_essences", False))
        if not (wl or want_phu or want_th):
            return
        by_id = {int(x["item_id"]): x for x in enriched}
        by_name = {str(x["name"]).lower(): x for x in enriched}
        alerted_ids: Set[int] = set()

        def _eval_0x73_item(rec: dict, max_price: int, tag_prefix: str = "🛒") -> None:
            rid = int(rec["item_id"])
            if rid in alerted_ids:
                return
            aq = int(rec["ask_qty"])
            ap = int(rec["ask_price"])
            prev_q, prev_p = self._prev_ask_state.get(rid, (0, 0))
            self._prev_ask_state[rid] = (aq, ap)
            if aq > 0 and ap > 0 and (max_price <= 0 or ap <= max_price):
                if prev_q == 0 or aq > prev_q or (prev_p > 0 and ap < prev_p):
                    alerted_ids.add(rid)
                    det = f"{rec['name']}: đang treo bán {ap:,} LT (SL {aq})".replace(",", ".")
                    self.market_alert_triggered.emit(
                        f"mkt_{rid}", f"{tag_prefix} {rec['name']} {_fmt_price(ap)}", "🛒 Có hàng trên Chợ!", det, 1
                    )

        for entry in wl:
            iid = int(entry.get("id", 0) or 0)
            nm = str(entry.get("name", ""))
            mp = int(entry.get("max_price", 0) or 0)
            rec = by_id.get(iid) if iid > 0 else by_name.get(nm.lower())
            if rec is not None:
                _eval_0x73_item(rec, mp)

        if want_phu or want_th:
            for rec in enriched:
                nm_low = str(rec["name"]).lower()
                if want_phu and nm_low.startswith("phù "):
                    _eval_0x73_item(rec, 0, "📜")
                elif want_th and nm_low.startswith("tinh hoa "):
                    _eval_0x73_item(rec, 0, "💎")

    def _update_gear_filter_btn_label(self) -> None:
        if not hasattr(self, "btn_gear_filter"):
            return
        on_cnt = sum(1 for r in self._gear_filters if r.get("enabled", True))
        self.btn_gear_filter.setText(f"🎯 Lọc Đồ ({on_cnt})")

    def _open_gear_filter_dialog(self) -> None:
        dlg = GearFilterDialog(self._gear_filters, self)
        if dlg.exec():
            self._gear_filters = dlg.get_rules()
            save_gear_filters(self._gear_filters)
            self._seen_stall_lids.clear()
            self._bazaar_alerted.clear()
            self._update_gear_filter_btn_label()
            on_cnt = sum(1 for r in self._gear_filters if r.get("enabled", True))
            self.context.log("Chợ", f"🎯 Đã lưu Bộ Lọc Trang Bị ({on_cnt}/{len(self._gear_filters)} quy tắc đang bật).")

    def _append_hit_row(
        self,
        text: str,
        tooltip: str = "",
        color: str = "#f0f6fc",
        hit_data: Optional[dict] = None,
    ) -> None:
        if not hasattr(self, "hits_list"):
            return
        ts = datetime.now().strftime("%H:%M")
        it = QListWidgetItem(f"[{ts}] {text}")
        it.setForeground(QColor(color))
        rich_tip = ""
        if hit_data is not None:
            it.setData(Qt.ItemDataRole.UserRole, dict(hit_data))
            meta_s = str(hit_data.get("meta") or "")
            item_nm = str(hit_data.get("item_name") or "")
            if meta_s.startswith("B") or "~B" in meta_s:
                gear = parse_full_gear(meta_s, item_nm)
                if gear is not None:
                    pr = int(hit_data.get("price", 0) or 0)
                    unit_lbl = str(hit_data.get("unit_lbl") or "LT")
                    pr_txt = f"{pr:,} {unit_lbl}".replace(",", ".") if pr > 0 else ""
                    src = str(hit_data.get("source") or "")
                    if src == "bazaar":
                        src_txt = f"Chợ Trời · Sạp #{hit_data.get('stall_id', 0)} ({hit_data.get('seller', '')} · {hit_data.get('dir_str', '')})"
                    else:
                        src_txt = f"Hoán Bảo Đài · Mã #{hit_data.get('lid', 0)}"
                    card_html = render_gear_card_html(
                        gear,
                        price_text=pr_txt,
                        source_text=src_txt,
                        rule_name=str(hit_data.get("rule_name") or ""),
                    )
                    rich_tip = f"<html><body><div style='min-width:265px;'>{card_html}</div></body></html>"
        if rich_tip:
            it.setToolTip(rich_tip)
        elif tooltip:
            it.setToolTip(tooltip)
        self.hits_list.insertItem(0, it)
        while self.hits_list.count() > 80:
            self.hits_list.takeItem(self.hits_list.count() - 1)

    def _on_clear_hits(self) -> None:
        """Dọn danh sách Lọc Đồ & reset toàn bộ cache đã thấy của Chợ để lượt quét kế tiếp báo lại đủ cả món cũ lẫn mới."""
        if hasattr(self, "hits_list"):
            self.hits_list.clear()
        self._seen_stall_lids.clear()
        self._bazaar_alerted.clear()
        self._bazaar_icon_alerted.clear()
        self._bazaar_scanned_ts.clear()
        self._mkt_catch_log("CLEAR_HITS", "Reset _seen_stall_lids, _bazaar_alerted, _bazaar_icon_alerted, _bazaar_scanned_ts")
        # Nếu đang có acc ở Chợ Trời -> quét lại 1 lượt Icon sạp ngay lập tức
        self._tick_bazaar_icon_scan()

    def _render_autobuy_history(self) -> None:
        if not hasattr(self, "autobuy_list"):
            return
        self.autobuy_list.clear()
        for rec in self.cfg.get("autobuy_history", [])[:60]:
            if not isinstance(rec, dict):
                continue
            it = QListWidgetItem(str(rec.get("text") or ""))
            it.setForeground(QColor(str(rec.get("color") or "#c9d1d9")))
            tip = str(rec.get("tooltip") or "")
            if tip:
                it.setToolTip(tip)
            self.autobuy_list.addItem(it)

    def _append_autobuy_history(self, text: str, color: str = "#c9d1d9", tooltip: str = "") -> None:
        ts = datetime.now().strftime("%H:%M")
        line = f"[{ts}] {text}"
        hist = list(self.cfg.get("autobuy_history", []) or [])
        hist.insert(0, {"text": line, "color": color, "tooltip": tooltip or line})
        self.cfg["autobuy_history"] = hist[:60]
        self.context.save_module_config(self.module_id, self.cfg)
        if hasattr(self, "autobuy_list"):
            it = QListWidgetItem(line)
            it.setForeground(QColor(color))
            it.setToolTip(tooltip or line)
            self.autobuy_list.insertItem(0, it)
            while self.autobuy_list.count() > 60:
                self.autobuy_list.takeItem(self.autobuy_list.count() - 1)

    def _on_clear_autobuy_history(self) -> None:
        self.cfg["autobuy_history"] = []
        self._autobuy_miss_seen.clear()
        self.context.save_module_config(self.module_id, self.cfg)
        if hasattr(self, "autobuy_list"):
            self.autobuy_list.clear()

    def _on_locate_selected_hit(self) -> None:
        """1-click tìm ngay món đang chọn (hoặc món mới nhất) trực tiếp trong game!"""
        if not hasattr(self, "hits_list") or self.hits_list.count() == 0:
            self.context.log("Chợ", "⚠ Chưa có kèo nào trong danh sách để tìm.")
            return
        it = self.hits_list.currentItem() or self.hits_list.item(0)
        if it is None:
            return
        hd = it.data(Qt.ItemDataRole.UserRole)
        if not isinstance(hd, dict):
            self.context.log("Chợ", "⚠ Kèo này không có dữ liệu định vị.")
            return
        open_slots = self.context.get_open_slots()
        if not open_slots:
            self.context.log("Chợ", "⚠ Chưa có cửa sổ game nào đang mở.")
            return

        src = str(hd.get("source") or "hdb")
        if src == "bazaar":
            sid = int(hd.get("stall_id", 0) or 0)
            if sid <= 0:
                return
            # Ưu tiên acc đang đứng ở Chợ Trời (Map 82)
            target_sl = open_slots[0]
            found_m82 = False
            for g_idx, grp in enumerate(self.context.get_groups()):
                for s_idx, sl in enumerate(getattr(grp, "slots", [])):
                    if not getattr(sl, "is_open", False):
                        continue
                    sk = f"G{g_idx + 1}S{s_idx + 1}"
                    st = self.context.decoder.characters.get(sk)
                    if st is not None and int(st.map_id) == 82:
                        target_sl = sl
                        found_m82 = True
                        break
                if found_m82:
                    break
            target_sl.send_ws_bytes(b"\x15\xf8\x07\x01" + encode_zigzag_varint(sid))
            self.context.log(
                "Chợ Trời",
                f"🔍 1-Click mở thẳng Sạp #{sid} ({hd.get('seller', '')}) trên {target_sl.display_name}!",
            )
            return

        # Hoán Bảo Đài: gửi gói SEND 0x80 0x01 lọc chuẩn Tên + 2 dòng chính + đúng tab (Trang bị / Khảm LV / LVĐ)
        item_nm = str(hd.get("item_name") or "")
        meta_s = str(hd.get("meta") or "")
        is_red = bool(hd.get("is_red_rune", False))
        pkt, desc = self._build_hdb_locate_0x80(item_nm, meta_s, is_red_rune=is_red)
        # Ưu tiên acc đang chọn ở combo Tự mua (nếu đang mở), không thì lấy acc đầu tiên
        buyer_sl, _buyer_sk = self._find_buyer_slot()
        target_sl = buyer_sl if (buyer_sl is not None and getattr(buyer_sl, "is_open", False)) else open_slots[0]
        target_sl.send_ws_bytes(pkt)
        self.context.log(
            "Lọc Đồ",
            f"🔍 1-Click lọc thẳng trên Hoán Bảo Đài ({target_sl.display_name}): {desc} — mở/nhìn bảng HĐB để thấy ngay!",
        )

    def _get_my_account_names(self) -> Set[str]:
        """Tập tên (lowercase) của toàn bộ các nhân vật của chính bạn để tuyệt đối không báo nhầm sạp của mình."""
        names: Set[str] = set()
        for gw in self.context.get_groups():
            for sl in gw.slots:
                nm = str(getattr(sl, "display_name", "") or "").strip()
                if nm and not nm.startswith("Nhóm "):
                    names.add(nm.lower())
        return names

    def record_my_hdb_listings(self, listings: List[dict]) -> None:
        """Ghi nhận toàn bộ listing_id đang treo trên sạp HBĐ của chính các acc mình để loại trừ khỏi báo kèo ngon."""
        for it in listings or []:
            lid = int(it.get("listing_id", 0) or 0)
            if lid > 0:
                self._my_hdb_lids.add(lid)
        if len(self._my_hdb_lids) > 2000:
            self._my_hdb_lids = set(list(self._my_hdb_lids)[-1000:])

    def update_stall_listings(self, listings: List[dict]) -> None:
        """Nhận kết quả Sạp cá nhân (RECV 0x81 01) -> báo ngay nếu khớp Watchlist / '🔴 Linh Văn Đỏ' / PoE Gear Filter, và tự mua LVĐ nếu bật."""
        wl = self.cfg.get("watchlist", [])
        want_red = bool(self.cfg.get("watch_red_runes", False))
        auto_buy = bool(self.cfg.get("auto_buy_enabled", False))
        active_gfilters = [r for r in self._gear_filters if r.get("enabled", True)]
        if (not wl and not want_red and not active_gfilters) or not listings:
            return
        keep_lt = int(self.cfg.get("auto_buy_keep_lt", 0) or 0)
        batch_g_hits: List[Tuple[int, str, int, str, str, str]] = []  # (lid, item_nm, pr, unit_short, rule_name, det)
        for it in listings:
            lid = int(it.get("listing_id", 0) or 0)
            iid = int(it.get("item_id", 0) or 0)
            pr = int(it.get("price", 0) or 0)
            flag = int(it.get("flag", -1) if it.get("flag") is not None else -1)
            is_lt = (flag == 0)
            is_tt = (flag > 0)
            unit_lbl = "LT" if is_lt else ("Tiên Thạch" if is_tt else f"Tiền #{flag}")
            unit_short = "LT" if is_lt else ("TT" if is_tt else f"#{flag}")
            if lid <= 0 or lid in getattr(self, "_my_hdb_lids", set()):
                continue
            item_nm = self._item_names.get(iid, f"Item #{iid}")
            # 1. Khớp Watchlist món lẻ (giá trần mp luôn tính theo Linh Thạch!)
            matched_wl = False
            for entry in wl:
                w_id = int(entry.get("id", 0) or 0)
                w_nm = str(entry.get("name", "")).lower()
                mp = int(entry.get("max_price", 0) or 0)
                if (w_id > 0 and w_id == iid) or (w_nm and w_nm in item_nm.lower()):
                    if not is_lt:
                        # Treo bằng Tiên Thạch (flag != 0): TUYỆT ĐỐI không so với giá trần LT và không tự mua!
                        if lid not in self._seen_stall_lids:
                            self._seen_stall_lids.add(lid)
                            det = (
                                f"[Sạp · {unit_lbl}] {item_nm}: đang bán {pr:,} {unit_lbl} (mã #{lid}) — bỏ qua tự mua"
                            ).replace(",", ".")
                            self.context.log("Canh Chợ", f"💎 {det}")
                            if mp <= 0:
                                self.market_alert_triggered.emit(
                                    f"mkt_{iid}",
                                    f"💎 {item_nm} {pr:,} {unit_short}".replace(",", "."),
                                    f"💎 Có hàng Sạp ({unit_lbl})!",
                                    det,
                                    1,
                                )
                        matched_wl = True
                        break
                    if mp <= 0 or pr <= mp:
                        if lid not in self._seen_stall_lids:
                            self._seen_stall_lids.add(lid)
                            det = f"[Sạp] {item_nm}: đang bán {pr:,} LT (mã #{lid})".replace(",", ".")
                            self.market_alert_triggered.emit(
                                f"mkt_{iid}", f"🛒 {item_nm} {_fmt_price(pr)}", "🛒 Có hàng Sạp cá nhân!", det, 1
                            )
                        # TỰ MUA LINH VĂN ĐỎ: khóa cứng 7700..7799, CHỈ mua Linh Thạch (flag==0), BẮT BUỘC có giá trần > 0!
                        if (
                            auto_buy
                            and (7700 <= iid <= 7799)
                            and is_lt
                            and flag == 0
                            and mp > 0
                            and 0 < pr <= mp
                            and lid not in self._bought_lids
                        ):
                            buyer_sl, buyer_sk = self._find_buyer_slot()
                            if buyer_sl is None:
                                miss_msg = f"⚠ Thấy {item_nm} giá {pr:,} LT (mã #{lid}) nhưng acc mua [{buyer_sk or 'chưa chọn'}] chưa mở!".replace(",", ".")
                                self.context.log("Chợ", miss_msg)
                                if (lid, "no_slot") not in self._autobuy_miss_seen:
                                    self._autobuy_miss_seen.add((lid, "no_slot"))
                                    self._append_autobuy_history(
                                        f"⚠ Chưa mở acc mua: {item_nm} · {_fmt_price(pr)} LT",
                                        "#d29922",
                                        miss_msg,
                                    )
                            else:
                                cur_lt = self._slot_lt.get(buyer_sk)
                                pending_reserved = sum(
                                    int(p.get("price", 0) or 0) for p in self._prune_pending_buys(buyer_sk)
                                )
                                if keep_lt > 0 and cur_lt is None:
                                    miss_msg = f"⚠ Chặn tự mua {item_nm} ({pr:,} LT) — chưa đồng bộ số dư Linh Thạch của [{buyer_sl.display_name}] để kiểm tra Giữ LT ({keep_lt:,}).".replace(",", ".")
                                    self.context.log("Chợ", miss_msg)
                                    if (lid, "no_lt_sync") not in self._autobuy_miss_seen:
                                        self._autobuy_miss_seen.add((lid, "no_lt_sync"))
                                        self._append_autobuy_history(
                                            f"⚠ Chưa đọc LT ({buyer_sl.display_name}): {item_nm} · {_fmt_price(pr)} LT",
                                            "#d29922",
                                            miss_msg,
                                        )
                                elif cur_lt is not None and (cur_lt - pending_reserved) < pr:
                                    miss_msg = f"⚠ Bỏ qua {item_nm} giá {pr:,} LT — không đủ Linh Thạch (hiện có {cur_lt:,}, đang chờ mua {pending_reserved:,}).".replace(",", ".")
                                    self.context.log("Chợ", miss_msg)
                                    if (lid, "low_lt") not in self._autobuy_miss_seen:
                                        self._autobuy_miss_seen.add((lid, "low_lt"))
                                        self._append_autobuy_history(
                                            f"💸 Thiếu LT: {item_nm} · {_fmt_price(pr)} LT (có {_fmt_price(cur_lt)} LT)",
                                            "#ff7b72",
                                            miss_msg,
                                        )
                                elif keep_lt > 0 and cur_lt is not None and (cur_lt - pending_reserved - pr) < keep_lt:
                                    avail_lt = cur_lt - pending_reserved
                                    miss_msg = f"⚠ Bỏ qua {item_nm} giá {pr:,} LT — không đủ ngưỡng Giữ LT ({keep_lt:,}, khả dụng {avail_lt:,}).".replace(",", ".")
                                    self.context.log("Chợ", miss_msg)
                                    if (lid, "keep_lt") not in self._autobuy_miss_seen:
                                        self._autobuy_miss_seen.add((lid, "keep_lt"))
                                        self._append_autobuy_history(
                                            f"🛡 Giữ tối thiểu: {item_nm} · {_fmt_price(pr)} LT (dư {_fmt_price(avail_lt)} LT)",
                                            "#f2cc60",
                                            miss_msg,
                                        )
                                else:
                                    self._bought_lids.add(lid)
                                    pkt_buy = self._build_stall_buy_0x15(lid, pr, 0)
                                    self._pending_buy.setdefault(buyer_sk, []).append(
                                        {
                                            "lid": lid,
                                            "iid": iid,
                                            "name": item_nm,
                                            "price": pr,
                                            "ts": time.monotonic(),
                                        }
                                    )
                                    ver = get_verifier()
                                    ver.begin(
                                        "MARKET_BUY",
                                        str(lid),
                                        buyer_sl.display_name,
                                        detail=f"MATCH {item_nm} (#{iid}) @ {pr} LT <= {mp}",
                                        timeout_sec=15.0,
                                        meta={"slot_key": buyer_sk, "iid": iid, "name": item_nm, "price": pr, "lid": lid},
                                    )
                                    buyer_sl.send_ws_bytes(pkt_buy)
                                    ver.step("MARKET_BUY", str(lid), "SENT_15_DA_01_03")
                                    msg = f"🛒 Gửi lệnh mua {item_nm} giá {pr:,} LT (mã #{lid}) bằng [{buyer_sl.display_name}]...".replace(",", ".")
                                    self._append_autobuy_history(
                                        f"🛒 Gửi mua ({buyer_sl.display_name}): {item_nm} · {_fmt_price(pr)} LT",
                                        "#ffa657",
                                        msg,
                                    )
                                    self.context.log("Chợ", msg)
                                    self.context.show_toast("🛒 Tự mua Linh Văn Đỏ", msg, accent_color="#ffa657", timeout_ms=6000)
                        matched_wl = True
                    break
            # 2. Khớp nhóm '🔴 Toàn bộ Linh Văn Đỏ' (CHỈ theo đúng dải ID 7700..7799)
            if (not matched_wl) and want_red and (7700 <= iid <= 7799) and lid not in self._seen_stall_lids:
                self._seen_stall_lids.add(lid)
                if is_lt:
                    det = f"[Linh Văn Đỏ] {item_nm}: đang bán {pr:,} LT (mã #{lid})".replace(",", ".")
                    self._append_hit_row(
                        f"[HĐB] 🔴 {item_nm} · {_fmt_price(pr)} LT",
                        det,
                        "#ff7b72",
                        hit_data={
                            "source": "hdb",
                            "lid": lid,
                            "item_id": iid,
                            "item_name": item_nm,
                            "price": pr,
                            "unit_lbl": "LT",
                            "meta": str(it.get("meta") or ""),
                            "is_red_rune": True,
                        },
                    )
                    self.market_alert_triggered.emit(
                        "mkt_red_rune", f"🔴 {item_nm} {_fmt_price(pr)}", "🔴 Linh Văn Đỏ mới trên Chợ!", det, 1
                    )
                else:
                    det = (
                        f"[Linh Văn Đỏ · {unit_lbl}] {item_nm}: đang bán {pr:,} {unit_lbl} (mã #{lid}) — bỏ qua tự mua"
                    ).replace(",", ".")
                    self.context.log("Canh Chợ", f"💎 {det}")
            # 3. Khớp Bộ Lọc Trang Bị Nâng Cao kiểu PoE Trade (CHỈ đồ thường 'B...'; bỏ qua Đồ Đỏ / Truyền Kỳ 'U...~B...' vì mặc định full C5!)
            meta_s = str(it.get("meta") or "")
            is_normal_gear = meta_s.startswith("B")
            if active_gfilters and is_normal_gear and lid not in self._seen_stall_lids:
                # Nếu bán bằng Tiên Thạch (is_lt=False), chỉ áp dụng các rule KHÔNG đặt giá trần LT (max_price <= 0)
                g_rules_cand = (
                    active_gfilters
                    if is_lt
                    else [r for r in active_gfilters if int(r.get("max_price", 0) or 0) <= 0]
                )
                g_hits = evaluate_all_rules(meta_s, item_nm, pr, g_rules_cand) if g_rules_cand else []
                if g_hits:
                    self._seen_stall_lids.add(lid)
                    h0 = g_hits[0]
                    pr_txt = f"{pr:,} {unit_lbl}".replace(",", ".")
                    det = f"[HĐB · {h0['rule_name']}] {item_nm} ({pr_txt}) · {h0['summary']} (mã #{lid})"
                    self._append_hit_row(
                        f"[HĐB] 🎯 {item_nm} · {_fmt_price(pr)} {unit_short} · {h0['rule_name']}",
                        det,
                        "#d2a8ff",
                        hit_data={
                            "source": "hdb",
                            "lid": lid,
                            "item_id": iid,
                            "item_name": item_nm,
                            "price": pr,
                            "unit_lbl": unit_lbl,
                            "meta": meta_s,
                            "rule_name": str(h0["rule_name"]),
                        },
                    )
                    self.context.log("Lọc Đồ", f"🎯 {det}")
                    batch_g_hits.append((lid, item_nm, pr, unit_short, str(h0["rule_name"]), det))

        # Gộp toàn bộ thông báo đồ ngon ở HBĐ thành 1 trường duy nhất ('HBĐ'), stack theo số lượng — chi tiết đã có trong tab Chợ
        if batch_g_hits:
            if hasattr(self, "_mkt_catch_log"):
                self._mkt_catch_log("HDB_0x81_HIT", f"listings={len(listings)} gfilter_hits={len(batch_g_hits)}")
            self.market_alert_triggered.emit(
                "mkt_good_hdb",
                "🎯 HBĐ",
                "🎯 HBĐ",
                "Xem chi tiết món tại tab 📈 Chợ.",
                len(batch_g_hits),
            )
        elif hasattr(self, "_mkt_catch_log"):
            self._mkt_catch_log("HDB_0x81", f"listings={len(listings)} gfilter_hits=0")

    def _request_market_scan(self) -> None:
        """Gửi SEND 0x1a 04 00 00 qua 1 ô đang mở để lấy toàn bộ bảng tổng hợp Chợ."""
        open_slots = self.context.get_open_slots()
        if not open_slots:
            self.context.log("Chợ", "⚠ Chưa có cửa sổ game nào đang mở để quét Chợ.")
            return
        open_slots[0].send_ws_bytes(b"\x1a\x04\x00\x00")
        self.lbl_info.setText("⏳ Đang tải dữ liệu Chợ...")

    def update_market_summary(self, raw_items: List[dict]) -> None:
        enriched = []
        for it in raw_items:
            iid = it["item_id"]
            ap = it["ask_price"]
            aq = it["ask_qty"]
            bp = it["bid_price"]
            bq = it["bid_qty"]
            vol = it["vol"]
            spread_pct = ((ap - bp) * 100.0 / bp) if (ap > 0 and bp > 0 and ap > bp) else 0.0
            enriched.append(
                {
                    "item_id": iid,
                    "name": self._item_names.get(iid, f"Item #{iid}"),
                    "ask_price": ap,
                    "ask_qty": aq,
                    "bid_price": bp,
                    "bid_qty": bq,
                    "avg_price": it["avg_price"],
                    "vol": vol,
                    "spread_pct": spread_pct,
                    "demand_val": bq * bp,
                }
            )
        self._items = enriched
        for it in enriched:
            iid = int(it.get("item_id", 0) or 0)
            if iid > 0 and not (20000 <= iid <= 29999):
                p_ref = int(it.get("avg_price", 0) or it.get("ask_price", 0) or it.get("bid_price", 0) or 0)
                if p_ref > 0:
                    self._price_by_id[iid] = p_ref
        ts = datetime.now().strftime("%H:%M:%S")
        self.lbl_info.setText(f"✔ {len(enriched)} món · {ts}")
        self._render_active_bids()

        price_map = {
            x["item_id"]: {
                "bid_price": x["bid_price"],
                "bid_qty": x["bid_qty"],
                "ask_price": x["ask_price"],
                "ask_qty": x["ask_qty"],
                "avg_price": x["avg_price"],
                "vol": x["vol"],
            }
            for x in enriched
        }
        try:
            cache_p = Path(self.context.config.base_dir) / "memory" / "market_cache.json"
            cache_p.parent.mkdir(parents=True, exist_ok=True)
            cache_p.write_text(
                json.dumps({"updated_at": ts, "prices": {str(k): v for k, v in price_map.items()}}, ensure_ascii=False),
                encoding="utf-8",
            )
            # Lưu lịch sử giá cầu mua (memory/market_bid_history.json) tối đa 1 snapshot/10 phút, giữ 120 mốc gần nhất
            import time as _time

            now_s = _time.time()
            if now_s - self._last_hist_save_ts >= 600.0:
                self._last_hist_save_ts = now_s
                hist_p = Path(self.context.config.base_dir) / "memory" / "market_bid_history.json"
                hist_data = []
                if hist_p.exists():
                    try:
                        loaded = json.loads(hist_p.read_text(encoding="utf-8"))
                        if isinstance(loaded, list):
                            hist_data = loaded
                    except Exception:
                        hist_data = []
                bids_snap = {
                    str(x["item_id"]): {
                        "n": x["name"],
                        "b": x["bid_price"],
                        "bq": x["bid_qty"],
                        "a": x["ask_price"],
                        "v": x["vol"],
                    }
                    for x in enriched
                    if x["bid_price"] > 0
                }
                if bids_snap:
                    hist_data.append(
                        {"ts": datetime.now().isoformat(timespec="minutes"), "bids": bids_snap}
                    )
                    if len(hist_data) > 120:
                        hist_data = hist_data[-120:]
                    hist_p.write_text(
                        json.dumps(hist_data, ensure_ascii=False, separators=(",", ":")),
                        encoding="utf-8",
                    )
        except Exception as _exc:
            log_suppressed('market_scanner.update_market_summary', _exc)
        self.market_updated.emit(price_map, ts)
        self._check_watchlist_0x73(enriched)

    def _render_active_bids(self) -> None:
        """Hiển thị toàn bộ món đang có người đặt mua (bid_qty > 0 & bid_price > 0) trên Hoán Bảo Đài, xếp giá từ Cao -> Thấp."""
        if not hasattr(self, "bids_list"):
            return
        q = self.ed_bid_search.text().strip().lower() if hasattr(self, "ed_bid_search") else ""
        src_items = self._items
        # Nếu mới mở app chưa quét, nạp tạm từ market_cache.json để xem ngay
        if not src_items:
            try:
                cp = Path(self.context.config.base_dir) / "memory" / "market_cache.json"
                if cp.exists():
                    raw_p = json.loads(cp.read_text(encoding="utf-8")).get("prices", {})
                    if isinstance(raw_p, dict):
                        tmp: List[dict] = []
                        for k_id, v in raw_p.items():
                            if not isinstance(v, dict):
                                continue
                            try:
                                iid = int(k_id)
                            except Exception:
                                continue
                            tmp.append(
                                {
                                    "item_id": iid,
                                    "name": self._item_names.get(iid, f"Item #{iid}"),
                                    "bid_price": int(v.get("bid_price", 0) or 0),
                                    "bid_qty": int(v.get("bid_qty", 0) or 0),
                                    "ask_price": int(v.get("ask_price", 0) or 0),
                                    "ask_qty": int(v.get("ask_qty", 0) or 0),
                                    "avg_price": int(v.get("avg_price", 0) or 0),
                                    "vol": int(v.get("vol", 0) or 0),
                                }
                            )
                        src_items = tmp
            except Exception as _exc:
                log_suppressed("market_scanner._render_active_bids", _exc)

        rows = [
            x
            for x in src_items
            if int(x.get("bid_qty", 0) or 0) > 0
            and int(x.get("bid_price", 0) or 0) > 0
            and (not q or q in str(x.get("name", "")).lower())
        ]
        rows.sort(key=lambda x: (-int(x.get("bid_price", 0) or 0), -int(x.get("bid_qty", 0) or 0)))

        if hasattr(self, "lbl_bids_hdr"):
            self.lbl_bids_hdr.setText(f"💰 Đang đặt mua ({len(rows)} · Cao → Thấp):")

        self.bids_list.setUpdatesEnabled(False)
        try:
            self.bids_list.clear()
            for x in rows[:250]:
                bp = int(x["bid_price"])
                bq = int(x["bid_qty"])
                ap = int(x.get("ask_price", 0) or 0)
                aq = int(x.get("ask_qty", 0) or 0)
                nm = str(x["name"])
                out_tag = " 🔥" if aq == 0 else ""
                line = f"{_fmt_price(bp)} LT · {nm} (SL {bq}){out_tag}"
                it = QListWidgetItem(line)
                if bp >= 1_000_000:
                    it.setForeground(QColor("#f2cc60"))
                elif bp >= 100_000:
                    it.setForeground(QColor("#56d364"))
                else:
                    it.setForeground(QColor("#c9d1d9"))
                tip = (
                    f"{nm}\n"
                    f"• Giá đặt mua cao nhất: {bp:,} LT (SL {bq})\n"
                    f"• Giá đang bán thấp nhất: {(f'{ap:,} LT (SL {aq})' if aq > 0 else 'HẾT HÀNG')}\n"
                    f"• Giá TB: {int(x.get('avg_price', 0) or 0):,} LT · Vol: {int(x.get('vol', 0) or 0)}"
                ).replace(",", ".")
                it.setToolTip(tip)
                self.bids_list.addItem(it)
        finally:
            self.bids_list.setUpdatesEnabled(True)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._refresh_buyer_combo()

    # ==================== QUÉT CHỢ TRỜI (TỨ HẢI PHƯỜNG THỊ · MAP 82 · RECV 0x9B) ====================

    def _stop_bazaar_walk(self, status_msg: str = "") -> None:
        """Dừng sạch chế độ tự chạy vòng chữ Z quét Chợ Trời (Cách A) và nhả mọi phím di chuyển."""
        was_active = self._bazaar_walk_active
        self._bazaar_walk_active = False
        self._bazaar_scan_timer.stop()
        sl = self._bazaar_scan_slot
        if sl is not None and sl.is_open:
            try:
                sl.release_all_move_keys()
            except Exception as _exc:
                log_suppressed('market_scanner._stop_bazaar_walk', _exc)
            if was_active:
                try:
                    sl.send_ws_bytes(b"\x15\xf8\x07\x01\x01")
                except Exception as _exc:
                    log_suppressed('market_scanner._stop_bazaar_walk', _exc)
        self._bazaar_walk_cur_sid = None
        self._bazaar_scan_queue.clear()
        self.btn_bazaar.setText("🏪 Sạp")
        self.btn_bazaar.setStyleSheet("color: #f2cc60; font-weight: bold;")
        if status_msg:
            self.lbl_info.setText(status_msg)

    def _request_bazaar_scan(self) -> None:
        """Cách A: Tự chạy 1 vòng chữ Z qua toàn bộ sạp đang mở tại Chợ Trời (map 82) để đọc giá & báo kèo."""
        if self._bazaar_walk_active:
            self._stop_bazaar_walk("🏪 Đã dừng quét Chợ Trời.")
            self.context.log("Chợ Trời", "⏹ Đã dừng vòng chạy quét Chợ Trời.")
            return

        # Ưu tiên tuyệt đối acc đang đứng trong Tứ Hải Phường Thị (map 82)
        target_slot = None
        target_sk = ""
        for g_i, gw in enumerate(self.context.get_groups()):
            for s_i, sl in enumerate(gw.slots):
                if not sl.is_open:
                    continue
                sk = f"G{g_i + 1}S{s_i + 1}"
                if self._bazaar_player_map.get(sk) == 82:
                    target_slot = sl
                    target_sk = sk
                    break
            if target_slot is not None:
                break

        if target_slot is None:
            self.lbl_info.setText("⚠ Chưa có acc nào đang đứng ở Chợ Trời (Map 82)!")
            self.context.log("Chợ Trời", "⚠ Hãy đưa ít nhất 1 nhân vật vào Tứ Hải Phường Thị trước khi bấm '🏪 Sạp'!")
            return

        # Làm mới giá Hoán Bảo Đài (0x73) trước để so sánh -15% chính xác
        now = time.monotonic()
        if (now - self._bazaar_hdb_refreshed_ts) >= 20.0 or not self._price_by_id:
            target_slot.send_ws_bytes(b"\x1a\x04\x00\x00")
            self._bazaar_hdb_refreshed_ts = now

        # Lập lộ trình chữ Z (rắn bò) qua 4 hàng × 5 cột để đi quãng đường ngắn nhất
        z_order = [0, 1, 2, 3, 4, 9, 8, 7, 6, 5, 10, 11, 12, 13, 14, 19, 18, 17, 16, 15]
        p_pos = self._bazaar_player_pos.get(target_sk)
        if p_pos is not None and p_pos[1] > 2750.0:
            z_order.reverse()
        if self._bazaar_stalls:
            open_sids = {sid for sid, st in self._bazaar_stalls.items() if int(st.get("icon_count", 0)) > 0}
            queue = [sid for sid in z_order if sid in open_sids]
            if not queue:
                queue = list(z_order)
        else:
            queue = list(z_order)

        # Không xóa _bazaar_alerted khi bấm '🏪 Sạp' (tránh báo trùng món cũ); chỉ xóa khi người dùng bấm nút '🧹' dọn danh sách!
        self._bazaar_scanned_ts.clear()
        self._bazaar_fail_ts.clear()
        self._bazaar_scan_hits = 0
        self._bazaar_scan_done_cnt = 0
        self._bazaar_scan_total_cnt = len(queue)
        self._bazaar_scan_queue = queue
        self._bazaar_walk_retried: Set[int] = set()
        self._bazaar_walk_missed: List[int] = []
        self._bazaar_scan_slot = target_slot
        self._bazaar_scan_slot_key = target_sk
        self._bazaar_walk_cur_sid = None
        self._bazaar_walk_active = True
        self.btn_bazaar.setText("⏹ Dừng Sạp")
        self.btn_bazaar.setStyleSheet("color: #ff7b72; font-weight: bold;")
        self.lbl_info.setText(f"🏪 Đang chạy vòng quét 0/{len(queue)} sạp Chợ Trời...")
        self.context.log(
            "Chợ Trời",
            f"🏪 [{target_slot.display_name}] Bắt đầu tự đi vòng chữ Z quét {len(queue)} sạp tại Tứ Hải Phường Thị...",
        )
        self._bazaar_scan_timer.start()

    def _tick_bazaar_scan(self) -> None:
        if not self._bazaar_walk_active:
            self._bazaar_scan_timer.stop()
            return
        sl = self._bazaar_scan_slot
        sk = self._bazaar_scan_slot_key
        if sl is None or not sl.is_open or self._bazaar_player_map.get(sk) != 82:
            self._stop_bazaar_walk("🏪 Đã dừng quét (nhân vật đã rời Chợ Trời).")
            return

        now = time.monotonic()
        # Lấy sạp tiếp theo nếu chưa có mục tiêu hiện tại
        if self._bazaar_walk_cur_sid is None:
            if not self._bazaar_scan_queue:
                missed = getattr(self, "_bazaar_walk_missed", [])
                if missed:
                    miss_s = ", ".join(f"#{x}" for x in missed)
                    msg = (
                        f"⚠ Quét {self._bazaar_scan_done_cnt}/{self._bazaar_scan_total_cnt} sạp "
                        f"(sót sạp {miss_s}) · +{self._bazaar_scan_hits} kèo mới!"
                    )
                else:
                    msg = (
                        f"🏪 Quét đủ {self._bazaar_scan_done_cnt}/{self._bazaar_scan_total_cnt} sạp (0 sót) "
                        f"· +{self._bazaar_scan_hits} kèo mới!"
                    )
                self._mkt_catch_log("BAZAAR_WALK_DONE", msg)
                self._stop_bazaar_walk(msg)
                self.context.log("Chợ Trời", f"✅ {msg}")
                return
            self._bazaar_walk_cur_sid = self._bazaar_scan_queue.pop(0)
            self._bazaar_walk_start_ts = now
            self._bazaar_walk_open_sent_ts = 0.0
            self._bazaar_walk_open_tries = 0
            self._bazaar_walk_req_dist = 290.0
            self._bazaar_walk_stuck_pos = (0.0, 0.0, now)
            self._bazaar_walk_slide_until = (0.0, 1)

        sid = self._bazaar_walk_cur_sid
        s_xy = _BAZAAR_STALL_XY.get(sid)
        p_pos = self._bazaar_player_pos.get(sk)
        if s_xy is None or p_pos is None:
            self._bazaar_walk_cur_sid = None
            return

        # Timeout an toàn mỗi sạp (9.5s / 6 lần thử); nếu lỡ trượt sẽ tự đưa vào cuối hàng đợi để vét lại 1 lần!
        if (now - self._bazaar_walk_start_ts) >= 9.5 or self._bazaar_walk_open_tries >= 6:
            try:
                sl.release_all_move_keys()
            except Exception as _exc:
                log_suppressed('market_scanner._tick_bazaar_scan', _exc)
            retried = getattr(self, "_bazaar_walk_retried", set())
            if sid not in retried:
                retried.add(sid)
                self._bazaar_walk_retried = retried
                self._bazaar_scan_queue.append(sid)
                self._mkt_catch_log("BAZAAR_WALK_RETRY", f"sid={sid} tries={self._bazaar_walk_open_tries}")
            else:
                missed_l = getattr(self, "_bazaar_walk_missed", [])
                if sid not in missed_l:
                    missed_l.append(sid)
                self._bazaar_walk_missed = missed_l
                self._mkt_catch_log("BAZAAR_WALK_MISS", f"sid={sid} tries={self._bazaar_walk_open_tries}")
            self._bazaar_walk_cur_sid = None
            return

        px, py = p_pos
        sx, sy = float(s_xy[0]), float(s_xy[1])
        dx, dy = sx - px, sy - py
        dist = math.hypot(dx, dy)

        if dist <= self._bazaar_walk_req_dist:
            # Đã vào tầm tương tác sạp -> dừng di chuyển và gửi lệnh đọc sạp
            try:
                sl.release_all_move_keys()
            except Exception as _exc:
                log_suppressed('market_scanner._tick_bazaar_scan', _exc)
            if (now - self._bazaar_walk_open_sent_ts) >= 0.42:
                self._bazaar_walk_open_sent_ts = now
                self._bazaar_walk_open_tries += 1
                self._bazaar_pending_close[sk] = (sid, now + 1.2)
                sl.send_ws_bytes(b"\x15\xf8\x07\x01" + encode_zigzag_varint(sid))
            return

        # Còn xa sạp -> chạy WASD mượt tới (sx, sy), có trượt né nếu vướng quầy & Dash khi xa > 460px
        st_x, st_y, st_t = self._bazaar_walk_stuck_pos
        if st_t <= 0.0 or math.hypot(px - st_x, py - st_y) > 28.0:
            self._bazaar_walk_stuck_pos = (px, py, now)
        elif (now - st_t) >= 1.15:
            prev_side = self._bazaar_walk_slide_until[1]
            new_side = -prev_side if now < self._bazaar_walk_slide_until[0] else prev_side
            self._bazaar_walk_slide_until = (now + 0.9, new_side)
            self._bazaar_walk_stuck_pos = (px, py, now)

        vx, vy = dx, dy
        if now < self._bazaar_walk_slide_until[0]:
            ang = math.atan2(vy, vx) + math.radians(78.0 * self._bazaar_walk_slide_until[1])
            vx, vy = math.cos(ang) * 200.0, math.sin(ang) * 200.0
        vlen = max(1.0, math.hypot(vx, vy))
        ux, uy = vx / vlen, vy / vlen
        try:
            sl.set_move_keys_bg(
                up=(uy < -0.25),
                down=(uy > 0.25),
                left=(ux < -0.25),
                right=(ux > 0.25),
            )
            if (
                dist > 460.0
                and now >= self._bazaar_walk_slide_until[0]
                and (now - self._bazaar_walk_last_dash_ts) >= 1.15
            ):
                self._bazaar_walk_last_dash_ts = now
                sl.tap_dash_bg()
        except Exception as _exc:
            log_suppressed('market_scanner._tick_bazaar_scan', _exc)

    def handle_bazaar_too_far(self, slot_key: str) -> None:
        """Server báo 'Lại gần sạp hơn.' -> thu hẹp bán kính tiếp cận (Cách A) hoặc backoff sạp đó (Cách B)."""
        now = time.monotonic()
        if self._bazaar_walk_active and slot_key == self._bazaar_scan_slot_key and self._bazaar_walk_cur_sid is not None:
            # Đứng hơi xa -> bước sát hơn nữa rồi mở lại
            self._bazaar_walk_req_dist = max(95.0, self._bazaar_walk_req_dist - 85.0)
            self._bazaar_walk_open_sent_ts = 0.0
            self._bazaar_pending_close.pop(slot_key, None)
            return
        pend = self._bazaar_pending_close.pop(slot_key, None)
        if pend is not None:
            self._bazaar_fail_ts[pend[0]] = now

    def handle_bazaar_player_pos(self, slot_key: str, slot: Any, map_id: int, px: float, py: float) -> None:
        """
        Cập nhật vị trí nhân vật trong Chợ Trời (Map 82) & chạy Cách B (tự đọc ngầm khi bạn tự đi ngang gần sạp).
        """
        self._bazaar_player_map[slot_key] = int(map_id)
        self._bazaar_player_pos[slot_key] = (float(px), float(py))

        if int(map_id) != 82:
            if self._bazaar_walk_active and slot_key == self._bazaar_scan_slot_key:
                self._stop_bazaar_walk("🏪 Đã dừng quét (nhân vật đã rời Chợ Trời).")
            if slot_key == self._bz_active_slot_key:
                self._sync_bazaar_live_scanner()
            return

        if not self._bz_active_slot_key:
            self._sync_bazaar_live_scanner()

        # Nếu Cách A đang tự chạy vòng trên acc này -> nhường Cách A điều khiển
        if self._bazaar_walk_active and slot_key == self._bazaar_scan_slot_key:
            return

        now = time.monotonic()
        if (now - self._bazaar_last_passive_ts.get(slot_key, 0.0)) < 0.25:
            return
        self._bazaar_last_passive_ts[slot_key] = now

        # Nếu có sạp auto-peek trước đó bị treo quá 0.5s thì dọn cờ
        pend = self._bazaar_pending_close.get(slot_key)
        if pend is not None:
            if now < pend[1]:
                return
            self._bazaar_pending_close.pop(slot_key, None)

        # Tự nạp giá Hoán Bảo Đài 1 lần nếu chưa có để so sánh giá rẻ -15% ngay cả khi chỉ đi dạo (Cách B)
        if not self._price_by_id and (now - self._bazaar_hdb_refreshed_ts) >= 25.0 and slot is not None and slot.is_open:
            self._bazaar_hdb_refreshed_ts = now
            try:
                slot.send_ws_bytes(b"\x1a\x04\x00\x00")
            except Exception as _exc:
                log_suppressed('market_scanner.handle_bazaar_player_pos', _exc)

        # Cách B: Tìm sạp gần nhất trong bán kính ≤ 300px chưa quét trong 90s gần nhất
        best_sid: Optional[int] = None
        best_d = 300.0
        cand_sids = (
            [sid for sid, st in self._bazaar_stalls.items() if int(st.get("icon_count", 0)) > 0]
            if self._bazaar_stalls
            else list(range(20))
        )
        for sid in cand_sids:
            if (now - self._bazaar_scanned_ts.get(sid, 0.0)) < 90.0:
                continue
            if (now - self._bazaar_fail_ts.get(sid, 0.0)) < 2.5:
                continue
            s_xy = _BAZAAR_STALL_XY.get(sid)
            if s_xy is None:
                continue
            d_s = math.hypot(float(s_xy[0]) - float(px), float(s_xy[1]) - float(py))
            if d_s <= best_d:
                best_d = d_s
                best_sid = sid

        if best_sid is not None and slot is not None and slot.is_open:
            self._bazaar_pending_close[slot_key] = (best_sid, now + 0.55)
            try:
                slot.send_ws_bytes(b"\x15\xf8\x07\x01" + encode_zigzag_varint(best_sid))
            except Exception:
                self._bazaar_pending_close.pop(slot_key, None)

    def handle_bazaar_stalls_list(self, slot_key: str, stalls: List[dict]) -> None:
        """Lưu / cập nhật danh sách sạp tại Chợ Trời (RECV 0x9B 0x00): phân biệt gói full (>=5 sạp) vs gói delta (1-4 sạp)."""
        if not stalls:
            return
        self._bazaar_player_map[slot_key] = 82
        self._mkt_catch_log(
            "0x9B_00",
            f"slot={slot_key} mode={'FULL' if len(stalls) >= 5 else 'DELTA'} stalls={len(stalls)} "
            f"icons={sum(len(st.get('icons') or []) for st in stalls)}",
        )
        if len(stalls) >= 5:
            # Gói danh sách đầy đủ khi vừa bước vào Tứ Hải Phường Thị
            self._bazaar_stalls = {int(st["stall_id"]): dict(st) for st in stalls}
            self._bazaar_scanned_ts.clear()
            self._bazaar_fail_ts.clear()
            open_cnt = sum(1 for st in stalls if int(st.get("icon_count", 0)) > 0)
            self.lbl_info.setText(f"🏪 Chợ Trời: {open_cnt} sạp đang bày (đi ngang tự quét hoặc bấm '🏪 Sạp')")
        else:
            # Gói delta cập nhật 1..4 sạp vừa thay đổi món hàng -> merge vào _bazaar_stalls, CHỈ reset cache của đúng sạp đó (không spam log!)
            for st in stalls:
                sid = int(st["stall_id"])
                self._bazaar_stalls[sid] = dict(st)
                self._bazaar_scanned_ts.pop(sid, None)
                self._bazaar_fail_ts.pop(sid, None)
        self._tick_bazaar_icon_scan()

    def _mkt_catch_log_path(self) -> Path:
        d = Path(self.context.config.base_dir) / "memory" / "logs"
        d.mkdir(parents=True, exist_ok=True)
        return d / f"market_catch_{datetime.now().strftime('%Y%m%d')}.log"

    def _mkt_catch_log(self, tag: str, msg: str) -> None:
        if not bool(self.cfg.get("market_catch_log", True)):
            return
        try:
            ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            with self._mkt_catch_log_path().open("a", encoding="utf-8") as f:
                f.write(f"[{ts}] [{tag}] {msg}\n")
        except Exception:
            pass

    def _on_mkt_catch_log_toggled(self, checked: bool) -> None:
        self.cfg["market_catch_log"] = bool(checked)
        self.context.save_module_config(self.module_id, self.cfg)
        self._mkt_catch_log("CFG", f"market_catch_log={'ON' if checked else 'OFF'}")

    def _open_mkt_catch_log(self) -> None:
        import os
        p = self._mkt_catch_log_path()
        if not p.exists():
            p.write_text("# Market Catch Log\n", encoding="utf-8")
        try:
            os.startfile(str(p))
        except Exception as _exc:
            log_suppressed("market_scanner._open_mkt_catch_log", _exc)

    def _sync_bazaar_live_scanner(self) -> Optional[Tuple[str, str]]:
        """
        Theo dõi nhân vật đang đảm nhận quét Chợ Trời (Map 82) & báo live khi vào chợ / chuyển acc / rời chợ:
        - Không có ai ở chợ: im lặng tuyệt đối (chỉ báo 1 lần lúc nhân vật cuối cùng rời đi).
        - Có người vào chợ: báo kích hoạt quét trên nhân vật đó.
        - Nhân vật đang quét rời đi nhưng vẫn còn acc khác ở chợ: báo chuyển sang quét trên acc tiếp theo.
        """
        open_slots = self.context.get_open_slots()
        in_bz: List[Tuple[str, str]] = []
        for sl in open_slots:
            sk = self._slot_to_key(sl)
            if sk and self._bazaar_player_map.get(sk) == 82:
                in_bz.append((sk, str(getattr(sl, "display_name", sk) or sk)))

        prev_sk = self._bz_active_slot_key
        prev_nm = self._bz_active_slot_name

        if not in_bz:
            if prev_sk:
                self._bz_active_slot_key = ""
                self._bz_active_slot_name = ""
                self.lbl_bz_live.setText("⚪ Chưa có nhân vật ở Chợ Trời")
                self.lbl_bz_live.setStyleSheet("font-size: 10px; color: #8b949e; border: none;")
                msg = f"⏸ [{prev_nm}] đã rời Chợ Trời — không còn nhân vật nào trong khu chợ, tạm dừng quét."
                self.context.log("Chợ Trời", msg)
                self._mkt_catch_log("LIVE", msg)
            return None

        # Nếu nhân vật đang giữ phiên quét vẫn còn trong Chợ Trời -> giữ nguyên
        for sk, nm in in_bz:
            if sk == prev_sk:
                self._bz_active_slot_name = nm
                return (sk, nm)

        # Chuyển sang nhân vật đầu tiên đang có mặt tại Chợ Trời
        new_sk, new_nm = in_bz[0]
        self._bz_active_slot_key = new_sk
        self._bz_active_slot_name = new_nm
        open_cnt = sum(1 for st in self._bazaar_stalls.values() if int(st.get("icon_count", 0)) > 0)
        if prev_sk:
            msg = f"🔄 [{prev_nm}] đã rời Chợ Trời — tự động chuyển phiên quét sang [{new_nm}]."
        else:
            msg = f"👁 [{new_nm}] đã vào Chợ Trời — bắt đầu theo dõi & quét Icon sạp ({open_cnt} sạp đang bày)."
        self.context.log("Chợ Trời", msg)
        self._mkt_catch_log("LIVE", msg)
        self.lbl_bz_live.setText(f"🟢 Đang quét trên [{new_nm}] · {open_cnt} sạp")
        self.lbl_bz_live.setStyleSheet("font-size: 10px; color: #56d364; border: none;")
        return (new_sk, new_nm)

    def _on_bz_icon_scan_toggled(self, checked: bool) -> None:
        self.cfg["bazaar_icon_scan_enabled"] = bool(checked)
        self.context.save_module_config(self.module_id, self.cfg)
        if checked:
            self._tick_bazaar_icon_scan()

    def _on_bz_icon_panel_toggled(self, checked: bool) -> None:
        self._bz_icon_grid_wrap.setVisible(bool(checked))
        self.btn_bz_icon_toggle.setText("▴ Ẩn loại" if checked else "▾ Chọn loại")

    def _on_bz_icon_cat_toggled(self, cat_key: str, checked: bool) -> None:
        cats = set(self.cfg.get("bazaar_icon_cats") or [])
        if checked:
            cats.add(cat_key)
        else:
            cats.discard(cat_key)
        self.cfg["bazaar_icon_cats"] = sorted(cats)
        self.context.save_module_config(self.module_id, self.cfg)
        if checked:
            self._tick_bazaar_icon_scan()

    def _tick_bazaar_icon_scan(self) -> None:
        """
        Quét tự động mỗi 20s các mini-icon trên thảm bày sạp (RECV 0x9B 0x00) khi bất kỳ acc nào đang ở Chợ Trời (Map 82):
        - Bỏ qua 100% trang bị thường (ef_gear_*) và Linh Văn thường (ef_lv_* không có _do_).
        - Lọc theo 9 hạng mục người dùng đã tích chọn -> báo live theo nhân vật đang ở chợ, không spam khi vắng chợ!
        """
        if not bool(self.cfg.get("bazaar_icon_scan_enabled", True)):
            return
        active = self._sync_bazaar_live_scanner()
        if active is None or not self._bazaar_stalls:
            return
        active_sk, active_nm = active
        selected_cats = set(self.cfg.get("bazaar_icon_cats") or [])
        if not selected_cats:
            return

        # Dọn các mốc cảnh báo cũ của sạp đã đóng hoặc đã gỡ món khỏi thảm
        live_keys: Set[Tuple[int, str, str]] = set()
        for sid, st in self._bazaar_stalls.items():
            seller = str(st.get("seller") or f"Sạp #{sid}")
            for ic in st.get("icons") or []:
                live_keys.add((int(sid), seller, str(ic)))
        self._bazaar_icon_alerted.intersection_update(live_keys)

        open_cnt = sum(1 for st in self._bazaar_stalls.values() if int(st.get("icon_count", 0)) > 0)
        my_names = self._get_my_account_names()
        ct_icon_hits = 0
        matched_summary: List[str] = []
        for sid, st in self._bazaar_stalls.items():
            seller = str(st.get("seller") or f"Sạp #{sid}")
            if seller.strip().lower() in my_names:
                continue
            icons = st.get("icons") or []
            for ic in icons:
                ic_s = str(ic)
                cat = _classify_bazaar_icon(ic_s)
                if cat is None or cat not in selected_cats:
                    continue
                akey = (int(sid), seller, ic_s)
                if akey in self._bazaar_icon_alerted:
                    continue
                self._bazaar_icon_alerted.add(akey)
                cat_lbl, cat_col = _BAZAAR_ICON_CAT_META.get(cat, ("👁 Sạp", "#79c0ff"))
                item_lbl = _pretty_icon_name(ic_s)
                det = f"[Icon Sạp · {cat_lbl}] {item_lbl} — {seller} (sạp #{sid})"
                self._append_hit_row(
                    f"[Icon] {cat_lbl.split()[0]} {item_lbl} · {seller} (#{sid})",
                    det,
                    cat_col,
                    hit_data={
                        "source": "bazaar",
                        "stall_id": int(sid),
                        "seller": seller,
                        "item_name": item_lbl,
                        "price": 0,
                        "unit_lbl": "LT",
                        "meta": "",
                        "is_red_rune": (cat == "red_rune"),
                    },
                )
                self._mkt_catch_log("ICON_HIT", f"acc={active_nm}({active_sk}) cat={cat} raw={ic_s} seller={seller} sid={sid}")
                matched_summary.append(f"{item_lbl} ({seller})")
                ct_icon_hits += 1

        now_s = datetime.now().strftime("%H:%M:%S")
        self.lbl_bz_live.setText(f"🟢 Đang quét trên [{active_nm}] · {open_cnt} sạp · {now_s}")
        self.lbl_bz_live.setStyleSheet("font-size: 10px; color: #56d364; border: none;")
        self._mkt_catch_log("ICON_SCAN", f"acc={active_nm}({active_sk}) open_stalls={open_cnt} new_hits={ct_icon_hits}")

        if ct_icon_hits > 0:
            self.context.log(
                "Chợ Trời",
                f"👁 Vừa quét {open_cnt} sạp trên [{active_nm}] — phát hiện +{ct_icon_hits} món: {', '.join(matched_summary[:4])}",
            )
            self.market_alert_triggered.emit(
                "mkt_good_ct",
                "🏪 CT",
                "🏪 CT",
                "Xem chi tiết món tại tab 📈 Chợ.",
                ct_icon_hits,
            )

    def handle_bazaar_stall_detail(
        self,
        slot_key: str,
        detail: dict,
        player_pos: Optional[Tuple[float, float]] = None,
        slot: Any = None,
    ) -> None:
        """
        Phân tích tức thì mọi mặt hàng trong sạp (RECV 0x9B 0x01) — chạy cho cả Cách A, Cách B lẫn mở tay:
        - Linh Văn Đỏ / Truyền Kỳ (extra bắt đầu bằng 'U')
        - Trang bị Cực Phẩm (6 dòng chỉ số trở lên)
        - Vật phẩm có giá rẻ hơn Hoán Bảo Đài ≥ 15%
        """
        if not isinstance(detail, dict):
            return
        stall_id = int(detail.get("stall_id", -1))
        if stall_id < 0:
            return

        now = time.monotonic()
        self._bazaar_scanned_ts[stall_id] = now
        self._bazaar_fail_ts.pop(stall_id, None)

        # Chỉ tự đóng UI sạp nếu chính tool (Cách A / Cách B) vừa gửi lệnh mở sạp này — tuyệt đối không đóng sạp người chơi tự bấm mở!
        pend = self._bazaar_pending_close.get(slot_key)
        if pend is not None and pend[0] == stall_id:
            self._bazaar_pending_close.pop(slot_key, None)
            if slot is not None and slot.is_open:
                try:
                    slot.send_ws_bytes(b"\x15\xf8\x07\x01\x01")
                except Exception as _exc:
                    log_suppressed('market_scanner.handle_bazaar_stall_detail', _exc)

        # Nếu Cách A đang chờ sạp này -> đánh dấu xong & lập tức chuyển sang sạp tiếp theo!
        if self._bazaar_walk_active and slot_key == self._bazaar_scan_slot_key and self._bazaar_walk_cur_sid == stall_id:
            self._bazaar_scan_done_cnt += 1
            self._bazaar_walk_cur_sid = None
            self.lbl_info.setText(
                f"🏪 Đang chạy vòng quét {self._bazaar_scan_done_cnt}/{self._bazaar_scan_total_cnt} sạp · {self._bazaar_scan_hits} kèo..."
            )

        seller = str(detail.get("seller") or f"Sạp #{stall_id}")
        if seller.strip().lower() in self._get_my_account_names():
            # Bỏ qua 100% sạp của chính các acc bạn đang bày ở Chợ Trời
            return
        items = detail.get("items") or []
        if not items:
            return

        # Tính phương hướng tương đối của sạp so với nhân vật
        dir_str = f"sạp #{stall_id}"
        s_xy = _BAZAAR_STALL_XY.get(stall_id)
        if s_xy is not None and player_pos is not None and (player_pos[0] > 0 or player_pos[1] > 0):
            dir_str = f"{_bazaar_direction(float(player_pos[0]), float(player_pos[1]), float(s_xy[0]), float(s_xy[1]))} (sạp #{stall_id})"

        from modules.reforge_helper import parse_gear_affixes

        ct_stall_hits = 0
        for it in items:
            lid = int(it.get("lid", 0))
            iid = int(it.get("item_id", 0))
            name = self._item_names.get(iid) or str(it.get("name") or f"#{iid}")
            qty = int(it.get("qty", 1) or 1)
            price = int(it.get("price", 0) or 0)
            extra = str(it.get("extra") or "")
            if price <= 0:
                continue

            alert_key = (stall_id, lid, price)
            if alert_key in self._bazaar_alerted:
                continue

            hit_title = ""
            hit_msg = ""
            short_tag = ""
            hit_color = "#f2cc60"

            # 0) Khớp Bộ Lọc Trang Bị Nâng Cao kiểu PoE Trade (CHỈ đồ thường 'B...'; bỏ qua Đồ Đỏ Truyền Kỳ 'U...~B...' vì mặc định full C5!)
            active_gfilters = [r for r in self._gear_filters if r.get("enabled", True)]
            g_hits: List[dict] = []
            if active_gfilters and extra.startswith("B"):
                g_hits = evaluate_all_rules(extra, name, price, active_gfilters)
                if g_hits:
                    h0 = g_hits[0]
                    hit_title = f"🎯 Chợ Trời · {h0['rule_name']}: {name}"
                    hit_msg = (
                        f"Khớp [{h0['rule_name']}]: {name} ({h0['summary']}) "
                        f"ở sạp của {seller} ({dir_str}), giá {price:,} LT!"
                    ).replace(",", ".")
                    short_tag = f"🎯 {name[:13]} {_fmt_price(price)}"
                    hit_color = "#d2a8ff"

            # 1) Linh Văn Đỏ (extra bắt đầu bằng 'U' và KHÔNG có '~B', vd 'U91_0_2097152_0_23_2~0.0.' — tách bạch với Đồ Đỏ Truyền Kỳ 'U...~B...')
            if (not hit_msg) and extra.startswith("U") and ("~B" not in extra):
                hit_title = f"🔴 Chợ Trời · Linh Văn Đỏ: {name}"
                hit_msg = f"Quét thấy Linh Văn Đỏ {name} ở sạp của {seller} ({dir_str}), giá {price:,} LT!".replace(",", ".")
                short_tag = f"🔴 {name[:14]} {_fmt_price(price)}"
                hit_color = "#ff7b72"
            # 2) Đồ Cực Phẩm (6 dòng chỉ số trở lên)
            elif (not hit_msg) and extra.startswith("B") and ".." in extra:
                affixes = parse_gear_affixes(extra)
                if len(affixes) >= 6:
                    c5_cnt = sum(1 for a in affixes if int(a.get("tier", 0)) >= 5)
                    c5_s = f", {c5_cnt} dòng C5" if c5_cnt > 0 else ""
                    hit_title = f"🟠 Chợ Trời · Cực Phẩm: {name}"
                    hit_msg = f"Quét thấy Đồ Cực Phẩm ({len(affixes)} dòng{c5_s}) {name} ở sạp của {seller} ({dir_str}), giá {price:,} LT!".replace(",", ".")
                    short_tag = f"🟠 CP {name[:12]} {_fmt_price(price)}"
                    hit_color = "#ffa657"
            # 3) So sánh giá với Hoán Bảo Đài (ngưỡng giá trị HĐB & % rẻ hơn do người dùng tùy chỉnh, mặc định ≥ 200.000 LT & rẻ ≥ 25%)
            elif not hit_msg:
                min_hdb = int(self.cfg.get("bazaar_min_hdb_price", 200_000) or 0)
                min_disc = float(self.cfg.get("bazaar_min_disc_pct", 25) or 0)
                hdb_ref = int(self._price_by_id.get(iid, 0) or 0)
                if min_hdb > 0 and min_disc > 0 and hdb_ref >= min_hdb and price < hdb_ref:
                    disc_pct = (hdb_ref - price) * 100.0 / float(hdb_ref)
                    if disc_pct >= min_disc:
                        qty_s = f" (×{qty})" if qty > 1 else ""
                        hit_title = f"💰 Chợ Trời · Kèo Rẻ -{disc_pct:.0f}%: {name}"
                        hit_msg = (
                            f"Quét thấy {name}{qty_s} ở sạp của {seller} ({dir_str}), "
                            f"giá {price:,} LT rẻ hơn Hoán Bảo Đài {disc_pct:.0f}% (HĐB: {hdb_ref:,} LT)!"
                        ).replace(",", ".")
                        short_tag = f"💰 {name[:12]} -{disc_pct:.0f}%"
                        hit_color = "#3fb950"

            if hit_msg:
                self._bazaar_alerted.add(alert_key)
                self._bazaar_scan_hits += 1
                self._append_hit_row(
                    f"[Sạp] {short_tag} · {seller} ({dir_str})",
                    hit_msg,
                    hit_color,
                    hit_data={
                        "source": "bazaar",
                        "stall_id": stall_id,
                        "seller": seller,
                        "dir_str": dir_str,
                        "lid": lid,
                        "item_id": iid,
                        "item_name": name,
                        "price": price,
                        "unit_lbl": "LT",
                        "meta": extra,
                        "rule_name": str(g_hits[0]["rule_name"]) if (active_gfilters and (extra.startswith("B") or "~B" in extra) and g_hits) else "",
                    },
                )
                self.context.log("Chợ Trời", f"🏪 {hit_msg}")
                ct_stall_hits += 1

        # Gộp toàn bộ thông báo đồ ngon ở Chợ Trời thành 1 trường duy nhất ('CT'), stack theo số lượng
        if ct_stall_hits > 0:
            self.market_alert_triggered.emit(
                "mkt_good_ct",
                "🏪 CT",
                "🏪 CT",
                "Xem chi tiết món tại tab 📈 Chợ.",
                ct_stall_hits,
            )
