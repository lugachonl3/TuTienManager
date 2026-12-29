import faulthandler
import os
import random
import sys
import time
from pathlib import Path
from typing import List

from diag_logger import log_suppressed

# Tắt ngủ đông JS/WS tab nền & shader disk cache; chạy phần cứng D3D11 nguyên bản trên PySide6 6.8.3 LTS
os.environ.setdefault(
    "QTWEBENGINE_CHROMIUM_FLAGS",
    "--disable-background-timer-throttling --disable-renderer-backgrounding --disable-gpu-shader-disk-cache",
)

import psutil
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

# Đảm bảo import được các module cùng thư mục src/
SRC_DIR = Path(__file__).resolve().parent
BASE_DIR = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from app_context import AppContext
from config_manager import ConfigManager
from diag_logger import diag_log, init_diag_logger
from group_grid_widget import GroupGridWidget
from knowledge_engine import KnowledgeSyncWorker, get_knowledge_overview, get_telegraph_kb
from log_panel import LogPanel
from modules.auto_helper import AutoHelperModule
from modules.boss_radar import BossRadarModule
from modules.dps_meter import CombatMeterModule
from modules.fishing_helper import FishingHelperModule
from modules.market_scanner import MarketScannerModule
from modules.reforge_helper import ReforgeHelperModule
from modules.tien_khu_compass import TienKhuCompassModule
from modules.ws_inspector import WsInspectorModule
from overview_widget import OverviewWidget
from packet_decoder import PacketDecoder, encode_zigzag_varint, merge_static_catalog
from profile_factory import ProfileFactory
from quick_status_panel import QuickStatusPanel
from sidebar_widget import SidebarWidget
from toast_manager import ToastManager
from ui_theme import build_app_stylesheet, enforce_no_horizontal_scroll


class TuTienManagerWindow(QMainWindow):
    """Cửa sổ chính của TuTienManager v3.3 — Tự Tạo/Bù Đội, Né Tuyệt Sát Boss, Theo Boss, Nhặt Đồ v2 & Bảng Delay Nhanh."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("TuTienManager — Bát Hoang Lục (v7.0)")
        self.resize(1520, 880)

        self.config = ConfigManager(BASE_DIR)
        self.profile_factory = ProfileFactory(BASE_DIR / "profiles", parent=self)
        self.decoder = PacketDecoder()
        self.toast_manager = ToastManager(self)
        self.group_widgets: List[GroupGridWidget] = []
        self._syncing_tabs = False
        self._overview_dirty = False
        self._overview_refresh_timer = QTimer(self)
        self._overview_refresh_timer.setInterval(300)
        self._overview_refresh_timer.timeout.connect(self._flush_overview_refresh)
        self._overview_refresh_timer.start()
        self._auto_helper: AutoHelperModule | None = None
        self._seen_boss_engage: dict[tuple, float] = {}  # (slot_key, map_id, channel, eid) -> ts (tự reset khi đổi map/kênh)
        self._map_dims: dict[int, tuple[int, int]] = self._load_map_dims()
        self._truyen_thua_bia: dict[int, list[dict]] = {}
        self._bia_known_pos: dict[int, dict] = {}  # eid -> {map_id, channel, tx, ty, ts} (nhớ vị trí kể cả khi rời xa)
        self._bia_toast_seen: set[tuple[str, int, int, bool]] = set()
        self._slot_last_map_ch: dict[str, tuple] = {}  # slot_key -> (map_id, channel)
        self._fishing_helper: FishingHelperModule | None = None
        self._reforge_helper: ReforgeHelperModule | None = None
        self._boss_radar: BossRadarModule | None = None
        self._tien_khu: TienKhuCompassModule | None = None
        self._market_scanner: MarketScannerModule | None = None
        self._dps_meter: CombatMeterModule | None = None
        self._ws_inspector: WsInspectorModule | None = None
        self._last_thien_duyen: dict[str, int] = {}
        self._last_world_5b: dict[str, float] = {}
        self._alchemy_cache: dict[str, list[dict]] = self._load_alchemy_cache()
        # Tự động Luyện Đan theo từng ô (nút 🔥 Đan)
        self._alchemy_enabled: dict[str, bool] = {}
        self._alchemy_recipes: dict[str, dict[int, int]] = {}
        self._alchemy_batches: dict[str, dict[int, dict]] = {}  # slot_key -> {furnace_slot: {slot, pill_name, finish_ts}}
        self._alchemy_recent_started: dict[str, list[tuple[int, float]]] = {}  # slot_key -> [(f_slot, mono_ts)]
        self._alchemy_pill_name: dict[str, str] = {}
        self._alchemy_ready_pending: dict[str, bool] = {}
        self._alchemy_cycle_busy: dict[str, float] = {}
        self._alchemy_auto_sent_ts: dict[str, float] = {}
        self._alchemy_fallback_timers: dict[str, QTimer] = {}

        self.context = AppContext(
            config_manager=self.config,
            get_groups=lambda: self.group_widgets,
            get_current_group_index=lambda: self.group_stack.currentIndex(),
            log_callback=self._append_log,
            toast_callback=self.toast_manager.show_toast,
            parent=self,
        )

        self._setup_ui()
        self._apply_dark_theme()
        self._connect_decoder_and_modules()
        self._restore_initial_state()
        self._start_system_monitor()
        # Tự dọn file capture/log cũ & file cache legacy khi khởi động (< 5ms, an toàn 100%)
        try:
            from storage import prune_memory_files
            prune_memory_files(Path(self.config.base_dir) / "memory", max_captures=30, max_capture_mb=150.0, max_log_days=14)
        except Exception as exc:
            from diag_logger import log_suppressed
            log_suppressed("main.housekeeping", exc)
        # Luồng nền tự đồng bộ kho tri thức tĩnh từ Web.data khi phát hiện bản cập nhật mới (0ms chặn UI)
        self._knowledge_worker = KnowledgeSyncWorker(Path(self.config.base_dir), parent=self)
        self._knowledge_worker.sync_finished.connect(self._on_knowledge_synced)
        self._knowledge_worker.start()

    def _apply_dong_phu_cache_to_slot(self, slot, name_key: str) -> None:
        if not name_key:
            return
        k = name_key.strip().lower()
        batches = self._alchemy_cache.get(k)
        if batches is not None:
            slot.set_alchemy_batches(batches)

    @staticmethod
    def _alchemy_cache_path() -> Path:
        return Path(__file__).resolve().parent.parent / "memory" / "alchemy_cache.json"

    def _load_alchemy_cache(self) -> dict[str, list[dict]]:
        from storage import safe_load_json
        raw = safe_load_json(self._alchemy_cache_path(), default={}, tag="main.alchemy")
        if isinstance(raw, dict):
            return {str(k).lower(): list(v) for k, v in raw.items() if isinstance(v, list)}
        return {}

    def _save_alchemy_cache(self) -> None:
        from storage import atomic_save_json
        atomic_save_json(self._alchemy_cache_path(), self._alchemy_cache, tag="main.alchemy")

    def _sync_slot_alchemy_timer(self, group_idx: int, slot_idx: int, slot_key: str, owner_name: str = "") -> None:
        sl = self.group_widgets[group_idx].slots[slot_idx]
        batches_list = sorted((self._alchemy_batches.get(slot_key) or {}).values(), key=lambda x: int(x.get("slot", 0)))
        sl.set_alchemy_batches(batches_list)
        cache_key = (owner_name or sl.display_name or slot_key).strip().lower()
        if cache_key:
            self._alchemy_cache[cache_key] = list(batches_list)
            self._save_alchemy_cache()

    def _alchemy_tooltip(self, slot_key: str) -> str:
        recipes = self._alchemy_recipes.get(slot_key) or {}
        pill = self._alchemy_pill_name.get(slot_key) or ""
        if not recipes:
            return (
                "Tự động thu đan khi chín & bỏ vào luyện tiếp.\n"
                "Mở lò, bấm Khai lô 1 mẻ đầu tiên bằng tay để tool tự nhớ công thức rồi bật nút này."
            )
        lo_str = ", ".join(f"Lò {s + 1}" for s in sorted(recipes.keys()))
        pill_str = f" · {pill}" if pill else f" · Recipe #{next(iter(recipes.values()))}"
        return f"Tự động Luyện Đan ({lo_str}{pill_str})\nTự thu khi xong & khai lô tiếp; tự tắt khi hết nguyên liệu/đầy túi."

    def _on_slot_alchemy_toggled(self, group_idx: int, slot_idx: int, enabled: bool) -> None:
        slot_key = f"G{group_idx + 1}S{slot_idx + 1}"
        slot = self.group_widgets[group_idx].slots[slot_idx]
        self._alchemy_enabled[slot_key] = bool(enabled)
        slot.set_alchemy_state(bool(enabled), tooltip=self._alchemy_tooltip(slot_key))
        if not enabled:
            tmr = self._alchemy_fallback_timers.pop(slot_key, None)
            if tmr is not None:
                tmr.stop()
            self._append_log(slot.display_name, "🔥 Đã tắt Tự động Luyện Đan.")
            return
        recipes = self._alchemy_recipes.get(slot_key) or {}
        if not recipes:
            self._append_log(
                slot.display_name,
                "🔥 Đã BẬT Tự động Luyện Đan — hãy bấm Khai lô 1 mẻ đầu tiên bằng tay để tool tự ghi nhớ lò & loại đan!",
            )
        else:
            lo_str = ", ".join(f"Lò {s + 1}" for s in sorted(recipes.keys()))
            pill = self._alchemy_pill_name.get(slot_key) or "đan đã chọn"
            self._append_log(
                slot.display_name,
                f"🔥 Đã BẬT Tự động Luyện Đan ({lo_str} · {pill}) — sẽ tự thu & khai lô tiếp khi xong!",
            )
            if self._alchemy_ready_pending.get(slot_key):
                self._alchemy_ready_pending[slot_key] = False
                self._trigger_alchemy_cycle(group_idx, slot_idx, slot_key)

    def _stop_slot_alchemy(self, group_idx: int, slot_idx: int, slot_key: str, reason: str) -> None:
        if not self._alchemy_enabled.get(slot_key, False):
            return
        self._alchemy_enabled[slot_key] = False
        tmr = self._alchemy_fallback_timers.pop(slot_key, None)
        if tmr is not None:
            tmr.stop()
        slot = self.group_widgets[group_idx].slots[slot_idx]
        slot.set_alchemy_state(False, tooltip=self._alchemy_tooltip(slot_key))
        self._append_log(slot.display_name, f"🛑 Tự động dừng Luyện Đan: {reason}")

    def _arm_alchemy_fallback_timer(self, group_idx: int, slot_idx: int, slot_key: str, wait_sec: int) -> None:
        if wait_sec <= 0:
            return
        old = self._alchemy_fallback_timers.pop(slot_key, None)
        if old is not None:
            old.stop()
        tmr = QTimer(self)
        tmr.setSingleShot(True)
        tmr.setInterval(int((wait_sec + 4) * 1000))
        tmr.timeout.connect(
            lambda gi=group_idx, si=slot_idx, sk=slot_key: (
                self._trigger_alchemy_cycle(gi, si, sk) if self._alchemy_enabled.get(sk, False) else None
            )
        )
        self._alchemy_fallback_timers[slot_key] = tmr
        tmr.start()

    def _trigger_alchemy_cycle(self, group_idx: int, slot_idx: int, slot_key: str) -> None:
        if not self._alchemy_enabled.get(slot_key, False):
            return
        recipes = self._alchemy_recipes.get(slot_key) or {}
        if not recipes:
            return
        now = time.monotonic()
        if now - self._alchemy_cycle_busy.get(slot_key, 0.0) < 3.5:
            return
        self._alchemy_cycle_busy[slot_key] = now
        self._alchemy_ready_pending[slot_key] = False
        pairs = sorted(recipes.items())

        def _send_collect(gi=group_idx, si=slot_idx, sk=slot_key, fslot=0) -> None:
            if not self._alchemy_enabled.get(sk, False):
                return
            sl = self.group_widgets[gi].slots[si]
            if sl.is_open:
                sl.send_ws_bytes(b"\x15\x97\x01\x01" + encode_zigzag_varint(fslot))

        def _send_start(gi=group_idx, si=slot_idx, sk=slot_key, fslot=0, rid=0) -> None:
            if not self._alchemy_enabled.get(sk, False):
                return
            sl = self.group_widgets[gi].slots[si]
            if sl.is_open:
                self._alchemy_auto_sent_ts[sk] = time.monotonic()
                sl.send_ws_bytes(
                    b"\x15\x96\x01\x02" + encode_zigzag_varint(fslot) + encode_zigzag_varint(rid)
                )

        base_collect = 850
        for idx_p, (fslot, _rid) in enumerate(pairs):
            QTimer.singleShot(base_collect + idx_p * 350, lambda fs=fslot: _send_collect(fslot=fs))
        base_start = base_collect + len(pairs) * 350 + 750
        for idx_p, (fslot, rid) in enumerate(pairs):
            QTimer.singleShot(
                base_start + idx_p * 380,
                lambda fs=fslot, r=rid: _send_start(fslot=fs, rid=r),
            )

    @staticmethod
    def _load_map_dims() -> dict[int, tuple[int, int]]:
        """Nạp kích thước thật (w, h theo ô) của từng bản đồ từ assets/wiki_world.json để chia 9 khu chính xác."""
        dims: dict[int, tuple[int, int]] = {}
        try:
            import json as _json
            p = BASE_DIR / "assets" / "wiki_world.json"
            if p.exists():
                raw = _json.loads(p.read_text(encoding="utf-8"))
                for m in raw.get("maps", []):
                    mid = int(m.get("id", -1))
                    mw = int(m.get("w", 0))
                    mh = int(m.get("h", 0))
                    if mid >= 0 and mw > 0 and mh > 0:
                        dims[mid] = (mw, mh)
        except Exception as _exc:
            log_suppressed('main._load_map_dims', _exc)
        return dims

    def _format_map_9zone(self, map_id: int, tx: int, ty: int) -> str:
        """Quy đổi tọa độ ô (tx, ty) sang đúng 1 trong 9 khu trên bản đồ (Tây Bắc / Bắc / Đông Bắc / Tây / Giữa / Đông / Tây Nam / Nam / Đông Nam)."""
        if tx <= 0 and ty <= 0:
            return "Chưa lộ vị trí (bấm ; Thần Thức Tảo)"
        mw, mh = self._map_dims.get(map_id, (100, 80))
        rx = max(0.0, min(1.0, float(tx) / max(1.0, float(mw))))
        ry = max(0.0, min(1.0, float(ty) / max(1.0, float(mh))))
        col = 0 if rx < (1.0 / 3.0) else (1 if rx <= (2.0 / 3.0) else 2)
        row = 0 if ry < (1.0 / 3.0) else (1 if ry <= (2.0 / 3.0) else 2)
        grid = (
            ("Tây Bắc", "Bắc", "Đông Bắc"),
            ("Tây", "Giữa", "Đông"),
            ("Tây Nam", "Nam", "Đông Nam"),
        )
        return f"{grid[row][col]} (ô {tx}, {ty})"

    def _check_truyen_thua_bia_notify(self, group_idx: int, slot_idx: int, slot_key: str) -> None:
        """Ghi nhớ tọa độ Bia khi chạm mặt / quét Thần Thức trúng và báo Toast + Tin Nhanh + Log vị trí 9 khu."""
        now_b = time.monotonic()
        active_eids: set[int] = set()
        for mid_b, lst_b in self._truyen_thua_bia.items():
            for b in lst_b:
                eid_b = int(b.get("eid", 0))
                active_eids.add(eid_b)
                tx_b, ty_b = int(b.get("tx", 0)), int(b.get("ty", 0))
                if tx_b > 0 or ty_b > 0:
                    self._bia_known_pos[eid_b] = {
                        "map_id": int(mid_b),
                        "channel": int(b.get("channel", 0)),
                        "tx": tx_b,
                        "ty": ty_b,
                        "ts": now_b,
                    }
                elif eid_b in self._bia_known_pos:
                    kp = self._bia_known_pos[eid_b]
                    b["tx"] = kp["tx"]
                    b["ty"] = kp["ty"]
                    if int(b.get("channel", 0)) <= 0 and kp["channel"] > 0:
                        b["channel"] = kp["channel"]
        for old_eid in [k for k, v in self._bia_known_pos.items() if k not in active_eids and now_b - v["ts"] > 45.0]:
            self._bia_known_pos.pop(old_eid, None)

        ch = self.decoder.characters.get(slot_key)
        if ch is None or ch.map_id < 0:
            return
        bia_list = self._truyen_thua_bia.get(ch.map_id)
        if not bia_list:
            return
        slot_name = self.group_widgets[group_idx].slots[slot_idx].display_name
        for b in bia_list:
            eid = int(b.get("eid", 0))
            b_ch = int(b.get("channel", 0))
            if b_ch > 0 and ch.channel > 0 and b_ch != ch.channel:
                continue
            tx = int(b.get("tx", 0))
            ty = int(b.get("ty", 0))
            has_pos = (tx > 0 or ty > 0)
            seen_key = (slot_key, ch.map_id, eid, has_pos)
            if seen_key in self._bia_toast_seen:
                continue
            self._bia_toast_seen.add(seen_key)
            if len(self._bia_toast_seen) > 128:
                self._bia_toast_seen.clear()
                self._bia_toast_seen.add(seen_key)
            zone_txt = self._format_map_9zone(ch.map_id, tx, ty)
            mname = str(b.get("map_name") or ch.map_name or f"Map #{ch.map_id}")
            ch_txt = f" · Khu {b_ch}" if b_ch > 0 else ""
            st_txt = f" · {b['status']}" if b.get("status") else ""
            msg = f"🗿 Bia Truyền Thừa · {mname}{ch_txt} → Khu vực: {zone_txt}{st_txt}"
            self.sidebar.add_important_notice(slot_name, msg, category="thien_co", slot_key=slot_key)
            self._append_log("Sự kiện", f"[{slot_name}] {msg}")
            self.toast_manager.show_toast(
                f"🗿 Bia Truyền Thừa ({mname})",
                f"[{slot_name}] Khu vực: {zone_txt}{st_txt}",
                accent_color="#d29922",
                timeout_ms=9000,
            )

    def _setup_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)

        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(6, 6, 6, 6)
        root_layout.setSpacing(6)

        # Bộ chia ngang: Trái = Sidebar (thu gọn được) | Phải = Khu vực game & Log
        self.main_h_splitter = QSplitter(Qt.Orientation.Horizontal)

        self.sidebar = SidebarWidget(self.context, parent=self)
        self.sidebar.collapse_requested.connect(self._toggle_sidebar)
        self.sidebar.group_selected.connect(self._on_group_selected)
        self.sidebar.open_visible_requested.connect(self._open_visible_current_group)
        self.sidebar.close_group_requested.connect(self._confirm_close_current_group)
        self.sidebar.reload_group_requested.connect(lambda: self._current_group().reload_visible_slots())
        self.sidebar.transfer_leader_requested.connect(self._cmd_transfer_leader)

        # ===== KHU VỰC BÊN PHẢI =====
        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(4)

        # 1. Thanh công cụ 3 vùng rõ ràng: [Chế độ xem] | [Ra lệnh cả đội] | [Hiệu năng & Hệ thống]
        toolbar = QWidget()
        toolbar.setObjectName("TopToolbar")
        tb_layout = QHBoxLayout(toolbar)
        tb_layout.setContentsMargins(8, 5, 8, 5)
        tb_layout.setSpacing(6)

        self.btn_show_sidebar = QPushButton("▶")
        self.btn_show_sidebar.setFixedWidth(28)
        self.btn_show_sidebar.setToolTip("Mở lại Bảng điều khiển bên trái")
        self.btn_show_sidebar.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_show_sidebar.clicked.connect(self._toggle_sidebar)
        self.btn_show_sidebar.setVisible(False)
        tb_layout.addWidget(self.btn_show_sidebar)

        # Vùng 1: Chế độ hiển thị (1x1 / 2x2 / Bảng Tổng — tối đa 4 nhân vật / 1 nhóm)
        self.mode_btn_group = QButtonGroup(self)
        self.mode_btn_group.setExclusive(True)
        for mode, label in ((1, "1×1"), (4, "2×2"), (0, "📊 Tổng")):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.mode_btn_group.addButton(btn, mode)
            tb_layout.addWidget(btn)
        self.mode_btn_group.idClicked.connect(self._on_view_mode_selected)

        self.btn_mini_strip = QPushButton("🪟 Mini")
        self.btn_mini_strip.setCheckable(True)
        self.btn_mini_strip.setChecked(True)
        self.btn_mini_strip.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mini_strip.setToolTip(
            "Hiện thanh màn hình thu nhỏ của các cửa sổ khác bên tay phải khi xem chế độ 1×1\n"
            "(Bấm ⛶ trên ô thu nhỏ để đổi nhanh sang cửa sổ chính)"
        )
        self.btn_mini_strip.toggled.connect(self._on_mini_strip_toggled)
        tb_layout.addWidget(self.btn_mini_strip)

        tb_layout.addWidget(self._make_divider())

        # Vùng 2: Cụm Ra lệnh nhanh cho cả đội (1 click khi đang lái Đội trưởng 1x1)
        team_bar = QWidget()
        team_bar.setObjectName("TeamCommandBar")
        tc_lay = QHBoxLayout(team_bar)
        tc_lay.setContentsMargins(3, 2, 3, 2)
        tc_lay.setSpacing(3)

        btn_team_party = QPushButton("🤝 Tạo đội")
        btn_team_party.setToolTip("Mời các thành viên đã chọn trong '👥 Đội' (đang online) chưa vào tổ đội của Đội trưởng")
        btn_team_party.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_team_party.clicked.connect(self._cmd_team_form_party)

        self.btn_team_home = QPushButton("🏠 Về làng")
        self.btn_team_home.setToolTip("Bấm 2 lần để xác nhận gửi lệnh Giải kẹt về làng (0x1e) cho toàn bộ các ô đang mở trong nhóm")
        self.btn_team_home.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_team_home.clicked.connect(self._cmd_team_unstuck_home)
        self._home_confirm_pending = False
        self._home_confirm_timer = QTimer(self)
        self._home_confirm_timer.setSingleShot(True)
        self._home_confirm_timer.setInterval(4000)
        self._home_confirm_timer.timeout.connect(self._reset_home_confirm)

        self.btn_team_follow = QPushButton("🏃 Theo ĐT")
        self.btn_team_follow.setCheckable(True)
        self.btn_team_follow.setChecked(True)
        self.btn_team_follow.setToolTip("Công tắc tổng bật/tắt đi theo Đội trưởng cho các nhân vật đã chọn riêng lẻ")
        self.btn_team_follow.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_team_follow.toggled.connect(self._on_team_follow_master_toggled)

        self.btn_team_dodge = QPushButton("⚔ Đánh Boss")
        self.btn_team_dodge.setCheckable(True)
        self.btn_team_dodge.setChecked(True)
        self.btn_team_dodge.setToolTip("Công tắc tổng bật/tắt Đánh Boss (Né Tuyệt Sát, Né chiêu thường và Theo Boss — tắt = tự lái 100%)")
        self.btn_team_dodge.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_team_dodge.toggled.connect(self._on_team_dodge_master_toggled)

        self.btn_team_summon = QPushButton("🌀 Tele")
        self.btn_team_summon.setCheckable(True)
        self.btn_team_summon.setChecked(True)
        self.btn_team_summon.setToolTip("Công tắc tổng bật/tắt nhận lệnh Dịch chuyển của Đội trưởng cho toàn nhóm (giữ nguyên tick từng ô)")
        self.btn_team_summon.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_team_summon.toggled.connect(self._on_team_summon_master_toggled)

        self.btn_team_farm = QPushButton("🗡 Farm")
        self.btn_team_farm.setCheckable(True)
        self.btn_team_farm.setChecked(True)
        self.btn_team_farm.setToolTip("Công tắc tổng bật/tắt Farm quái & Chạy bãi cho toàn bộ các nhân vật đã chọn (giữ nguyên tick từng ô)")
        self.btn_team_farm.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_team_farm.toggled.connect(self._on_team_farm_master_toggled)

        self.btn_team_khai_khau = QPushButton("⚡ Khai khẩu")
        self.btn_team_khai_khau.setCheckable(True)
        self.btn_team_khai_khau.setChecked(True)
        self.btn_team_khai_khau.setToolTip("Công tắc tổng bật/tắt tự canh & Khai Khẩu (×2 quà) cho toàn bộ các nhân vật đã chọn (giữ nguyên tick từng ô)")
        self.btn_team_khai_khau.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_team_khai_khau.toggled.connect(self._on_team_khai_khau_master_toggled)

        tc_lay.addWidget(btn_team_party)
        tc_lay.addWidget(self.btn_team_home)
        tc_lay.addWidget(self.btn_team_follow)
        tc_lay.addWidget(self.btn_team_dodge)
        tc_lay.addWidget(self.btn_team_summon)
        tc_lay.addWidget(self.btn_team_farm)
        tc_lay.addWidget(self.btn_team_khai_khau)
        tb_layout.addWidget(team_bar)

        tb_layout.addStretch()

        # Vùng 3 (Đưa sang Hàng 2 để Hàng 1 rộng thoáng, không bao giờ tràn màn hình laptop 1366px!)
        self._boss_badge_style_normal = (
            "QPushButton { background-color: #2c2210; color: #f2cc60; border: 1px solid #9e6a03; "
            "border-radius: 6px; padding: 3px 8px; font-weight: 600; font-size: 11px; }"
            "QPushButton:hover { background-color: #3d2e14; }"
        )
        self._boss_badge_style_red = (
            "QPushButton { background-color: #a41e22; color: #ffffff; border: 1px solid #ff7b72; "
            "border-radius: 6px; padding: 3px 8px; font-weight: 700; font-size: 11px; }"
        )
        self._boss_badge_style_yellow = (
            "QPushButton { background-color: #d29922; color: #0a0e14; border: 1px solid #f2cc60; "
            "border-radius: 6px; padding: 3px 8px; font-weight: 700; font-size: 11px; }"
        )
        self._boss_badge_blink_state = False
        self._boss_badge_blink_timer = QTimer(self)
        self._boss_badge_blink_timer.setInterval(450)
        self._boss_badge_blink_timer.timeout.connect(self._tick_boss_badge_blink)

        self.btn_boss_badge = QPushButton("🔔 Boss...")
        self.btn_boss_badge.setMinimumWidth(140)
        self.btn_boss_badge.setMaximumWidth(270)
        self.btn_boss_badge.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_boss_badge.setToolTip("Bấm để mở tab 🔥 Boss trên Sidebar (và tắt nhấp nháy cảnh báo)")
        self.btn_boss_badge.setStyleSheet(self._boss_badge_style_normal)
        self.btn_boss_badge.clicked.connect(self._focus_boss_radar_tab)
        tb_layout.addWidget(self.btn_boss_badge)

        self.btn_toggle_log = QPushButton("Log")
        self.btn_toggle_log.setCheckable(True)
        self.btn_toggle_log.setChecked(True)
        self.btn_toggle_log.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_log.toggled.connect(self._on_toggle_log)
        tb_layout.addWidget(self.btn_toggle_log)

        # 2. Thanh tab tài khoản kéo thả được giống Chrome + Cụm Hiệu năng & Hệ thống gọn gàng bên phải
        quick_bar = QWidget()
        quick_bar.setObjectName("QuickAccountBar")
        qb_layout = QHBoxLayout(quick_bar)
        qb_layout.setContentsMargins(6, 3, 6, 3)
        qb_layout.setSpacing(6)

        self.quick_tab_bar = QTabBar()
        self.quick_tab_bar.setMovable(True)
        self.quick_tab_bar.setExpanding(False)
        self.quick_tab_bar.setDrawBase(False)
        self.quick_tab_bar.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.quick_tab_bar.setCursor(Qt.CursorShape.PointingHandCursor)
        self.quick_tab_bar.setStyleSheet(
            """
            QTabBar::tab {
                background-color: #141b26;
                color: #94a3b8;
                border: 1px solid #2a3649;
                border-radius: 5px;
                padding: 3px 10px;
                margin-right: 4px;
                font-size: 11px;
                font-weight: 600;
            }
            QTabBar::tab:hover {
                background-color: #1a2332;
                color: #edf2f7;
            }
            QTabBar::tab:selected {
                background-color: #2563eb;
                border-color: #3b82f6;
                color: #ffffff;
            }
            """
        )
        for s_idx in range(4):
            self.quick_tab_bar.addTab(f"● Acc {s_idx + 1}")
            self.quick_tab_bar.setTabToolTip(s_idx, "Bấm để Xem 1 · Kéo thả trái/phải để sắp xếp vị trí tab")
        self.quick_tab_bar.tabBarClicked.connect(self._on_quick_account_clicked)
        self.quick_tab_bar.tabMoved.connect(self._on_quick_tab_moved)
        qb_layout.addWidget(self.quick_tab_bar, 1)

        self.btn_low_gpu = QPushButton("🍃 GPU")
        self.btn_low_gpu.setCheckable(True)
        self.btn_low_gpu.setToolTip("Giảm 50% độ phân giải render của các tab phụ chạy nền ở chế độ 1×1 để máy mát & mượt hơn")
        self.btn_low_gpu.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_low_gpu.toggled.connect(self._on_low_gpu_toggled)
        qb_layout.addWidget(self.btn_low_gpu)

        self.cmb_mem = QComboBox()
        self.cmb_mem.setMaximumWidth(86)
        self.cmb_mem.setToolTip("Chế độ tiết kiệm RAM của Unity WebGL (áp dụng cho tab mở mới / tải lại)")
        self.cmb_mem.addItem("RAM: low", "low")
        self.cmb_mem.addItem("RAM: min", "lowest")
        self.cmb_mem.addItem("RAM: full", "normal")
        self.cmb_mem.currentIndexChanged.connect(self._on_mem_changed)
        qb_layout.addWidget(self.cmb_mem)

        btn_mute_all = QPushButton("🔇")
        btn_mute_all.setFixedWidth(28)
        btn_mute_all.setToolTip("Tắt tiếng toàn bộ nhóm hiện tại")
        btn_mute_all.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_mute_all.clicked.connect(self._mute_current_group)
        qb_layout.addWidget(btn_mute_all)

        btn_reset_layout = QPushButton("📐")
        btn_reset_layout.setFixedWidth(28)
        btn_reset_layout.setToolTip("Định hình lại kích thước chuẩn cho Sidebar & cửa sổ game")
        btn_reset_layout.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_reset_layout.clicked.connect(self._reset_window_layout)
        qb_layout.addWidget(btn_reset_layout)

        self.lbl_sys_stats = QLabel("CPU 0% · RAM 0%")
        self.lbl_sys_stats.setStyleSheet(
            "color: #9ecbff; background-color: #0c1118; border: 1px solid #1f2937; "
            "border-radius: 5px; padding: 2px 7px; font-family: Consolas, monospace; font-size: 10px;"
        )
        qb_layout.addWidget(self.lbl_sys_stats)

        # 3. Vùng chia dọc: (Lưới game HOẶC Bảng Tổng) + Bảng Log
        self.v_splitter = QSplitter(Qt.Orientation.Vertical)

        self.content_stack = QStackedWidget()

        self.group_stack = QStackedWidget()
        for g_idx, g_cfg in enumerate(self.config.data["groups"]):
            grid_widget = GroupGridWidget(
                group_index=g_idx,
                slots_config=g_cfg["slots"],
                profile_factory=self.profile_factory,
                url_provider=self._get_current_game_url,
                parent=self.group_stack,
            )
            grid_widget.log_emitted.connect(self._append_log)
            grid_widget.slot_renamed.connect(self._on_slot_renamed)
            grid_widget.slot_mute_changed.connect(self._on_slot_mute_changed)
            grid_widget.slot_state_changed.connect(self._on_slot_state_changed)
            grid_widget.slot_ws_packet_received.connect(self.context.ws_packet_received.emit)
            grid_widget.slot_http_resource_captured.connect(self.context.http_resource_captured.emit)
            grid_widget.slot_ws_disconnected.connect(self._on_slot_ws_disconnected)
            grid_widget.slot_user_input_detected.connect(self._on_slot_user_input)
            grid_widget.slot_boss_aggro.connect(self._on_slot_boss_aggro)
            grid_widget.slot_credentials_changed.connect(self._on_slot_credentials_changed)
            grid_widget.view_state_changed.connect(self._sync_ui_state)
            self.group_widgets.append(grid_widget)
            self.group_stack.addWidget(grid_widget)

        self.overview_widget = OverviewWidget(parent=self.content_stack)
        self.overview_widget.jump_to_slot_requested.connect(self._jump_to_slot)

        self.content_stack.addWidget(self.group_stack)     # index 0 = Lưới game
        self.content_stack.addWidget(self.overview_widget)  # index 1 = Bảng Tổng

        self.log_panel = LogPanel()
        self.log_panel.setMinimumHeight(80)

        self.quick_status_panel = QuickStatusPanel()
        self.quick_status_panel.setMinimumHeight(80)
        self.quick_status_panel.set_data_provider(self._get_quick_status_data)
        self.quick_status_panel.slot_jump_requested.connect(self._jump_to_slot)

        self.bottom_h_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.bottom_h_splitter.addWidget(self.log_panel)
        self.bottom_h_splitter.addWidget(self.quick_status_panel)
        self.bottom_h_splitter.setStretchFactor(0, 55)
        self.bottom_h_splitter.setStretchFactor(1, 45)
        self.bottom_h_splitter.setSizes([660, 540])

        self.v_splitter.addWidget(self.content_stack)
        self.v_splitter.addWidget(self.bottom_h_splitter)
        self.v_splitter.setStretchFactor(0, 8)
        self.v_splitter.setStretchFactor(1, 2)
        self.v_splitter.setSizes([690, 140])

        right_layout.addWidget(toolbar)
        right_layout.addWidget(quick_bar)
        right_layout.addWidget(self.v_splitter, 1)

        self.main_h_splitter.addWidget(self.sidebar)
        self.main_h_splitter.addWidget(right_panel)
        self.main_h_splitter.setStretchFactor(0, 0)
        self.main_h_splitter.setStretchFactor(1, 1)
        self.main_h_splitter.setSizes([376, 1130])

        root_layout.addWidget(self.main_h_splitter, 1)
        enforce_no_horizontal_scroll(self.overview_widget)
        enforce_no_horizontal_scroll(self.log_panel)
        enforce_no_horizontal_scroll(self.quick_status_panel)
        enforce_no_horizontal_scroll(self)

    def _connect_decoder_and_modules(self) -> None:
        self.context.ws_packet_received.connect(self._on_ws_packet_decoded)
        for g_idx, gw in enumerate(self.group_widgets):
            for sl in gw.slots:
                sl.alchemy_toggled.connect(
                    lambda s_idx, enabled, gi=g_idx: self._on_slot_alchemy_toggled(gi, s_idx, enabled)
                )
                sl.mouse_hold_changed.connect(
                    lambda s_idx, held, gi=g_idx: (
                        self._auto_helper.notify_mouse_hold(gi, s_idx, f"G{gi + 1}S{s_idx + 1}", held)
                        if self._auto_helper is not None
                        else None
                    )
                )
                sl.mg_input_event.connect(
                    lambda s_idx, ev, gi=g_idx: (
                        self._fishing_helper.handle_mg_input_event(f"G{gi + 1}S{s_idx + 1}", ev)
                        if self._fishing_helper is not None
                        else None
                    )
                )
        for mod in self.sidebar.modules:
            if isinstance(mod, AutoHelperModule):
                self._auto_helper = mod
                self.btn_team_follow.blockSignals(True)
                self.btn_team_follow.setChecked(mod.is_follow_master_enabled())
                self.btn_team_follow.blockSignals(False)
                mod.follow_master_changed.connect(self._sync_team_follow_btn)
                mod.personal_notice_ready.connect(
                    lambda sk, lbl, msg, cat: self.sidebar.add_important_notice(lbl, msg, category=cat, slot_key=sk)
                )
                self.btn_team_dodge.blockSignals(True)
                dodge_on = mod.is_boss_dodge_master_enabled()
                self.btn_team_dodge.setChecked(dodge_on)
                self.btn_team_dodge.setText("⚔ Đánh Boss" if dodge_on else "⚔ Tắt Boss")
                self.btn_team_dodge.blockSignals(False)
                mod.boss_dodge_master_changed.connect(self._sync_team_dodge_btn)
                self.btn_team_summon.blockSignals(True)
                sum_on = mod.is_summon_master_enabled()
                self.btn_team_summon.setChecked(sum_on)
                self.btn_team_summon.setText("🌀 Tele" if sum_on else "🌀 Tắt Tele")
                self.btn_team_summon.blockSignals(False)
                mod.summon_master_changed.connect(self._sync_team_summon_btn)
                self.btn_team_farm.blockSignals(True)
                farm_on = mod.is_farm_master_enabled()
                self.btn_team_farm.setChecked(farm_on)
                self.btn_team_farm.setText("🗡 Farm" if farm_on else "🗡 Tắt Farm")
                self.btn_team_farm.blockSignals(False)
                mod.farm_master_changed.connect(self._sync_team_farm_btn)
                self.btn_team_khai_khau.blockSignals(True)
                kk_on = mod.is_khai_khau_master_enabled()
                self.btn_team_khai_khau.setChecked(kk_on)
                self.btn_team_khai_khau.setText("⚡ Khai khẩu" if kk_on else "⚡ Tắt Khai")
                self.btn_team_khai_khau.blockSignals(False)
                mod.khai_khau_master_changed.connect(self._sync_team_khai_khau_btn)
                mod.transfer_candidates_changed.connect(self.sidebar.update_transfer_candidates)
            elif isinstance(mod, FishingHelperModule):
                self._fishing_helper = mod
                mod.focus_slot_requested.connect(self._jump_to_slot)
            elif isinstance(mod, ReforgeHelperModule):
                self._reforge_helper = mod
            elif isinstance(mod, BossRadarModule):
                self._boss_radar = mod
                mod.next_boss_badge_changed.connect(self.btn_boss_badge.setText)
                mod.boss_alert_triggered.connect(self._start_boss_badge_blink)
                mod.teleport_boss_requested.connect(self._on_boss_teleport_requested)
                mod.sticker_tag_requested.connect(self.log_panel.push_sticker_tag)
                mod._tick_schedule()
            elif isinstance(mod, TienKhuCompassModule):
                self._tien_khu = mod
                mod.attach_overlay_parent(self.content_stack)
            elif isinstance(mod, MarketScannerModule):
                self._market_scanner = mod
                mod.market_updated.connect(self.overview_widget.update_market_prices)
                mod.market_alert_triggered.connect(self._on_market_watch_alert)
                self.overview_widget.market_scan_requested.connect(mod._request_market_scan)
            elif isinstance(mod, CombatMeterModule):
                self._dps_meter = mod
            elif isinstance(mod, WsInspectorModule):
                self._ws_inspector = mod
                mod.set_state_snapshot_provider(self._build_live_state_snapshot)

    def _on_knowledge_synced(self, catalog: dict, diff: dict) -> None:
        if not catalog:
            return
        merge_static_catalog(catalog)
        if diff.get("changed"):
            m_cnt = 0
            if self._auto_helper is not None and hasattr(self._auto_helper, "_nav_grid"):
                m_cnt = self._auto_helper._nav_grid.reload_static_maps()
            st = diff.get("stats") or {}
            self._append_log(
                "Hệ thống",
                f"🧠 KnowledgeEngine đồng bộ build {diff.get('build_hash', '')}: "
                f"{st.get('items', 0)} vật phẩm, {st.get('bosses', 0)} Boss, "
                f"{st.get('uniques', 0)} Truyền Kỳ/Thiên Tứ, {st.get('skills', 0)} kỹ năng, "
                f"{m_cnt or diff.get('maps_extracted', 0)} lưới tường map KPM2!",
            )

    def _build_live_state_snapshot(self, slot_key: str) -> dict:
        """Trích xuất tức thì toàn bộ dữ liệu sống tool đang nắm của `slot_key` cho tab 🔍 WS -> 🧠 Trạng thái."""
        ch = self.decoder.characters.get(slot_key)
        char_dict = {}
        if ch is not None:
            char_dict = {
                "name": ch.name,
                "tier": ch.tier,
                "realm": ch.realm,
                "tu_vi": ch.tu_vi,
                "tu_vi_max": ch.tu_vi_max,
                "tu_vi_pct": round(float(ch.tu_vi_pct), 2),
                "can_co_tier": ch.can_co_tier,
                "can_co_pct": round(float(ch.can_co_pct), 2),
                "hp": ch.hp,
                "mp": ch.mp,
                "spirit_stones": ch.spirit_stones,
                "map_id": ch.map_id,
                "map_name": ch.map_name,
                "channel": ch.channel,
                "auto_combat": ch.auto_combat,
                "boss_daily_kills": dict(ch.boss_daily_kills or {}),
                "inventory_count": len(ch.inventory or []),
                "specialty_count": len(ch.specialty_inventory or []),
            }
        pos = self._auto_helper._slot_pos.get(slot_key) if self._auto_helper is not None else None
        live_bosses = []
        exact_hp_cnt = 0
        if self._boss_radar is not None:
            exact_hp_cnt = len(self._boss_radar._exact_ch_hp)
            for b in self._boss_radar._live_states.values():
                live_bosses.append(
                    {
                        "boss_id": b.boss_id,
                        "name": b.boss_name,
                        "map_id": b.map_id,
                        "map": b.map_name,
                        "ch": b.channel,
                        "hp_pct": round(float(b.hp_pct), 1),
                        "shared_hp": bool(b.shared_hp),
                    }
                )
        return {
            "slot_key": slot_key,
            "my_pid": self.decoder.my_player_ids.get(slot_key, -1),
            "pos": {"x": round(pos[0], 1), "y": round(pos[1], 1)} if pos else None,
            "character": char_dict,
            "exact_0x49_hp_cached": exact_hp_cnt,
            "live_bosses_count": len(live_bosses),
            "live_bosses_sample": live_bosses[:12],
            "knowledge_base": get_knowledge_overview(BASE_DIR),
        }

    def _flush_overview_refresh(self) -> None:
        if not self._overview_dirty:
            return
        self._overview_dirty = False
        self.overview_widget.sync_inventory_cache(self.decoder.characters)
        if self.content_stack.currentIndex() == 1:
            self.overview_widget.refresh(self.group_widgets, self.decoder.characters, self._auto_helper)

    def _on_slot_ws_disconnected(self, group_idx: int, slot_idx: int) -> None:
        slot_key = f"G{group_idx + 1}S{slot_idx + 1}"
        if self._auto_helper is not None:
            self._auto_helper.handle_ws_disconnected(group_idx, slot_idx, slot_key)

    def _on_slot_user_input(self, group_idx: int, slot_idx: int) -> None:
        slot_key = f"G{group_idx + 1}S{slot_idx + 1}"
        if self._auto_helper is not None:
            self._auto_helper.notify_manual_input(group_idx, slot_idx, slot_key)

    def _on_slot_boss_aggro(self, group_idx: int, slot_idx: int) -> None:
        if self._auto_helper is not None:
            self._auto_helper.notify_boss_aggro(f"G{group_idx + 1}S{slot_idx + 1}")

    def _on_ws_packet_decoded(
        self, group_idx: int, slot_idx: int, direction: str, raw: bytes
    ) -> None:
        slot_key = f"G{group_idx + 1}S{slot_idx + 1}"
        if direction == "SEND" and len(raw) >= 4 and raw[0] == 0x80 and raw[1] == 0x01 and self._market_scanner is not None:
            self._market_scanner.record_user_hdb_0x80(slot_key, raw)
        if self._fishing_helper is not None and self._fishing_helper.is_mg_recording(slot_key):
            self._fishing_helper.handle_mg_ws_packet(slot_key, direction, raw)
        if self._auto_helper is not None:
            self._auto_helper.handle_ws_activity(slot_key)
        res = self.decoder.process_packet(slot_key, direction, raw)

        login_stage = res.get("login_stage")
        if login_stage:
            self.group_widgets[group_idx].slots[slot_idx].on_login_stage(login_stage)
            if self._auto_helper is not None:
                self._auto_helper.handle_watchdog_login_stage(group_idx, slot_idx, slot_key, login_stage)

        if res.get("char_name_changed"):
            ch = self.decoder.get_or_create_char(slot_key)
            if ch.name:
                slot = self.group_widgets[group_idx].slots[slot_idx]
                if slot.display_name != ch.name:
                    slot.set_display_name(ch.name, emit_signal=True)
                    self._append_log("Nhân vật", f"Tự động đổi tên {slot_key} -> '{ch.name}'")
                self._apply_dong_phu_cache_to_slot(slot, ch.name)

        if res.get("char_updated"):
            # Gom nhịp đồng bộ Tổng Kho & vẽ Bảng Tổng mỗi 300ms (chống bão UI khi 6 acc đánh bãi quái đông)
            self._overview_dirty = True
            ch = self.decoder.get_or_create_char(slot_key)
            # Cập nhật % Tu Vi & Căn Cơ ngay kế tên nhân vật trên thanh cửa sổ
            self.group_widgets[group_idx].slots[slot_idx].update_exp_canco(
                ch.tu_vi_pct, ch.can_co_tier, ch.can_co_pct
            )
            if self._auto_helper is not None:
                self._auto_helper.handle_char_state(
                    group_idx, slot_idx, slot_key, ch, map_loaded=(login_stage == "in_world")
                )
            cur_mc = (int(ch.map_id), int(ch.channel))
            prev_mc = self._slot_last_map_ch.get(slot_key)
            if cur_mc[0] >= 0 and prev_mc is not None and prev_mc != cur_mc:
                # Đổi map hoặc đổi kênh -> reset ngay bộ chống lặp báo chạm Boss của tab này
                for old_k in [k for k in self._seen_boss_engage if k[0] == slot_key]:
                    self._seen_boss_engage.pop(old_k, None)
                # Tự nhận diện Boss còn sống ngay khi đổi Map hoặc đổi Khu -> báo gọn Máu + Lượt còn lại!
                if self._boss_radar is not None:
                    live_here = self._boss_radar.get_live_bosses_on(cur_mc[0], cur_mc[1])
                    if live_here:
                        sl_nm = self.group_widgets[group_idx].slots[slot_idx].display_name
                        for lb in live_here[:2]:
                            kills_b = int(ch.boss_daily_kills.get(lb.boss_id, 0) or 0)
                            rem_b = max(0, 3 - kills_b)
                            info_txt = f"🔥 {lb.boss_name} · Khu {cur_mc[1]} · ❤ {lb.hp_pct:.1f}% · 🎁 Còn {rem_b}/3 lượt"
                            self._append_log("Boss Radar", f"[{sl_nm}] {info_txt}")
                            self.sidebar.add_important_notice(sl_nm, info_txt, category="boss", slot_key=slot_key)
            if cur_mc[0] >= 0:
                self._slot_last_map_ch[slot_key] = cur_mc

        boss_events = res.get("boss_events") or []
        if boss_events and self._boss_radar is not None:
            for ev in boss_events:
                self._boss_radar.handle_realtime_event(ev)

        loi_van_announce = res.get("loi_van_announce")
        if loi_van_announce is not None and self._boss_radar is not None:
            self._boss_radar.handle_realtime_event(loi_van_announce)

        boss_echo_announce = res.get("boss_echo_announce")
        if boss_echo_announce is not None and self._boss_radar is not None:
            self._boss_radar.handle_realtime_event(boss_echo_announce)

        thuong_gioi_event = res.get("thuong_gioi_event")
        if thuong_gioi_event is not None and self._boss_radar is not None:
            self._boss_radar.handle_realtime_event(thuong_gioi_event)

        thien_duyen = res.get("thien_duyen")
        if thien_duyen is not None:
            td_val = int(thien_duyen)
            if self._last_thien_duyen.get(slot_key) != td_val:
                self._last_thien_duyen[slot_key] = td_val
                slot_name = self.group_widgets[group_idx].slots[slot_idx].display_name
                self.sidebar.add_important_notice(
                    slot_name, f"🍀 Thiện duyên hiện tại: {td_val}/300", category="ho_dao", slot_key=slot_key
                )

        than_thuc_scan = res.get("than_thuc_scan")
        if than_thuc_scan is not None:
            slot_name = self.group_widgets[group_idx].slots[slot_idx].display_name
            tot_tt = int(than_thuc_scan.get("total", 0))
            rng_tt = int(than_thuc_scan.get("range_px", 0))
            cnts_tt = than_thuc_scan.get("counts") or []
            ch_tt = self.decoder.characters.get(slot_key)
            tt_mid = ch_tt.map_id if ch_tt is not None else -1
            tt_zone = self._format_map_9zone(tt_mid, int(than_thuc_scan["x"]) // 64, int(than_thuc_scan["y"]) // 64)
            if tot_tt > 0:
                tt_msg = f"👁 Quét Thần Thức ({tt_zone}, tầm {rng_tt}px): phát hiện {tot_tt} mục tiêu {cnts_tt}"
            else:
                tt_msg = f"👁 Quét Thần Thức ({tt_zone}, tầm {rng_tt}px): không phát hiện mục tiêu quanh đây"
            self.sidebar.add_important_notice(slot_name, tt_msg, category="thien_co", slot_key=slot_key)

        tt_bia = res.get("truyen_thua_bia")
        if tt_bia is not None:
            self._truyen_thua_bia = tt_bia
            self._check_truyen_thua_bia_notify(group_idx, slot_idx, slot_key)
            if self._auto_helper is not None:
                self._auto_helper.handle_truyen_thua_bia(group_idx, slot_idx, slot_key, tt_bia)
        elif res.get("map_loaded"):
            self._check_truyen_thua_bia_notify(group_idx, slot_idx, slot_key)

        kk_rifts = res.get("khai_khau_rifts")
        if kk_rifts is not None and self._auto_helper is not None:
            self._auto_helper.handle_khai_khau_rifts(group_idx, slot_idx, slot_key, kk_rifts)

        lt_events = res.get("linh_thu_xuat_the")
        if lt_events is not None and self._auto_helper is not None:
            self._auto_helper.handle_linh_thu_xuat_the(lt_events)

        dx_events = res.get("doat_xa_ta_tu")
        if dx_events is not None and self._auto_helper is not None:
            self._auto_helper.handle_doat_xa_ta_tu(slot_key, dx_events)

        dg_7f = res.get("dungeon_state_7f")
        if dg_7f is not None and self._auto_helper is not None:
            self._auto_helper.handle_dungeon_state_7f(slot_key, dg_7f)

        dg_evs = res.get("dungeon_events")
        if dg_evs and self._auto_helper is not None:
            for _dge in dg_evs:
                self._auto_helper.handle_dungeon_event(slot_key, _dge)
        else:
            dg_ev = res.get("dungeon_event")
            if dg_ev is not None and self._auto_helper is not None:
                self._auto_helper.handle_dungeon_event(slot_key, dg_ev)

        tg_seen = res.get("thuong_gioi_seen")
        if tg_seen and self._auto_helper is not None:
            self._auto_helper.register_tg_events(tg_seen)

        tg_upcoming = res.get("thuong_gioi_upcoming")
        if tg_upcoming:
            self._notify_thuong_gioi_upcoming(tg_upcoming)

        ev_completed = res.get("map_event_completed")
        ev_active_7b = res.get("active_map_events_0x7b")
        if ev_completed is not None or ev_active_7b is not None:
            ch_ev = self.decoder.characters.get(slot_key)
            cur_mid_ev = int(ch_ev.map_id) if ch_ev is not None else -1
            cur_ch_ev = int(ch_ev.channel) if ch_ev is not None else 0
            self._handle_map_event_completion(
                slot_key,
                cur_mid_ev,
                ev_completed or [],
                ev_active_7b if ev_active_7b is not None else [],
                cur_channel=cur_ch_ev,
            )

        bia_res = res.get("bia_result_msgs")
        if bia_res and self._auto_helper is not None:
            self._auto_helper.handle_bia_result_msgs(
                group_idx, slot_idx, slot_key, bia_res, res.get("daily_event_counters")
            )

        world_notice_5b = res.get("world_notice_5b")
        if world_notice_5b:
            now_5b = time.monotonic()
            if now_5b - self._last_world_5b.get(world_notice_5b, 0.0) >= 60.0:
                self._last_world_5b[world_notice_5b] = now_5b
                self._append_log("Thế giới", f"🌐 {world_notice_5b}")

        # (Đã gỡ log 'Bang Tranh Phong' theo yêu cầu người dùng)

        live_bosses = res.get("live_bosses")
        if live_bosses is not None:
            ch_lb = self.decoder.characters.get(slot_key)
            # Tránh tab đang ở trong Bí cảnh / Phụ bản (map_id >= 100) đẩy 0x58 rỗng làm xóa sạch bảng Boss Real-Time của các tab ngoài map!
            in_inst_empty = (not live_bosses) and (ch_lb is not None and int(ch_lb.map_id) >= 100)
            if self._boss_radar is not None and not in_inst_empty:
                self._boss_radar.update_live_bosses_0x58(live_bosses)
            if self._tien_khu is not None:
                self._tien_khu.handle_live_bosses(slot_key, live_bosses)

        channel_bosses = res.get("channel_bosses")
        if channel_bosses is not None and self._boss_radar is not None:
            self._boss_radar.handle_channel_bosses(channel_bosses)

        wanted_bosses = res.get("wanted_bosses") or []
        if wanted_bosses and self._boss_radar is not None:
            for wb in wanted_bosses:
                self._boss_radar.handle_wanted_boss(wb)

        market_summary = res.get("market_summary")
        if market_summary is not None and self._market_scanner is not None:
            self._market_scanner.update_market_summary(market_summary)

        stall_listings = res.get("stall_listings")
        if stall_listings is not None and self._market_scanner is not None:
            self._market_scanner.update_stall_listings(stall_listings)

        bz_list = res.get("bazaar_stalls_list")
        if bz_list is not None and self._market_scanner is not None:
            self._market_scanner.handle_bazaar_stalls_list(slot_key, bz_list)

        bz_detail = res.get("bazaar_stall_detail")
        if bz_detail is not None and self._market_scanner is not None:
            _bz_pos = self._auto_helper._slot_pos.get(slot_key) if self._auto_helper is not None else None
            _bz_slot = self.group_widgets[group_idx].slots[slot_idx]
            self._market_scanner.handle_bazaar_stall_detail(slot_key, bz_detail, player_pos=_bz_pos, slot=_bz_slot)

        if res.get("bazaar_too_far") and self._market_scanner is not None:
            self._market_scanner.handle_bazaar_too_far(slot_key)

        stall_buy_ack = res.get("stall_buy_ack")
        if stall_buy_ack is not None and self._market_scanner is not None:
            self._market_scanner.handle_stall_buy_ack(slot_key, bool(stall_buy_ack))

        stall_buy_toast = res.get("stall_buy_toast")
        if stall_buy_toast and self._market_scanner is not None:
            self._market_scanner.verify_buy_toast(slot_key, str(stall_buy_toast))

        if self._market_scanner is not None and res.get("char_updated"):
            _ch_lt = self.decoder.get_or_create_char(slot_key)
            if _ch_lt.spirit_stones is not None:
                self._market_scanner.update_slot_spirit_stones(slot_key, int(_ch_lt.spirit_stones))

        combat_hits = res.get("combat_hits")
        if combat_hits and self._dps_meter is not None:
            self._dps_meter.handle_combat_hits(slot_key, combat_hits)

        tan_van = res.get("tan_van_riddle")
        if tan_van is not None:
            _tv_slot = self.group_widgets[group_idx].slots[slot_idx].display_name
            _tv_q = str(tan_van.get("question") or "")
            _tv_a = str(tan_van.get("answer") or "")
            _tv_msg = f"📜 Cổ Bi Tàn Văn [{_tv_slot}]: \"{_tv_q}\" → ĐÁP ÁN: {_tv_a.upper()}"
            self._append_log("Tầm Kinh", _tv_msg)
            self.toast_manager.show_toast(
                f"📜 Đáp án Tàn Văn: {_tv_a.upper()}",
                f"[{_tv_slot}] \"{_tv_q}\" — đang tự chạm phù văn {_tv_a}!",
                accent_color="#56d364",
                timeout_ms=10000,
            )
            if self._auto_helper is not None:
                self._auto_helper.handle_tan_van_riddle(slot_key, tan_van)

        tan_van_state = res.get("tan_van_state")
        if tan_van_state is not None and self._auto_helper is not None:
            self._auto_helper.handle_tan_van_state(slot_key, tan_van_state)

        tan_van_res = res.get("tan_van_result")
        if tan_van_res is not None:
            from feature_verifier import get_verifier
            _tv_slot = self.group_widgets[group_idx].slots[slot_idx].display_name
            get_verifier().finish(
                "TAN_VAN",
                slot_key,
                "PASS" if bool(tan_van_res.get("ok")) else "FAIL",
                str(tan_van_res.get("text") or ""),
                slot_name=_tv_slot,
            )

        rare_drops = res.get("rare_drops") or []
        if rare_drops:
            slot_name = self.group_widgets[group_idx].slots[slot_idx].display_name
            for drop in rare_drops:
                toast = self.overview_widget.record_jackpot(slot_name, drop)
                if toast is not None:
                    self._append_log("Nổ Hũ", f"{toast['title']} {toast['body']}")
                    self.toast_manager.show_toast(
                        toast["title"],
                        toast["body"],
                        accent_color=toast["accent_color"],
                        timeout_ms=7000,
                    )

        boss_engaged = res.get("boss_engaged")
        if boss_engaged is not None:
            now_be = time.monotonic()
            ch_be = self.decoder.get_or_create_char(slot_key)
            # Chỉ thả 3 Boss gợi ý khi ĐỘI TRƯỞNG thực sự chạm vào Boss tiếp theo (tránh acc phụ hoặc gói rơi rớt làm tắt gợi ý!)
            if self._boss_radar is not None and (
                self._auto_helper is None or slot_key == self._auto_helper.get_leader_slot_key()
            ):
                self._boss_radar.clear_post_kill_suggestions(
                    force=False, cur_mc=(int(ch_be.map_id), int(ch_be.channel))
                )
            be_eid = int(boss_engaged.get("eid", 0))
            be_key = (slot_key, int(ch_be.map_id), int(ch_be.channel), be_eid)
            if now_be - self._seen_boss_engage.get(be_key, 0.0) >= 180.0:
                self._seen_boss_engage[be_key] = now_be
                # Dọn cache cũ > 10 phút
                if len(self._seen_boss_engage) > 64:
                    for old_k in [k for k, t in self._seen_boss_engage.items() if now_be - t > 600.0]:
                        self._seen_boss_engage.pop(old_k, None)
                # Tự reset lượt nhận thưởng Boss khi bước sang ngày mới (00:00 UTC+7)
                today_day = int((time.time() + 7 * 3600) // 86400)
                if ch_be.boss_daily_kills_day > 0 and ch_be.boss_daily_kills_day < today_day:
                    ch_be.boss_daily_kills = {}
                    ch_be.boss_daily_kills_day = today_day
                    if self._boss_radar is not None:
                        self._boss_radar.set_active_boss_kills(
                            ch_be.boss_daily_kills, slot_key=slot_key, char_name=self.group_widgets[group_idx].slots[slot_idx].display_name
                        )
                b_type = int(boss_engaged.get("boss_type", 0))
                b_name = str(boss_engaged.get("boss_name", "Boss"))
                used_q = int(ch_be.boss_daily_kills.get(b_type, 0))
                left_q = max(0, 3 - used_q)
                slot_name_be = self.group_widgets[group_idx].slots[slot_idx].display_name
                cat_be = "boss_quota" if left_q == 0 else "boss_reward"
                self.sidebar.add_important_notice(
                    slot_name_be,
                    f"⚔ Đang đánh Boss {b_name}, còn {left_q}/3 lượt nhận thưởng hôm nay",
                    category=cat_be,
                    slot_key=slot_key,
                )

        personal_notices = res.get("personal_notices") or []
        if personal_notices:
            slot_name = self.group_widgets[group_idx].slots[slot_idx].display_name
            for pn in personal_notices:
                p_cat = pn.get("category", "ho_dao")
                p_msg = str(pn.get("msg", "") or "")
                self.sidebar.add_important_notice(
                    slot_name, p_msg, category=p_cat, slot_key=slot_key
                )
                if p_cat == "market":
                    self._append_log("Chợ", f"[{slot_name}] {p_msg}")
                    if "khớp lệnh" in p_msg.lower():
                        self.toast_manager.show_toast(
                            f"💰 Chợ khớp lệnh · {slot_name}",
                            p_msg,
                            accent_color="#3fb950",
                            timeout_ms=9000,
                        )

        my_stall_listings = res.get("my_stall_listings")
        if my_stall_listings:
            if self._market_scanner is not None:
                self._market_scanner.record_my_hdb_listings(my_stall_listings)
            slot_name = self.group_widgets[group_idx].slots[slot_idx].display_name
            seen_sold: set[tuple[str, int]] = getattr(self, "_notified_sold_lids", set())
            if not hasattr(self, "_notified_sold_lids"):
                self._notified_sold_lids = seen_sold
            for st_it in my_stall_listings:
                # CHỈ báo các món vừa bán xong & đang CHỜ NHẬN TIỀN (unclaimed=True); tuyệt đối KHÔNG báo đồ đã nhận tiền từ lâu!
                if int(st_it.get("status", 0)) != 1 or not bool(st_it.get("unclaimed", False)):
                    continue
                lid_s = int(st_it.get("listing_id", 0) or 0)
                skey = (slot_key, lid_s)
                if skey in seen_sold:
                    continue
                seen_sold.add(skey)
                if len(seen_sold) > 500:
                    seen_sold.clear()
                    seen_sold.add(skey)
                nm_s = str(st_it.get("name") or f"Vật phẩm #{st_it.get('item_id', 0)}")
                pr_s = f"{int(st_it.get('price', 0)):,}".replace(",", ".")
                unit_s = str(st_it.get("currency") or "LT")
                sold_msg = f"💰 Đã bán trên HBĐ (chờ nhận): {nm_s} · {pr_s} {unit_s}"
                self.sidebar.add_important_notice(slot_name, sold_msg, category="market", slot_key=slot_key)
                self._append_log("Chợ", f"[{slot_name}] {sold_msg}")
                self.toast_manager.show_toast(
                    f"💰 Đã bán HBĐ · {slot_name}",
                    f"{nm_s} · {pr_s} {unit_s} (chờ nhận tiền)",
                    accent_color="#3fb950",
                    timeout_ms=9000,
                )

        market_history = res.get("market_history")
        if market_history:
            from datetime import datetime as _dt_mh
            slot_name = self.group_widgets[group_idx].slots[slot_idx].display_name
            seen_hist: set[tuple[str, int, int, int, int]] = getattr(self, "_notified_hist_keys", set())
            if not hasattr(self, "_notified_hist_keys"):
                self._notified_hist_keys = seen_hist
            now_unix = int(time.time())
            for h_it in market_history:
                hts = int(h_it.get("ts", 0) or 0)
                # Chỉ báo các giao dịch mới khớp trong 30 phút gần nhất, bỏ qua lịch sử cũ từ lâu
                if hts <= 0 or (now_unix - hts) > 1800:
                    continue
                h_iid = int(h_it.get("item_id", 0) or 0)
                h_qty = int(h_it.get("qty", 1) or 1)
                h_tot = int(h_it.get("total_price", 0) or 0)
                hkey = (slot_key, hts, h_iid, h_qty, h_tot)
                if hkey in seen_hist:
                    continue
                seen_hist.add(hkey)
                if len(seen_hist) > 500:
                    seen_hist.clear()
                    seen_hist.add(hkey)
                side_lbl = "Bán" if h_it.get("side") == "sell" else "Mua"
                nm_h = str(h_it.get("name") or f"Vật phẩm #{h_iid}")
                pr_h = f"{h_tot:,}".replace(",", ".")
                unit_h = str(h_it.get("currency") or "LT")
                t_str = _dt_mh.fromtimestamp(hts).strftime("%H:%M:%S")
                h_msg = f"💰 Lịch sử HBĐ ({side_lbl} · {t_str}): ×{h_qty} {nm_h} · {pr_h} {unit_h}"
                self.sidebar.add_important_notice(slot_name, h_msg, category="market", slot_key=slot_key)
                self._append_log("Chợ", f"[{slot_name}] {h_msg}")

        thien_co_msgs = res.get("thien_co_msgs") or []
        if thien_co_msgs:
            slot_name = self.group_widgets[group_idx].slots[slot_idx].display_name
            for tc_msg in thien_co_msgs:
                self.sidebar.add_important_notice(slot_name, tc_msg, category="thien_co", slot_key=slot_key)
                self.toast_manager.show_toast(
                    f"🔮 Thiên Cơ Chỉ Lộ · {slot_name}",
                    tc_msg,
                    accent_color="#58a6ff",
                    timeout_ms=8000,
                )

        ho_dao_msgs = res.get("ho_dao_msgs") or []
        if ho_dao_msgs:
            slot_name = self.group_widgets[group_idx].slots[slot_idx].display_name
            for hd_msg in ho_dao_msgs:
                self.sidebar.add_important_notice(slot_name, hd_msg, category="ho_dao", slot_key=slot_key)

        if (res.get("boss_quota_updated") or res.get("char_updated")) and self._boss_radar is not None:
            ch_q = self.decoder.characters.get(slot_key)
            if ch_q is not None:
                sl_nm = self.group_widgets[group_idx].slots[slot_idx].display_name
                gw_cur = self._current_group()
                active_sk = f"G{self.group_stack.currentIndex() + 1}S{gw_cur.focused_slot + 1}"
                if slot_key == active_sk:
                    self._boss_radar.set_active_boss_kills(ch_q.boss_daily_kills, slot_key=slot_key, char_name=sl_nm)
                else:
                    self._boss_radar.update_char_boss_kills(slot_key, sl_nm, ch_q.boss_daily_kills)

        boss_quota_msgs = res.get("boss_quota_msgs") or []
        if boss_quota_msgs:
            slot_name = self.group_widgets[group_idx].slots[slot_idx].display_name
            for qmsg in boss_quota_msgs:
                self.sidebar.add_important_notice(slot_name, qmsg, category="boss_quota", slot_key=slot_key)
                self.toast_manager.show_toast(
                    f"📌 Giới hạn quà Boss · {slot_name}",
                    qmsg,
                    accent_color="#d29922",
                    timeout_ms=6500,
                )

        fishing_evs = res.get("fishing_events") or ([] if res.get("fishing_event") is None else [res.get("fishing_event")])
        if fishing_evs and self._fishing_helper is not None:
            for fev in fishing_evs:
                self._fishing_helper.handle_fishing_event(slot_key, fev)
        if res.get("self_dead") is not None and self._fishing_helper is not None:
            self._fishing_helper.handle_self_death(slot_key, bool(res.get("self_dead")))
        if self._reforge_helper is not None:
            rf_send = res.get("reforge_send")
            if rf_send is not None:
                self._reforge_helper.handle_reforge_send(slot_key, rf_send)
            rf_ack = res.get("reforge_ack")
            if rf_ack is not None:
                self._reforge_helper.handle_reforge_ack(slot_key, bool(rf_ack))
            g_snap = res.get("gear_snapshot")
            if g_snap is not None:
                self._reforge_helper.handle_gear_snapshot(slot_key, g_snap)

        # Chuyển tiếp dữ liệu La bàn Tiên Khư (0x96 / 0x97 / 0x46 / 0x48 / 0x09)
        if self._tien_khu is not None:
            _ch_tk = self.decoder.get_or_create_char(slot_key)
            if res.get("tien_khu_inactive") or (
                not res.get("tien_khu_active") and _ch_tk.map_id >= 0 and _ch_tk.map_id != 218
            ):
                self._tien_khu.handle_tien_khu_inactive(slot_key)
            if res.get("tien_khu_active"):
                self._tien_khu.handle_tien_khu_active(slot_key)
            tk_bo = res.get("tien_khu_bo")
            if tk_bo is not None:
                self._tien_khu.handle_tien_khu_bo(slot_key, tk_bo)
            tk_objs = res.get("tien_khu_objects")
            if tk_objs is not None:
                self._tien_khu.handle_tien_khu_objects(slot_key, tk_objs)
            tk_enemies = res.get("tien_khu_enemies")
            if tk_enemies:
                self._tien_khu.handle_tien_khu_enemies(slot_key, tk_enemies)
            tk_left = res.get("tien_khu_enemy_left")
            if tk_left is not None:
                self._tien_khu.handle_enemy_left(slot_key, int(tk_left))
            tk_pos = res.get("self_pos")
            if tk_pos is not None:
                self._tien_khu.handle_self_pos(slot_key, tk_pos["x"], tk_pos["y"])
            pvp_gear = res.get("pvp_player_gear")
            if pvp_gear:
                self._tien_khu.handle_pvp_player_gear(pvp_gear)
            pvp_casts = res.get("pvp_casts")
            if pvp_casts:
                self._tien_khu.handle_pvp_casts(pvp_casts)
            pvp_hits = res.get("pvp_hits")
            if pvp_hits:
                self._tien_khu.handle_pvp_hits(slot_key, pvp_hits)
            if res.get("tien_khu_death"):
                self._tien_khu.handle_tien_khu_death(slot_key)

        # Cập nhật đồng hồ đếm ngược 5s giao chiến / 10s PK / 🌿 Vận trên Bảng Xem Nhanh góc dưới phải
        if res.get("combat_action") or res.get("combat_ch_blocked"):
            self.quick_status_panel.mark_combat_delay(slot_key, 5.0)
        if res.get("combat_action") and self._auto_helper is not None:
            self._auto_helper.handle_combat_action(slot_key, res.get("combat_attack"))
        if res.get("pk_blocked"):
            self.quick_status_panel.mark_pk_delay(slot_key, 10.0)
        gs_main = res.get("gather_state")
        if gs_main is not None:
            st_g = int(gs_main.get("state", -1))
            if st_g == 0:
                dur_g = float(gs_main.get("duration", 0.0)) or 5.0
                self.quick_status_panel.mark_gathering(slot_key, dur_g)
            else:
                self.quick_status_panel.clear_gathering(slot_key)
                if st_g == 2:
                    rewards_g = gs_main.get("rewards") or []
                    if rewards_g:
                        acc_lbl = self.group_widgets[group_idx].slots[slot_idx].display_name
                        self._append_log("Thu thập", f"🌿 [{acc_lbl}] Đã thu thập thành công: {', '.join(rewards_g)}")

        # Chuyển tiếp các sự kiện tự động hóa & Watchdog
        if self._auto_helper is not None:
            self_pos_ah = res.get("self_pos")
            if self_pos_ah is not None:
                self._auto_helper.handle_self_pos(
                    slot_key, self_pos_ah["x"], self_pos_ah["y"], self_pos_ah["moving"]
                )
                if self._market_scanner is not None:
                    _ch_bz = self.decoder.get_or_create_char(slot_key)
                    self._market_scanner.handle_bazaar_player_pos(
                        slot_key,
                        self.group_widgets[group_idx].slots[slot_idx],
                        int(_ch_bz.map_id),
                        float(self_pos_ah["x"]),
                        float(self_pos_ah["y"]),
                    )
            nb_mobs = res.get("nearby_mobs")
            if nb_mobs is not None:
                self._auto_helper.handle_nearby_mobs(slot_key, nb_mobs)
            wild_beasts = res.get("wild_beasts")
            if wild_beasts:
                self._auto_helper.handle_wild_beasts(slot_key, wild_beasts)
            bc_ack = res.get("beast_capture_ack")
            if bc_ack is not None:
                self._auto_helper.handle_beast_capture_ack(slot_key, bool(bc_ack))
            bc_msg = res.get("beast_capture_msg")
            if bc_msg is not None:
                self._auto_helper.handle_beast_capture_msg(slot_key, bc_msg)
            uyen_map_chests = res.get("uyen_map_chests")
            if uyen_map_chests is not None:
                self._auto_helper.handle_uyen_map_chests(slot_key, uyen_map_chests)
            uyen_map_intr = res.get("uyen_map_chest_interrupt")
            if uyen_map_intr:
                self._auto_helper.handle_uyen_map_chest_interrupt(slot_key, str(uyen_map_intr))
            boss_spawns = res.get("boss_spawns")
            if boss_spawns:
                self._auto_helper.handle_boss_spawns(slot_key, boss_spawns)
                # Hòa trộn máu thật từng Khu từ RECV 0x49 vào thẻ Boss Real-Time
                if self._boss_radar is not None:
                    ch_sp = self.decoder.characters.get(slot_key)
                    if ch_sp is not None and ch_sp.map_id > 0 and ch_sp.channel > 0:
                        for sp in boss_spawns:
                            bt = int(sp.get("boss_type", 0) or 0)
                            hp_s = int(sp.get("hp", 0) or 0)
                            mhp_s = int(sp.get("max_hp", 0) or 0)
                            if bt > 0 and mhp_s >= 1000 and 0 < hp_s <= mhp_s:
                                self._boss_radar.update_exact_boss_hp(bt, ch_sp.map_id, ch_sp.channel, hp_s, mhp_s)
            boss_engaged = res.get("boss_engaged")
            if boss_engaged:
                self._auto_helper.handle_boss_engaged(slot_key, boss_engaged)
            my_pid = self.decoder.my_player_ids.get(slot_key, -1)
            if my_pid > 0:
                self._auto_helper.set_slot_pid(slot_key, my_pid)
            if live_bosses is not None:
                self._auto_helper.handle_live_bosses(live_bosses)
            if res.get("dash_sent"):
                self._auto_helper.handle_dash_sent(slot_key)

            boss_ult = res.get("boss_ultimate")
            if boss_ult is not None:
                self._auto_helper.handle_boss_ultimate(slot_key, boss_ult)
                self.group_widgets[group_idx].slots[slot_idx].boost_fps_temporarily(6.0)

            weapon_kind = res.get("weapon_kind")
            if weapon_kind is not None:
                if isinstance(weapon_kind, dict):
                    self._auto_helper.handle_weapon_detected(
                        slot_key, int(weapon_kind["kind"]), bool(weapon_kind.get("from_normal", False))
                    )
                else:
                    self._auto_helper.handle_weapon_detected(slot_key, int(weapon_kind), False)

            boss_zones = res.get("boss_zones")
            if boss_zones:
                self._auto_helper.handle_boss_zones(slot_key, boss_zones)
                # Bước C: Tự học mẫu Telegraph Boss 0x59 theo tên Boss đang chạm mặt (lưu gộp mỗi 45s)
                rt_b = self._auto_helper._realtime_bosses.get(slot_key) or {}
                b_nm_kb = ""
                if rt_b:
                    first_b = next(iter(rt_b.values()), None)
                    if isinstance(first_b, dict):
                        b_nm_kb = str(first_b.get("name") or "")
                if b_nm_kb:
                    get_telegraph_kb(BASE_DIR).record_boss_zones(b_nm_kb, boss_zones)
                if any(z.get("flag_safe") in (2, 4) for z in boss_zones):
                    self.group_widgets[group_idx].slots[slot_idx].boost_fps_temporarily(6.0)
                elif any(
                    z.get("flag_safe") == 0
                    and float(z.get("dur", 0.0)) >= 0.65
                    and float(z.get("r1", 0.0)) >= 140.0
                    for z in boss_zones
                ):
                    self.group_widgets[group_idx].slots[slot_idx].boost_fps_temporarily(3.0)

            loi_van_clouds = res.get("loi_van_clouds")
            if loi_van_clouds is not None:
                self._auto_helper.handle_loi_van_clouds(loi_van_clouds)
            nguyen_khi_clouds = res.get("nguyen_khi_clouds")
            if nguyen_khi_clouds is not None:
                self._auto_helper.handle_nguyen_khi_clouds(slot_key, nguyen_khi_clouds)
            uyen_khich = res.get("uyen_khich")
            if uyen_khich is not None:
                self._auto_helper.handle_uyen_khich(slot_key, uyen_khich)
            liet_phung = res.get("liet_phung")
            if liet_phung is not None:
                self._auto_helper.handle_liet_phung(slot_key, liet_phung)
            quy_khu_tide = res.get("quy_khu_tide")
            if quy_khu_tide is not None:
                self._auto_helper.handle_quy_khu_tide(slot_key, quy_khu_tide)
            uyen_boss_up = str(res.get("uyen_boss_up") or "")
            if uyen_boss_up:
                self._auto_helper.handle_uyen_boss_up(slot_key, uyen_boss_up)
            uyen_boss_down = str(res.get("uyen_boss_down") or "")
            if uyen_boss_down:
                self._auto_helper.handle_uyen_boss_down(slot_key, uyen_boss_down)
            if res.get("uyen_chest_opened"):
                self._auto_helper.handle_uyen_chest_opened(slot_key)

            dp_herbs = res.get("dong_phu_herbs")
            if dp_herbs is not None:
                owner_nm = str(dp_herbs.get("owner_name") or "").strip()
                slot_dp = self.group_widgets[group_idx].slots[slot_idx]
                cache_key = (owner_nm or slot_dp.display_name or slot_key).strip().lower()
                furnaces_dp = dp_herbs.get("furnaces")
                if isinstance(furnaces_dp, list):
                    cur_b = self._alchemy_batches.get(slot_key) or {}
                    new_b: dict[int, dict] = {}
                    for f_rec in furnaces_dp:
                        fs = int(f_rec.get("slot", 0))
                        prev_nm = str((cur_b.get(fs) or {}).get("pill_name") or self._alchemy_pill_name.get(slot_key) or "Đan dược")
                        new_b[fs] = {
                            "slot": fs,
                            "pill_name": prev_nm,
                            "finish_ts": float(f_rec.get("finish_ts", 0)),
                        }
                    self._alchemy_batches[slot_key] = new_b
                    self._sync_slot_alchemy_timer(group_idx, slot_idx, slot_key, owner_name=owner_nm)

            # Tự động Luyện Đan: tự học công thức từ SEND 0x15 96 01, bắt RECV 0x51 'đã xong' & 'Khai lô'
            alch_send = res.get("alchemy_start_send")
            if isinstance(alch_send, dict):
                f_slot = int(alch_send.get("slot", 0))
                r_id = int(alch_send.get("recipe_id", 0))
                if r_id > 0:
                    self._alchemy_recipes.setdefault(slot_key, {})[f_slot] = r_id
                    self._alchemy_ready_pending[slot_key] = False
                    rec_lst = self._alchemy_recent_started.setdefault(slot_key, [])
                    now_m = time.monotonic()
                    rec_lst[:] = [(s, t) for s, t in rec_lst if now_m - t <= 4.0 and s != f_slot]
                    rec_lst.append((f_slot, now_m))
                    sl_a = self.group_widgets[group_idx].slots[slot_idx]
                    sl_a.set_alchemy_state(
                        self._alchemy_enabled.get(slot_key, False),
                        tooltip=self._alchemy_tooltip(slot_key),
                    )
            alch_coll = res.get("alchemy_collect_send")
            if alch_coll is not None:
                b_map = self._alchemy_batches.get(slot_key)
                if b_map is not None and int(alch_coll) in b_map:
                    b_map.pop(int(alch_coll), None)
                    self._sync_slot_alchemy_timer(group_idx, slot_idx, slot_key)
            alch_info = res.get("alchemy_started_info")
            if isinstance(alch_info, dict):
                p_nm = str(alch_info.get("pill_name") or "").strip()
                if p_nm:
                    self._alchemy_pill_name[slot_key] = p_nm
                    sl_a = self.group_widgets[group_idx].slots[slot_idx]
                    sl_a.set_alchemy_state(
                        self._alchemy_enabled.get(slot_key, False),
                        tooltip=self._alchemy_tooltip(slot_key),
                    )
                w_sec = int(alch_info.get("wait_sec", 0) or 0)
                if w_sec > 0:
                    fin_ts = time.time() + w_sec
                    now_m = time.monotonic()
                    rec_slots = [s for s, t in self._alchemy_recent_started.get(slot_key, []) if now_m - t <= 4.0]
                    if not rec_slots:
                        rec_slots = sorted((self._alchemy_recipes.get(slot_key) or {0: 1}).keys())
                    b_map = self._alchemy_batches.setdefault(slot_key, {})
                    for fs in rec_slots:
                        b_map[fs] = {
                            "slot": fs,
                            "pill_name": p_nm or self._alchemy_pill_name.get(slot_key) or "Đan dược",
                            "finish_ts": fin_ts,
                        }
                    self._sync_slot_alchemy_timer(group_idx, slot_idx, slot_key)
                    if self._alchemy_enabled.get(slot_key, False):
                        self._arm_alchemy_fallback_timer(group_idx, slot_idx, slot_key, w_sec)
            if res.get("alchemy_done"):
                b_map = self._alchemy_batches.get(slot_key)
                if b_map:
                    now_ts_a = time.time()
                    for b_item in b_map.values():
                        if float(b_item.get("finish_ts", 0)) > now_ts_a:
                            b_item["finish_ts"] = now_ts_a
                    self._sync_slot_alchemy_timer(group_idx, slot_idx, slot_key)
                if self._alchemy_enabled.get(slot_key, False):
                    self._trigger_alchemy_cycle(group_idx, slot_idx, slot_key)
                else:
                    self._alchemy_ready_pending[slot_key] = True
            if res.get("alchemy_start_ack") is False and self._alchemy_enabled.get(slot_key, False):
                if (time.monotonic() - self._alchemy_auto_sent_ts.get(slot_key, 0.0)) <= 6.0:
                    self._stop_slot_alchemy(
                        group_idx, slot_idx, slot_key, "Không thể khai lô tiếp (hết thảo dược / linh thạch hoặc đầy túi)."
                    )
            if res.get("bag_full") and self._alchemy_enabled.get(slot_key, False):
                self._stop_slot_alchemy(group_idx, slot_idx, slot_key, "Hành trang đã đầy.")
            loi_van_bolts = res.get("loi_van_bolts")
            if loi_van_bolts:
                self._auto_helper.handle_loi_van_bolts(slot_key, loi_van_bolts)
                if any(b.get("mode") == 4 for b in loi_van_bolts):
                    self.group_widgets[group_idx].slots[slot_idx].boost_fps_temporarily(3.0)

            boss_loot_lock_sec = res.get("boss_loot_lock_sec")
            if boss_loot_lock_sec is not None:
                self._auto_helper.handle_boss_loot_lock(slot_key, int(boss_loot_lock_sec))

            boss_killed = res.get("boss_killed")
            if boss_killed is not None:
                ch_bk = self.decoder.get_or_create_char(slot_key)
                bk_name = str(boss_killed.get("boss_name") or "").strip().lower()
                # Chỉ xử lý hạ Boss khi tên Boss trong gói 0x5a THỰC SỰ thuộc bản đồ hiện tại của acc này
                # (chặn hoàn toàn tín hiệu 0x5a toàn server từ Boss map khác gây nhả bám / nhảy & mất Top 3 gợi ý!)
                rt_map_bk = self._auto_helper._realtime_bosses.get(slot_key) or {}
                matched_local = any(
                    bk_name
                    and (
                        bk_name in str(rb.get("name") or "").lower()
                        or str(rb.get("name") or "").lower() in bk_name
                    )
                    for rb in rt_map_bk.values()
                )
                if not matched_local and bk_name:
                    rec_bn = self._auto_helper._recent_slot_boss_names.get(slot_key)
                    if rec_bn is not None and time.monotonic() < rec_bn[1] and (bk_name in rec_bn[0] or rec_bn[0] in bk_name):
                        matched_local = True
                if not matched_local and self._boss_radar is not None and bk_name:
                    matched_local = self._boss_radar.is_boss_name_on_map(bk_name, ch_bk.map_id)
                if matched_local:
                    for old_k in [k for k in self._seen_boss_engage if k[0] == slot_key]:
                        self._seen_boss_engage.pop(old_k, None)
                    self._auto_helper.handle_boss_killed(group_idx, slot_idx, slot_key, boss_killed)
                    # Vừa hạ Boss (trên map của Đội trưởng) -> tự ghim Top 3 Boss gợi ý lên đầu tab Real-Time!
                    if self._boss_radar is not None:
                        leader_sk = self._auto_helper.get_leader_slot_key()
                        leader_ch = self.decoder.characters.get(leader_sk) if leader_sk else None
                        if (
                            not leader_sk
                            or slot_key == leader_sk
                            or (leader_ch is not None and leader_ch.map_id == ch_bk.map_id)
                        ):
                            self._boss_radar.trigger_post_kill_suggestions(ch_bk.map_id, ch_bk.channel)

            boss_dir = res.get("boss_direct_msgs") or []
            boss_pick = res.get("boss_picked_msgs") or []
            tu_vi_gain = int(res.get("tu_vi_gain", 0) or 0)
            if boss_dir or boss_pick or tu_vi_gain > 0:
                self._auto_helper.handle_boss_reward_msgs(
                    slot_key, boss_dir, boss_pick, tu_vi_gain=tu_vi_gain
                )
            # Nổ Hũ động theo giá Chợ (≥ mốc cấu hình, mặc định 100.000 LT, loại bỏ trang bị)
            if boss_pick and self._market_scanner is not None:
                sl_jp_nm = self.group_widgets[group_idx].slots[slot_idx].display_name
                rare_names = {str(d.get("name", "")).lower() for d in (res.get("rare_drops") or [])}
                for p_txt in boss_pick:
                    s_p = str(p_txt or "").strip()
                    if s_p.startswith("+") and " " in s_p:
                        _, nm_p = s_p[1:].split(" ", 1)
                        nm_p = nm_p.strip()
                        if nm_p.lower() in rare_names:
                            continue
                        mkt_p = self._market_scanner.get_dynamic_jackpot_price(nm_p)
                        if mkt_p > 0:
                            p_fmt = f"{mkt_p:,}".replace(",", ".")
                            jp_msg = f"[{sl_jp_nm}] 🎰 Nhặt {nm_p} (Giá chợ ~{p_fmt} LT)"
                            self._append_log("Nổ Hũ", jp_msg)
                            self.toast_manager.show_toast(
                                f"🎰 Nổ Hũ Chợ · {sl_jp_nm}",
                                f"{nm_p} (~{p_fmt} LT)",
                                accent_color="#f2cc60",
                                timeout_ms=7000,
                            )
                            if self._boss_radar is not None:
                                self._boss_radar.play_sfx("loot_glisten")

            if res.get("party_invite_cd") or res.get("party_invite_busy"):
                self._auto_helper.handle_party_invite_feedback(
                    slot_key, bool(res.get("party_invite_cd")), bool(res.get("party_invite_busy"))
                )

            out_of_pot = res.get("out_of_potion")
            if out_of_pot:
                self._auto_helper.handle_watchdog_potion(group_idx, slot_idx, slot_key, str(out_of_pot))
            self_dead = res.get("self_dead")
            if self_dead is not None:
                self._auto_helper.handle_self_death(group_idx, slot_idx, slot_key, bool(self_dead))
            if res.get("revive_no_stones"):
                self._auto_helper.handle_revive_no_stones(group_idx, slot_idx, slot_key)
            if res.get("bag_full"):
                lbl_bf = self.group_widgets[group_idx].slots[slot_idx].display_name
                self._auto_helper.handle_bag_full(slot_key, lbl_bf)
            if res.get("loot_other_owner"):
                self._auto_helper.handle_loot_other_owner(slot_key)
            if res.get("boss_loot_same_device"):
                self._auto_helper.handle_boss_loot_same_device(slot_key)
            if res.get("than_thuc_ack") or res.get("than_thuc_sent") or (res.get("than_thuc_cd_sec") is not None):
                self._auto_helper.handle_than_thuc_feedback(
                    group_idx,
                    slot_idx,
                    slot_key,
                    ok=bool(res.get("than_thuc_ack", False)),
                    sent=bool(res.get("than_thuc_sent", False)),
                    cd_sec=res.get("than_thuc_cd_sec"),
                )

            party_state = res.get("party_state")
            if party_state is not None:
                self._auto_helper.handle_party_state(group_idx, slot_idx, slot_key, party_state, my_pid)

            party_invite = res.get("party_invite")
            if party_invite is not None:
                self._auto_helper.handle_party_invite(
                    group_idx,
                    slot_idx,
                    slot_key,
                    party_invite["inviter_pid"],
                    party_invite["inviter_name"],
                )

            trade_request = res.get("trade_request")
            if trade_request is not None:
                self._auto_helper.handle_trade_request(
                    group_idx,
                    slot_idx,
                    slot_key,
                    trade_request["sender_pid"],
                    trade_request["sender_name"],
                )

            leader_summon = res.get("leader_summon")
            if leader_summon is not None:
                self._auto_helper.handle_leader_summon(
                    group_idx,
                    slot_idx,
                    slot_key,
                    leader_summon["leader_pid"],
                    leader_summon["leader_name"],
                )

            drops_spawn = res.get("loot_drops_spawn") or []
            if drops_spawn:
                my_pid = self.decoder.my_player_ids.get(slot_key, -1)
                self._auto_helper.handle_loot_drops_spawn(group_idx, slot_idx, slot_key, drops_spawn, my_pid)

            drops_rm = res.get("loot_drops_remove") or []
            if drops_rm:
                self._auto_helper.handle_loot_drops_remove(slot_key, drops_rm)

            if res.get("portal_walk") or res.get("map_teleport") is not None:
                self._auto_helper.handle_leader_action(
                    slot_key, bool(res.get("portal_walk")), res.get("map_teleport")
                )

            gather_send = res.get("gather_send")
            rift_enter = res.get("rift_enter")
            if rift_enter is not None:
                self._auto_helper.handle_leader_rift_enter(
                    slot_key, rift_enter["raw"], int(rift_enter.get("eid", 0))
                )
            elif gather_send is not None:
                self._auto_helper.handle_leader_interact(
                    slot_key, raw, f"vật thể #{gather_send['node_id']} (0x13)"
                )
            elif res.get("dungeon_exit"):
                self._auto_helper.handle_leader_interact(
                    slot_key, raw, "qua cổng rời phó bản", max_dist=1000.0
                )

            gather_state_ah = res.get("gather_state")
            if gather_state_ah is not None:
                self._auto_helper.handle_gather_state(
                    slot_key,
                    int(gather_state_ah["state"]),
                    float(gather_state_ah.get("duration", 0.0)),
                    int(gather_state_ah.get("node_id", 0)),
                )

            if res.get("combat_ch_blocked") or res.get("pk_blocked") or res.get("unstuck_cd"):
                self._auto_helper.handle_block_flags(
                    group_idx,
                    slot_idx,
                    slot_key,
                    bool(res.get("combat_ch_blocked")),
                    bool(res.get("pk_blocked")),
                    bool(res.get("unstuck_cd")),
                )

    def _notify_thuong_gioi_upcoming(self, events: list) -> None:
        """Phát thông báo 1 lần duy nhất (Toast + Windows + Chuông nhẹ + Tin Nhanh) khi bất kỳ sự kiện Thượng Giới nào sắp mở (phase=1)."""
        now = time.monotonic()
        notified = getattr(self, "_notified_tg_upcoming", None)
        if notified is None:
            notified = {}
            self._notified_tg_upcoming = notified
        for old_e in [e for e, exp in notified.items() if now >= exp]:
            notified.pop(old_e, None)
        for ev in events:
            eid = int(ev.get("eid", 0))
            if eid <= 0 or eid in notified:
                continue
            rem_s = int(ev.get("rem_sec", 0) or 0)
            phase = int(ev.get("phase", 1) or 1)
            notified[eid] = now + max(300.0, float(rem_s) + 60.0)
            if self._auto_helper is not None:
                should_notify, ev_name = self._auto_helper.resolve_tg_event_notify(ev)
                if not should_notify:
                    continue
            else:
                ev_name = str(ev.get("ev_name") or "Sự kiện Thượng Giới")
            map_name = str(ev.get("map_name") or f"Map #{ev.get('map_id', 0)}")
            sub_name = str(ev.get("sub_name") or "").strip()
            loc_str = f"{map_name} ({sub_name})" if sub_name else map_name
            ch = int(ev.get("channel", 0) or 0)
            ch_str = f"Khu {ch}" if ch > 0 else "Mọi khu"
            rem_str = f"{rem_s // 60}p{rem_s % 60:02d}s" if rem_s >= 60 else f"{rem_s}s"
            tx, ty = int(ev.get("tx", 0)), int(ev.get("ty", 0))
            pos_str = f" · ({tx}, {ty})" if (tx > 0 or ty > 0) else ""
            status_str = str(ev.get("status") or "").strip()
            if phase == 2:
                title = f"🔥 Đang mở: {ev_name}"
                extra_st = f" · {status_str}" if status_str else ""
                detail = f"📍 {loc_str} · {ch_str} · ⏳ Còn {rem_str}{pos_str}{extra_st}"
                notice_txt = f"{ev_name} · {loc_str} · {ch_str} (còn {rem_str}){extra_st}"
            else:
                title = f"⚡ Thượng Giới sắp mở: {ev_name}"
                detail = f"📍 {loc_str} · {ch_str} · ⏳ Còn {rem_str}{pos_str}"
                notice_txt = f"{ev_name} · {loc_str} · {ch_str} (còn {rem_str})"
            self._append_log("Thượng Giới", f"{title} | {detail}")
            self.sidebar.add_important_notice("Thượng Giới", notice_txt, category="event")
            if self._boss_radar is not None:
                tg_snd = self._auto_helper.is_tg_sound_enabled() if self._auto_helper is not None else True
                tg_win = self._auto_helper.is_tg_win_notify_enabled() if self._auto_helper is not None else True
                tg_prof = self._auto_helper.get_tg_sound_profile() if self._auto_helper is not None else "xianxia_flute"
                self._boss_radar._trigger_alert(
                    title, detail, win_notify=tg_win, cycles=1, force_sound=tg_snd, profile_override=tg_prof
                )
            else:
                self.toast_manager.show_toast(title, detail, accent_color="#f2cc60", timeout_ms=10000)

    def _handle_map_event_completion(
        self,
        slot_key: str,
        cur_map_id: int,
        completed_list: list,
        active_list: list,
        cur_channel: int = 0,
    ) -> None:
        """Phát chuông + Toast + Tin Nhanh khi hoàn thành / kết thúc sự kiện trong map hiện tại (Nguyên Khí 120đ, Liệt Phùng, Đoạt Xá, Quy Khư, Lôi Vân, Bia, Uyên Khích)."""
        now = time.monotonic()
        notified = getattr(self, "_notified_map_ev_done", None)
        if notified is None:
            notified = {}
            self._notified_map_ev_done = notified
        for old_k in [k for k, exp in notified.items() if now >= exp]:
            notified.pop(old_k, None)

        def _fire_done(ev_d: dict) -> None:
            eid = int(ev_d.get("eid", 0) or 0)
            mid = int(ev_d.get("map_id", 0) or 0)
            if eid <= 0:
                return
            dkey = (eid, mid)
            if dkey in notified:
                return
            notified[dkey] = now + 600.0
            ev_name = str(ev_d.get("ev_name") or "Sự kiện")
            map_name = str(ev_d.get("map_name") or f"Map #{mid}")
            reason = str(ev_d.get("reason") or "Hoàn thành").strip()
            title = f"🎉 Hoàn thành sự kiện: {ev_name}"
            detail = f"📍 {map_name} · {reason}"
            self._append_log("Sự kiện", f"{title} | {detail}")
            self.sidebar.add_important_notice("Sự kiện", f"✅ {ev_name} · {map_name} ({reason})", category="event")
            self.toast_manager.show_toast(title, detail, accent_color="#3fb950", timeout_ms=9000)
            if self._boss_radar is not None:
                tg_snd = self._auto_helper.is_tg_sound_enabled() if self._auto_helper is not None else True
                if tg_snd:
                    ed_prof = self._auto_helper.get_event_done_sound_profile() if self._auto_helper is not None else "xianxia_guzheng"
                    self._boss_radar.play_sfx(ed_prof, cycles=1)

        # 1) Tín hiệu hoàn thành trực tiếp (nhận quà / 120 điểm / phase=3 / từ khóa hoàn thành)
        completed_eids: set = set()
        for ev in completed_list:
            mid = int(ev.get("map_id", 0) or 0)
            ev_ch = int(ev.get("channel", 0) or 0)
            if ev_ch > 0 and cur_channel > 0 and ev_ch != cur_channel:
                continue
            has_rew = bool(ev.get("has_reward", False))
            if has_rew or (cur_map_id > 0 and mid == cur_map_id):
                completed_eids.add(int(ev.get("eid", 0) or 0))
                _fire_done(ev)

        # 2) Fallback: sự kiện đang chạy (phase=2) trên map hiện tại vừa biến mất khỏi 0x7B trong khi nhân vật vẫn ở nguyên map đó
        prev_map_tracker = getattr(self, "_slot_active_map_evs", None)
        if prev_map_tracker is None:
            prev_map_tracker = {}
            self._slot_active_map_evs = prev_map_tracker

        if cur_map_id <= 0:
            prev_map_tracker.pop(slot_key, None)
            return

        cur_local: dict[int, dict] = {}
        for aev in active_list:
            if int(aev.get("map_id", 0) or 0) == cur_map_id:
                aeid = int(aev.get("eid", 0) or 0)
                if aeid > 0:
                    cur_local[aeid] = aev

        prev_rec = prev_map_tracker.get(slot_key)
        if prev_rec is not None:
            prev_mid, prev_evs, prev_ts = prev_rec
            if prev_mid == cur_map_id and (now - prev_ts) <= 25.0:
                for peid, pev in prev_evs.items():
                    if peid not in cur_local and peid not in completed_eids:
                        done_copy = dict(pev)
                        done_copy["reason"] = "Sự kiện đã kết thúc"
                        _fire_done(done_copy)
        prev_map_tracker[slot_key] = (cur_map_id, cur_local, now)

    def _on_market_watch_alert(
        self,
        tag_key: str,
        short_label: str,
        title: str,
        detail: str,
        count_inc: int = 1,
    ) -> None:
        if tag_key in ("mkt_good_hdb", "mkt_good_ct"):
            is_hdb = tag_key == "mkt_good_hdb"
            col = "#d2a8ff" if is_hdb else "#ffa657"
            bg = "#231838" if is_hdb else "#2d1e0e"
            total = self.log_panel.push_sticker_tag(
                tag_key,
                detail,
                label=short_label,
                color=col,
                bg=bg,
                count_inc=count_inc,
            )
            toast_title = f"{'🎯 HBĐ' if is_hdb else '🏪 CT'} · {total} đồ ngon"
            toast_body = "Xem chi tiết món tại tab 📈 Chợ."
            self.toast_manager.show_toast(
                toast_title,
                toast_body,
                accent_color=col,
                timeout_ms=9000,
                stack_key=tag_key,
            )
            now_s = time.monotonic()
            sfx_map: dict[str, float] = getattr(self, "_mkt_good_sfx_ts", {})
            if not hasattr(self, "_mkt_good_sfx_ts"):
                self._mkt_good_sfx_ts = sfx_map
            if self._boss_radar is not None and (now_s - float(sfx_map.get(tag_key, 0.0))) >= 4.0:
                sfx_map[tag_key] = now_s
                self._boss_radar.play_sfx("xianxia_guzheng")
            return

        self.log_panel.push_sticker_tag(
            tag_key, detail, label=short_label, color="#ffa657", bg="#2d1e0e", count_inc=count_inc
        )
        self._append_log("Canh Chợ", f"🛒 {detail}")
        self.toast_manager.show_toast(title, detail, accent_color="#ffa657", timeout_ms=9000)
        if self._boss_radar is not None:
            self._boss_radar.play_sfx("xianxia_guzheng")

    @staticmethod
    def _make_divider() -> QLabel:
        div = QLabel("|")
        div.setStyleSheet("color: #3c4450;")
        return div

    def _apply_dark_theme(self) -> None:
        self.setStyleSheet(build_app_stylesheet())

    def _restore_initial_state(self) -> None:
        saved_mem = self.config.data.get("mem_tier", "low")
        idx = self.cmb_mem.findData(saved_mem)
        if idx >= 0:
            self.cmb_mem.setCurrentIndex(idx)

        saved_low_gpu = bool(self.config.data.get("low_gpu_bg", False))
        self.btn_low_gpu.setChecked(saved_low_gpu)
        for gw in self.group_widgets:
            gw.low_gpu_bg = saved_low_gpu

        saved_mini = bool(self.config.data.get("mini_strip", True))
        self.btn_mini_strip.blockSignals(True)
        self.btn_mini_strip.setChecked(saved_mini)
        self.btn_mini_strip.blockSignals(False)
        for gw in self.group_widgets:
            gw.mini_strip_enabled = saved_mini

        saved_mode = self.config.data.get("view_mode", 4)
        if saved_mode not in (1, 4, 8):
            saved_mode = 4
        for gw in self.group_widgets:
            gw.set_view_mode(saved_mode)

        saved_group = int(self.config.data.get("active_group", 0))
        if not (0 <= saved_group < len(self.group_widgets)):
            saved_group = 0

        self.group_stack.setCurrentIndex(saved_group)
        for gw in self.group_widgets:
            for sl in gw.slots:
                self._apply_dong_phu_cache_to_slot(sl, sl.display_name)
        self._sync_ui_state()

        self._append_log(
            "Hệ thống",
            f"TuTienManager v7.0 sẵn sàng (Xem {saved_mode} ô, RAM={saved_mem}, Nhẹ GPU={'BẬT' if saved_low_gpu else 'TẮT'}). "
            "Đã nâng cấp: Câu cá ẩn tab 100% + tự giải 3 Mini-game (Ngư Ảnh · Thủy Tiễn · Linh Hoàn), Giữ tầm Boss 165–240px + Dash, Lôi Vân luôn về vòng mây, bỏ Quái Tinh Anh, phân tách Tin Nhanh vs Log & Sticker Tag nhấp nháy.",
        )

    def _start_system_monitor(self) -> None:
        psutil.cpu_percent(interval=None)
        self._sys_timer = QTimer(self)
        self._sys_timer.setInterval(2000)
        self._sys_timer.timeout.connect(self._update_system_stats)
        self._sys_timer.start()
        self._update_system_stats()

    def _update_system_stats(self) -> None:
        cpu = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory().percent
        self.lbl_sys_stats.setText(f"CPU {cpu:.0f}% · RAM {mem:.0f}%")
        if self._auto_helper is not None:
            self._auto_helper.check_ws_heartbeats(timeout_sec=50.0)

    def _current_group(self) -> GroupGridWidget:
        return self.group_widgets[self.group_stack.currentIndex()]

    def _get_current_game_url(self) -> str:
        tier = self.cmb_mem.currentData() or "low"
        return self.config.get_game_url(tier)

    def _start_boss_badge_blink(self) -> None:
        if not self._boss_badge_blink_timer.isActive():
            self._boss_badge_blink_state = False
            self._tick_boss_badge_blink()
            self._boss_badge_blink_timer.start()

    def _tick_boss_badge_blink(self) -> None:
        self._boss_badge_blink_state = not self._boss_badge_blink_state
        self.btn_boss_badge.setStyleSheet(
            self._boss_badge_style_red if self._boss_badge_blink_state else self._boss_badge_style_yellow
        )

    def _stop_boss_badge_blink(self) -> None:
        if self._boss_badge_blink_timer.isActive():
            self._boss_badge_blink_timer.stop()
        self.btn_boss_badge.setStyleSheet(self._boss_badge_style_normal)

    def _focus_boss_radar_tab(self) -> None:
        self._stop_boss_badge_blink()
        if not self.sidebar.isVisible():
            self._toggle_sidebar()
        if self._boss_radar is not None:
            self.sidebar.module_tabs.setCurrentWidget(self._boss_radar)

    def _on_boss_teleport_requested(self, map_id: int, channel: int, boss_name: str) -> None:
        """Bấm nút ⚡ trên thẻ Boss Real-Time / Top 3 Gợi ý -> tele thẳng 1 gói đúng Khu (không dính debuff 60s) cho Đội trưởng + thành viên đã tham gia Boss vừa hạ."""
        if self._auto_helper is not None:
            self._auto_helper.teleport_boss_party(map_id, channel, boss_name)
            return
        gw = self._current_group()
        target_slot = gw.slots[gw.focused_slot] if gw.slots[gw.focused_slot].is_open else None
        if target_slot is None:
            for sl in gw.slots:
                if sl.is_open:
                    target_slot = sl
                    break
        if target_slot is None:
            self._append_log("Boss Radar", "Chưa có ô game nào đang mở để bay tới Boss.")
            return
        if channel > 0:
            target_slot.send_ws_bytes(b"\x11" + encode_zigzag_varint(map_id) + encode_zigzag_varint(channel - 1) + b"\x02")
        else:
            target_slot.send_ws_bytes(b"\x11" + encode_zigzag_varint(map_id) + b"\x00\x00")
        self._append_log(
            "Boss Radar",
            f"⚡ [{target_slot.display_name}] Bay thẳng tới {boss_name} (Map #{map_id} · Khu {max(1, channel)})!",
        )

    def _sync_ui_state(self) -> None:
        active_idx = self.group_stack.currentIndex()
        gw = self.group_widgets[active_idx]
        is_overview = self.content_stack.currentIndex() == 1

        mode_id = 0 if is_overview else (4 if gw.view_mode == 8 else gw.view_mode)
        mode_btn = self.mode_btn_group.button(mode_id)
        if mode_btn:
            mode_btn.setChecked(True)

        # Cập nhật thanh tab tài khoản kéo thả được
        self._syncing_tabs = True
        try:
            for s_idx, slot in enumerate(gw.slots):
                dot = "🟢" if slot.state == "running" else ("🟡" if slot.state == "loading" else ("🔴" if slot.state == "error" else "⚪"))
                self.quick_tab_bar.setTabText(s_idx, f"{dot} {slot.display_name}")
            if not is_overview and 0 <= gw.focused_slot < self.quick_tab_bar.count():
                self.quick_tab_bar.setCurrentIndex(gw.focused_slot)
        finally:
            self._syncing_tabs = False

        self.sidebar.refresh_from_groups(self.group_widgets, active_idx)
        if not is_overview and 0 <= gw.focused_slot < len(gw.slots):
            f_sk = f"G{active_idx + 1}S{gw.focused_slot + 1}"
            self.sidebar.set_active_notice_slot(f_sk, gw.slots[gw.focused_slot].display_name)
            if self._boss_radar is not None:
                ch_f = self.decoder.characters.get(f_sk)
                sl_f_nm = gw.slots[gw.focused_slot].display_name if 0 <= gw.focused_slot < len(gw.slots) else f_sk
                self._boss_radar.set_active_boss_kills(
                    ch_f.boss_daily_kills if ch_f else {}, slot_key=f_sk, char_name=sl_f_nm
                )
        self.overview_widget.refresh(self.group_widgets, self.decoder.characters, self._auto_helper)
        if self._auto_helper is not None:
            self._auto_helper.refresh_slots()
        if self._ws_inspector is not None:
            self._ws_inspector.refresh_slots()
        if self._fishing_helper is not None:
            self._fishing_helper.refresh_slots()
        if self._reforge_helper is not None:
            self._reforge_helper.refresh_slots()
        if self._dps_meter is not None:
            self._dps_meter.refresh_slots()

    def _toggle_sidebar(self) -> None:
        showing = not self.sidebar.isVisible()
        self.sidebar.setVisible(showing)
        self.btn_show_sidebar.setVisible(not showing)

    def _set_overview_active(self, active: bool) -> None:
        for gw in self.group_widgets:
            gw.set_overview_active(active)

    def _on_group_selected(self, group_index: int) -> None:
        self.content_stack.setCurrentIndex(0)
        self._set_overview_active(False)
        self.group_stack.setCurrentIndex(group_index)
        self.config.set_setting("active_group", group_index)
        self.context.active_group_changed.emit(group_index)
        self._sync_ui_state()

    def _on_view_mode_selected(self, mode: int) -> None:
        if mode == 0:
            self.content_stack.setCurrentIndex(1)
            self._set_overview_active(True)
            self.overview_widget.refresh(self.group_widgets, self.decoder.characters, self._auto_helper, force=True)
            self._sync_ui_state()
            return

        self.content_stack.setCurrentIndex(0)
        self._set_overview_active(False)
        self._current_group().set_view_mode(mode)
        self.config.set_setting("view_mode", mode)
        self._append_log("Giao diện", f"Chuyển sang chế độ xem {mode} cửa sổ")

    def _on_quick_account_clicked(self, slot_index: int) -> None:
        if 0 <= slot_index < len(self._current_group().slots):
            self.content_stack.setCurrentIndex(0)
            self._set_overview_active(False)
            self._current_group().set_focused_slot(slot_index)

    def _on_quick_tab_moved(self, from_idx: int, to_idx: int) -> None:
        if self._syncing_tabs or from_idx == to_idx:
            return
        g_idx = self.group_stack.currentIndex()
        # Di chuyển dữ liệu nhân vật trong decoder theo thứ tự tab mới
        g_num = g_idx + 1
        old_chars = [self.decoder.characters.pop(f"G{g_num}S{i + 1}", None) for i in range(4)]
        old_pids = [self.decoder.my_player_ids.pop(f"G{g_num}S{i + 1}", None) for i in range(4)]
        old_chars.insert(to_idx, old_chars.pop(from_idx))
        old_pids.insert(to_idx, old_pids.pop(from_idx))
        for i in range(4):
            k = f"G{g_num}S{i + 1}"
            if old_chars[i] is not None:
                self.decoder.characters[k] = old_chars[i]
            if old_pids[i] is not None:
                self.decoder.my_player_ids[k] = old_pids[i]

        self.config.move_slot(g_idx, from_idx, to_idx)
        self._current_group().move_slot(from_idx, to_idx)
        if self._auto_helper is not None:
            self._auto_helper.move_slot(g_idx, from_idx, to_idx)
        if hasattr(self, "sidebar") and self.sidebar is not None:
            self.sidebar.move_slot(g_idx, from_idx, to_idx)
        if self._fishing_helper is not None:
            self._fishing_helper.move_slot(g_idx, from_idx, to_idx)
        if self._reforge_helper is not None:
            self._reforge_helper.move_slot(g_idx, from_idx, to_idx)
        self._sync_ui_state()
        self._append_log("Giao diện", f"Đã kéo tab vị trí {from_idx + 1} -> {to_idx + 1} (đã đồng bộ setting Auto & lưu thứ tự)")

    def _jump_to_slot(self, group_idx: int, slot_idx: int) -> None:
        self.content_stack.setCurrentIndex(0)
        self._set_overview_active(False)
        self.group_stack.setCurrentIndex(group_idx)
        self.group_widgets[group_idx].set_focused_slot(slot_idx)
        self._sync_ui_state()

    def _on_low_gpu_toggled(self, checked: bool) -> None:
        self.config.set_setting("low_gpu_bg", checked)
        for gw in self.group_widgets:
            gw.low_gpu_bg = checked
            gw._apply_layout()
        self._append_log("Hiệu năng", f"Chế độ Nhẹ GPU & Adaptive FPS: {'BẬT' if checked else 'TẮT'}")

    def _on_mini_strip_toggled(self, checked: bool) -> None:
        self.config.set_setting("mini_strip", checked)
        for gw in self.group_widgets:
            gw.set_mini_strip_enabled(checked)
        self._append_log("Giao diện", f"Thanh màn hình thu nhỏ bên phải (1×1): {'BẬT' if checked else 'TẮT'}")

    def _on_team_follow_master_toggled(self, checked: bool) -> None:
        if self._auto_helper is not None:
            self._auto_helper.set_follow_master_enabled(checked)

    def _sync_team_follow_btn(self, enabled: bool) -> None:
        if self.btn_team_follow.isChecked() != enabled:
            self.btn_team_follow.blockSignals(True)
            self.btn_team_follow.setChecked(enabled)
            self.btn_team_follow.blockSignals(False)

    def _on_team_dodge_master_toggled(self, checked: bool) -> None:
        self.btn_team_dodge.setText("⚔ Đánh Boss" if checked else "⚔ Tắt Boss")
        if self._auto_helper is not None:
            self._auto_helper.set_boss_dodge_master_enabled(checked)

    def _sync_team_dodge_btn(self, enabled: bool) -> None:
        self.btn_team_dodge.setText("⚔ Đánh Boss" if enabled else "⚔ Tắt Boss")
        if self.btn_team_dodge.isChecked() != enabled:
            self.btn_team_dodge.blockSignals(True)
            self.btn_team_dodge.setChecked(enabled)
            self.btn_team_dodge.blockSignals(False)

    def _on_team_summon_master_toggled(self, checked: bool) -> None:
        self.btn_team_summon.setText("🌀 Tele" if checked else "🌀 Tắt Tele")
        if self._auto_helper is not None:
            self._auto_helper.set_summon_master_enabled(checked)

    def _sync_team_summon_btn(self, enabled: bool) -> None:
        self.btn_team_summon.setText("🌀 Tele" if enabled else "🌀 Tắt Tele")
        if self.btn_team_summon.isChecked() != enabled:
            self.btn_team_summon.blockSignals(True)
            self.btn_team_summon.setChecked(enabled)
            self.btn_team_summon.blockSignals(False)

    def _on_team_farm_master_toggled(self, checked: bool) -> None:
        self.btn_team_farm.setText("🗡 Farm" if checked else "🗡 Tắt Farm")
        if self._auto_helper is not None:
            self._auto_helper.set_farm_master_enabled(checked)

    def _sync_team_farm_btn(self, enabled: bool) -> None:
        self.btn_team_farm.setText("🗡 Farm" if enabled else "🗡 Tắt Farm")
        if self.btn_team_farm.isChecked() != enabled:
            self.btn_team_farm.blockSignals(True)
            self.btn_team_farm.setChecked(enabled)
            self.btn_team_farm.blockSignals(False)

    def _on_team_khai_khau_master_toggled(self, checked: bool) -> None:
        self.btn_team_khai_khau.setText("⚡ Khai khẩu" if checked else "⚡ Tắt Khai")
        if self._auto_helper is not None:
            self._auto_helper.set_khai_khau_master_enabled(checked)

    def _sync_team_khai_khau_btn(self, enabled: bool) -> None:
        self.btn_team_khai_khau.setText("⚡ Khai khẩu" if enabled else "⚡ Tắt Khai")
        if self.btn_team_khai_khau.isChecked() != enabled:
            self.btn_team_khai_khau.blockSignals(True)
            self.btn_team_khai_khau.setChecked(enabled)
            self.btn_team_khai_khau.blockSignals(False)

    def _reset_home_confirm(self) -> None:
        self._home_confirm_pending = False
        self._home_confirm_timer.stop()
        self.btn_team_home.setToolTip("Bấm 2 lần để xác nhận gửi lệnh Giải kẹt về làng (0x1e) cho toàn bộ các ô đang mở trong nhóm")
        self.btn_team_home.setStyleSheet("")

    def _cmd_team_unstuck_home(self) -> None:
        if not self._home_confirm_pending:
            self._home_confirm_pending = True
            # Giữ nguyên chữ '🏠 Về làng' để KHÔNG thay đổi kích thước nút / biến dạng UI; chỉ đổi màu nền đỏ nổi bật!
            self.btn_team_home.setToolTip("⚠ Bấm lần nữa trong 4 giây để XÁC NHẬN gửi lệnh Về làng cho cả nhóm!")
            self.btn_team_home.setStyleSheet(
                "QPushButton { background-color: #da3633; color: #ffffff; border: 1px solid #ff7b72; font-weight: bold; }"
            )
            self._home_confirm_timer.start()
            return
        self._reset_home_confirm()
        gw = self._current_group()
        open_slots = [sl for sl in gw.slots if sl.is_open]
        delay_ms = 0
        for idx, sl in enumerate(open_slots):
            if idx == 0:
                sl.send_ws_bytes(b"\x1e")
            else:
                delay_ms += random.randint(100, 280)
                QTimer.singleShot(
                    delay_ms,
                    lambda target_sl=sl: target_sl.is_open and target_sl.send_ws_bytes(b"\x1e"),
                )
        if self._auto_helper is not None:
            self._auto_helper.notify_team_home_sent(4.5)
        self._append_log("Lệnh đội", f"🏠 Đã gửi lệnh Giải kẹt về làng (0x1e) cho {len(open_slots)} cửa sổ.")

    def _on_mem_changed(self) -> None:
        tier = self.cmb_mem.currentData()
        self.config.set_setting("mem_tier", tier)
        self._append_log("Cấu hình", f"Đã chọn RAM='{tier}' (áp dụng cho ô mở mới hoặc tải lại)")

    def _open_visible_current_group(self) -> None:
        self.content_stack.setCurrentIndex(0)
        self._set_overview_active(False)
        self._current_group().open_visible_slots()

    def _mute_current_group(self) -> None:
        gw = self._current_group()
        gw.set_all_muted(True)
        self._append_log("Âm thanh", f"Đã tắt tiếng toàn bộ Nhóm {gw.group_index + 1}")

    def _reset_window_layout(self) -> None:
        """Định hình lại kích thước chuẩn cho Sidebar (358px), khung game và thanh Log dưới."""
        if not self.sidebar.isVisible():
            self.sidebar.setVisible(True)
            self.btn_show_sidebar.setVisible(False)
        total_w = max(960, self.width())
        sb_w = 358
        self.main_h_splitter.setSizes([sb_w, max(560, total_w - sb_w)])
        total_h = max(600, self.height())
        log_h = 140
        self.v_splitter.setSizes([max(420, total_h - log_h - 110), log_h])
        self.bottom_h_splitter.setSizes([660, 540])
        if self._tien_khu is not None:
            self._tien_khu.reposition_overlay()
        self._append_log("Giao diện", "📐 Đã định hình lại kích thước chuẩn cho Sidebar (358px) & cửa sổ game.")

    def _get_quick_status_data(self) -> tuple:
        g_idx = self.group_stack.currentIndex()
        slots = self.group_widgets[g_idx].slots if (0 <= g_idx < len(self.group_widgets)) else []
        real_leaders = self._auto_helper.get_real_leader_slot_keys() if self._auto_helper is not None else set()
        return g_idx, slots, self.decoder.characters, real_leaders

    def _cmd_team_form_party(self) -> None:
        if self._auto_helper is None:
            self._append_log("Tổ đội", "⚠ Module Auto chưa sẵn sàng.")
            return
        self._auto_helper.start_party_formation(auto_retry=True)

    def _cmd_transfer_leader(self, target_pid: int = 0) -> None:
        if self._auto_helper is None:
            self._append_log("Tổ đội", "⚠ Module Auto chưa sẵn sàng.")
            return
        self._auto_helper.transfer_party_leader(target_pid=target_pid)

    def _on_toggle_log(self, checked: bool) -> None:
        self.bottom_h_splitter.setVisible(checked)
        if hasattr(self, "quick_status_panel") and hasattr(self.quick_status_panel, "_tick_timer"):
            if checked:
                if not self.quick_status_panel._tick_timer.isActive():
                    self.quick_status_panel._tick_timer.start()
                self.quick_status_panel.refresh()
            else:
                self.quick_status_panel._tick_timer.stop()

    def _on_slot_renamed(self, group_idx: int, slot_idx: int, new_name: str) -> None:
        self.config.update_slot(group_idx, slot_idx, name=new_name)
        self._sync_ui_state()

    def _on_slot_mute_changed(self, group_idx: int, slot_idx: int, muted: bool) -> None:
        self.config.update_slot(group_idx, slot_idx, muted=muted)

    def _on_slot_credentials_changed(self, group_idx: int, slot_idx: int, creds: dict) -> None:
        self.config.update_slot(group_idx, slot_idx, **creds)

    def _on_slot_state_changed(self, group_idx: int, slot_idx: int, state: str) -> None:
        self.context.slot_state_changed.emit(group_idx, slot_idx, state)
        self._sync_ui_state()

    def _append_log(self, source: str, message: str) -> None:
        panel = getattr(self, "log_panel", None)
        if panel is None:
            diag_log(f"APP:{source}", message)
            return
        panel.append_log(source, message)

    def _confirm_close_current_group(self) -> None:
        """Hỏi xác nhận trước khi đóng toàn bộ cửa sổ game trong nhóm + chống bấm nhầm ngay sau khi tắt Toast."""
        if (time.monotonic() - float(getattr(self.toast_manager, "last_dismiss_ts", 0.0))) < 0.45:
            return
        gw = self._current_group()
        open_cnt = sum(1 for sl in gw.slots if sl.is_open)
        if open_cnt <= 0:
            return
        ans = QMessageBox.question(
            self,
            "Xác nhận đóng toàn bộ cửa sổ",
            f"Bạn có chắc chắn muốn TẮT toàn bộ {open_cnt} cửa sổ đang mở trong Nhóm {gw.group_index + 1} không?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            gw.close_all_slots()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "toast_manager") and self.toast_manager is not None:
            self.toast_manager.reposition()
        if self._tien_khu is not None:
            self._tien_khu.reposition_overlay()

    def closeEvent(self, event: QCloseEvent) -> None:
        total_open = sum(1 for gw in self.group_widgets for sl in gw.slots if sl.is_open)
        if total_open > 0:
            ans = QMessageBox.question(
                self,
                "Xác nhận thoát TuTienManager",
                f"Đang có {total_open} cửa sổ game đang mở.\nBạn có chắc chắn muốn đóng toàn bộ ứng dụng không?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        for t_attr in ("_sys_timer", "_overview_refresh_timer", "_boss_badge_blink_timer"):
            tmr = getattr(self, t_attr, None)
            if tmr is not None:
                try:
                    tmr.stop()
                except Exception as _exc:
                    log_suppressed('main.closeEvent', _exc)
        if hasattr(self, "sidebar") and hasattr(self.sidebar, "_notice_expire_timer"):
            try:
                self.sidebar._notice_expire_timer.stop()
            except Exception as _exc:
                log_suppressed('main.closeEvent', _exc)
        if hasattr(self, "quick_status_panel") and hasattr(self.quick_status_panel, "_tick_timer"):
            try:
                self.quick_status_panel._tick_timer.stop()
            except Exception as _exc:
                log_suppressed('main.closeEvent', _exc)
        if hasattr(self, "_knowledge_worker") and self._knowledge_worker is not None:
            try:
                if self._knowledge_worker.isRunning():
                    self._knowledge_worker.quit()
                    self._knowledge_worker.wait(500)
            except Exception as _exc:
                log_suppressed('main.closeEvent', _exc)
        try:
            get_telegraph_kb(BASE_DIR).save(force=True)
        except Exception as _exc:
            log_suppressed('main.closeEvent', _exc)
        from compute_worker import shutdown_compute_worker
        shutdown_compute_worker()
        from diag_logger import flush_diag_logger
        flush_diag_logger()
        self.sidebar.shutdown_modules()
        for gw in self.group_widgets:
            gw.close_all_slots()
        self.profile_factory.clear_all()
        super().closeEvent(event)


def main() -> int:
    # Khởi tạo Diagnostic File Logger (memory/logs/diag_YYYYMMDD.log) bắt lỗi AutoLogin, Python, Qt, JS & Module
    init_diag_logger(BASE_DIR)
    # Ghi nhận dấu vết native crash (nếu có) ra memory/crash.log
    try:
        crash_log = BASE_DIR / "memory" / "crash.log"
        crash_log.parent.mkdir(parents=True, exist_ok=True)
        faulthandler.enable(file=open(crash_log, "a", encoding="utf-8"), all_threads=True)
    except Exception as _exc:
        log_suppressed('main.main', _exc)
    app = QApplication(sys.argv)
    app.setApplicationName("TuTienManager")
    window = TuTienManagerWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
