from diag_logger import log_suppressed
from collections import deque
import json
import math
import os
import random
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Set, Tuple

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app_context import AppContext
from boss_catalog import BOSS_ID_TO_INFO, THUONG_GIOI_MAP_IDS, UYEN_BOSS_TYPES
from boss_patterns import get_weapon_combat_band
from diag_logger import diag_log
from modules.base_module import BaseModule
from nav_grid import NavGridManager
from packet_decoder import MAP_ID_TO_NAME, CharacterState, _ITEM_ID_TO_NAME, encode_zigzag_varint


from modules.auto import (
    AutoBossCombatMixin,
    DesyncMixin,
    DungeonMixin,
    EventsMixin,
    FarmMixin,
    KhaiKhauMixin,
    PartyFollowMixin,
)


class AutoHelperModule(
    DesyncMixin,
    KhaiKhauMixin,
    DungeonMixin,
    AutoBossCombatMixin,
    EventsMixin,
    FarmMixin,
    PartyFollowMixin,
    BaseModule,
):
    """
    Module 🤖 Auto Phụ trợ (100% WebSocket + phím nền không cướp focus 1x1, bật/tắt riêng từng cửa sổ):
    - ♻ Tự hồi sinh tức thì khi tử vong (0x5e / 0x68 -> SEND 0e 02).
    - 🤝 Tự chấp nhận lời mời Tổ đội từ danh sách tin cậy (0x66 03 -> SEND 16 0c <pid> 02 00).
    - 🌀 Tự đáp ứng Dịch chuyển của Đội trưởng (chờ tối đa 6s nếu Đội trưởng tử vong; sau khi tới nơi tự bật Tự đánh H nếu chưa bật).
    - 💰 Tự nhặt đồ vô chủ rơi từ Boss (0x4e owner_pid=0 -> SEND 0c <drop_id> 02 với độ trễ ngẫu nhiên 120–240ms).
    - 🏃 Tự đi theo Đội trưởng (bám vết chân 0x09 không kẹt tường, qua cổng đi bộ, tele 0x11, giải kẹt 0x1e khi bị quái đánh chặn đổi khu).
    """

    module_id = "auto_helper"
    title = "🤖 Auto"

    follow_master_changed = Signal(bool)
    boss_dodge_master_changed = Signal(bool)
    summon_master_changed = Signal(bool)
    farm_master_changed = Signal(bool)
    khai_khau_master_changed = Signal(bool)
    elite_detected = Signal(str, str, int)  # (slot_key, message, eid) -> đẩy lên ô Tin Nhanh của đúng tab (chống spam theo eid)
    personal_notice_ready = Signal(str, str, str, str)  # (slot_key, label, message, category) -> đẩy vào ô Tin Nhanh từng nhân vật
    transfer_candidates_changed = Signal(list, int)  # ([(pid, label), ...], preferred_pid) -> ComboBox Chuyển ĐT 1-click

    TRAIL_STEP_DIST = 140.0
    FOLLOW_STOP_DIST = 135.0      # Dừng khi đã vào gần Đội trưởng <= ~2.1 ô
    FOLLOW_START_DIST = 210.0     # Chỉ bắt đầu chạy lại khi Đội trưởng đi xa > ~3.3 ô (chống giật tới lui)
    AXIS_DEADZONE = 55.0          # Vùng chết mỗi trục ~0.85 ô để không lắc trái/phải
    TRAIL_WAYPOINT_ARRIVE = 70.0

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(context, parent)
        self.cfg: Dict[str, Any] = self.context.get_module_config(
            self.module_id,
            {
                "revive_delay_ms": 200,
                "wait_leader_sec": 6,
                "trusted_inviters": [],
                "trusted_traders": [],
                "trusted_contacts": [],
                "auto_trade_enabled": True,
                "leader_slot_key": "G1S1",
                "follow_master_enabled": True,
                "boss_dodge_master_enabled": True,
                "summon_master_enabled": True,
                "farm_master_enabled": True,
                "khai_khau_master_enabled": True,
                "party_auto_maintain": False,
                "thuong_gioi_events": {},  # "0x15" -> {"name": "Vạn Yêu Khích", "muted": False}
                "slots": {},  # slot_key -> {revive, party, summon, loot, follow, squad, dodge_boss, farm_mob, spam_skill}
            },
        )

        self._slot_rows: List[dict] = []
        self._updating_ui = False

        # Runtime state
        self._last_revive_ts: Dict[str, float] = {}
        self._revive_pending: Set[str] = set()
        self._last_party_state: Dict[str, dict] = {}
        self._pending_summons: Dict[str, dict] = {}
        self._summon_timers: Dict[str, QTimer] = {}
        self._pending_auto_combat: Set[str] = set()

        # Loot drop tracking (lưu toàn bộ đồ rơi đang còn trên đất)
        self._active_drops: Dict[str, Dict[int, dict]] = {}  # slot_key -> {drop_id: {item_id, x, y, owner_pid, spawn_ts, last_try_ts, my_pid}}
        self._loot_blacklist: Dict[str, Dict[int, float]] = {}  # slot_key -> {drop_id: expire_ts} (đồ người khác bị server từ chối)
        self._loot_last_sent_did: Dict[str, int] = {}  # slot_key -> drop_id vừa gửi SEND 0x0c gần nhất
        self._loot_last_sched_ts: Dict[str, float] = {}

        # Follow-leader v2 tracking (chạy thẳng tới vị trí hiện tại của Đội trưởng, bỏ hoàn toàn trail)
        self._slot_char: Dict[str, CharacterState] = {}
        self._slot_pos: Dict[str, Tuple[int, int, bool]] = {}
        self._leader_dead: bool = False
        self._follower_last_tele_ts: Dict[str, float] = {}
        self._follower_last_ch_ts: Dict[str, float] = {}
        self._follower_pk_until: Dict[str, float] = {}
        self._follower_unstuck_cd_until: Dict[str, float] = {}
        self._follower_unstuck_retele: Dict[str, Tuple[int, int]] = {}  # slot -> (target_map, target_ch)
        self._follower_stuck_pos: Dict[str, Tuple[int, int, float]] = {}
        self._follower_sidestep_until: Dict[str, Tuple[float, int, int]] = {}  # slot -> (until_ts, sx, sy)
        self._follower_sidestep_dir: Dict[str, int] = {}  # +1 / -1 xoay trái/phải khi lách tường
        self._follower_moving: Dict[str, bool] = {}  # hysteresis: đang di chuyển hay đã đứng yên gần ĐT
        self._follower_channeling_until: Dict[str, float] = {}  # khóa không chạy WASD khi đang vận 0x5c (Vẫn Thạch/Kệ Sách/Dược)

        # Watchdog thụ động (cảnh báo hết đan, tự kết nối lại khi rớt mạng/bảo trì)
        self._watchdog_potion_alert_ts: Dict[str, float] = {}
        self._slot_was_in_world: Set[str] = set()
        self._slot_last_ws_ts: Dict[str, float] = {}
        self._auto_combat_before_dc: Set[str] = set()

        # Quản lý Tổ đội v3.3 (Tự tạo/bù đội 16 0b + Chuyển ĐT 16 0f + Đánh dấu 👑 thật)
        self._slot_pids: Dict[str, int] = {}
        self._party_invite_queue: Deque[Tuple[str, int, str]] = deque()  # (target_sk, target_pid, target_name)
        self._party_active_leader_pid: int = 0
        self._party_active_until: float = 0.0
        self._party_retry_left: int = 0
        self._party_busy_pids: Set[int] = set()
        self._party_last_invited_pid: int = 0
        self._last_prev_leader_pid: int = 0  # PID người vừa nhường quyền Đội trưởng (ưu tiên chọn sẵn để đảo nhanh)
        self._summon_cd_until: Dict[int, float] = {}  # leader_pid -> monotonic ts hết CD 60s triệu tập (vẫn đếm dù đã mất ĐT)
        self._last_cd_emit_sec: int = -1
        self._party_invite_history: Dict[str, List[float]] = {}  # target_sk -> [ts] (chống spam <= 3 lần / 5 phút)
        self._party_invite_timer = QTimer(self)
        self._party_invite_timer.setSingleShot(True)
        self._party_invite_timer.timeout.connect(self._pump_party_invites)

        self._party_maintain_timer = QTimer(self)
        self._party_maintain_timer.setInterval(15000)
        self._party_maintain_timer.timeout.connect(self._tick_party_maintain)

        # Tự né Tuyệt Sát Boss v2 (đa đợt 0x59 + tự Shift Dash + ép mép đón đầu + né chiêu to) & Tự đi theo Boss (0x58/0x59)
        self._boss_safe_zones: Dict[str, List[Tuple[float, List[dict], List[dict]]]] = {}  # slot_key -> [(wave_exp, safe, danger), ...]
        self._boss_heavy_aoe: Dict[str, List[Tuple[float, dict]]] = {}  # slot_key -> [(exp_ts, heavy_aoe_zone)]
        self._boss_ult_names: Dict[str, str] = {}
        self._boss_dodge_logged_until: Dict[str, float] = {}
        self._boss_last_dash_ts: Dict[str, float] = {}
        self._recent_boss_pos: Dict[str, Tuple[float, float, float]] = {}  # slot_key -> (expire_ts, bx, by)
        self._live_bosses: Dict[str, Any] = {}  # boss_key -> LiveBossState
        self._boss_moving: Dict[str, bool] = {}
        self._boss_strafe_next: Dict[str, float] = {}
        self._boss_strafe_until: Dict[str, Tuple[float, int, int]] = {}  # slot_key -> (until_ts, sx, sy)
        self._boss_strafe_dir: Dict[str, int] = {}
        self._boss_freeze_until: Dict[str, float] = {}  # slot_key -> khóa đứng yên tuyệt đối khi Boss hô "ĐỨNG YÊN!"
        self._manual_override_until: Dict[str, float] = {}  # slot_key -> monotonic ts (nhường tay 2.0s)
        self._manual_mouse_held: Dict[str, bool] = {}  # slot_key -> True trong suốt lúc giữ chuột trái (Click & Hold)
        self._boss_arena_clamp: Dict[str, Tuple[float, float, float, float]] = {}  # slot_key -> (exp, cx, cy, r) cho Cốt Lung Thần Tâm
        self._than_thuc_last_ts: Dict[str, float] = {}  # slot_key -> ts gửi SEND 15 bd 05 00 gần nhất (CHỈ Thượng Giới)
        self._than_thuc_scanned_zones: Dict[Tuple[int, int], List[Tuple[float, float, float]]] = {}  # (map_id, ch) -> [(x, y, exp_ts)]
        self._bia_seen_eids: Dict[Tuple[int, int], Set[int]] = {}  # (map_id, ch) -> set(eid đã thấy) để xóa vùng quét khi Bia mới spawn
        self._boss_return_state: Dict[str, dict] = {}  # slot_key -> trạng thái tự hồi sinh về làng & quay lại vị trí Boss khi chết
        self._boss_return_stuck: Dict[str, Tuple[float, float, float]] = {}
        self._boss_return_last_click: Dict[str, float] = {}
        self._realtime_bosses: Dict[str, Dict[int, dict]] = {}  # slot_key -> {eid: {eid, boss_type, name, x, y, hp, ts}} (10Hz từ 0x49 + 0x46!)
        self._recent_slot_boss_names: Dict[str, Tuple[str, float]] = {}  # slot_key -> (boss_name_low, expire_ts) giữ 15s sau khi hp=0!
        self._last_boss_engaged: Dict[str, Tuple[float, str, int]] = {}  # slot_key -> (ts, boss_name, boss_type)
        # Theo dõi bị Boss target (aggro) -> tự chạy vòng quanh Boss (orbit kiting) ở cự ly 220–320px
        self._boss_aggro_until: Dict[str, float] = {}
        self._boss_orbit_stuck: Dict[str, Tuple[float, float, float]] = {}  # slot_key -> (fx, fy, ts)
        # Báo cáo thưởng + EXP (Tu vi) + Tổng DMG sau khi hạ Boss (gom 3.2s sau boss_killed)
        self._boss_reward_buf: Dict[str, dict] = {}  # slot_key -> {boss_name, items: [], exp: int, dmg: int, timer}
        self._slot_last_tu_vi: Dict[str, int] = {}
        # Tự xác nhận bám Boss khi đang bật Đánh Boss & vào tầm thanh máu Boss
        self._boss_auto_engaged: Set[str] = set()
        # Farm quái tối ưu Thiên Lý Hành Vân: chạy nối quái liên tục (0x46 10Hz) + Shift Dash + tự hồi sinh
        self._slot_dead: Dict[str, bool] = {}
        self._slot_nearby_mobs: Dict[str, Tuple[float, List[dict]]] = {}  # slot_key -> (ts, [{eid, x, y, hp}])
        self._farm_target_eid: Dict[str, int] = {}
        self._farm_visited: Dict[str, Dict[int, float]] = {}  # slot_key -> {eid: expire_ts}
        self._farm_last_dash_ts: Dict[str, float] = {}
        self._farm_heading: Dict[str, Tuple[float, float]] = {}  # slot_key -> (ux, uy)
        self._farm_revive_attempts: Dict[str, int] = {}
        self._farm_revive_last_ts: Dict[str, float] = {}
        self._farm_revive_gen: Dict[str, int] = {}
        self._farm_last_atk: Dict[str, Tuple[float, float, float, float, float]] = {}  # slot_key -> (ts, ax, ay, dx, dy)
        self._farm_anchor: Dict[str, Tuple[float, float]] = {}  # slot_key -> (mx, my)
        self._farm_engaged_until: Dict[str, float] = {}  # slot_key -> expire_ts
        self._farm_still_ref: Dict[str, Tuple[float, float, float]] = {}  # slot_key -> (fx, fy, ts)
        self._farm_dir: Dict[str, int] = {}
        self._farm_next_flip: Dict[str, float] = {}
        self._farm_stuck: Dict[str, Tuple[float, float, float]] = {}
        self._farm_last_click_ts: Dict[str, float] = {}
        self._farm_next_click_ts: Dict[str, float] = {}
        self._farm_last_click_pos: Dict[str, Tuple[int, float, float]] = {}
        self._farm_gc_fallback_until: Dict[str, float] = {}
        # Chế độ Chạy bãi (A -> B -> C -> D -> A) lưu riêng từng nhân vật & từng map
        self._routes_path: Path = Path(self.context.config.base_dir) / "memory" / "farm_routes.json"
        self._farm_routes: Dict[str, Dict[str, dict]] = self._load_farm_routes()
        self._route_state: Dict[str, dict] = {}
        self._route_no_map_log_ts: Dict[str, float] = {}
        # Xả Skill liên tục cả 2 bảng kỹ năng (1..6 + F2)
        self._skill_spam_idx: Dict[str, int] = {}
        self._skill_spam_next_ts: Dict[str, float] = {}
        # Sự kiện Lôi Vân Tụ Đỉnh (0x7b type=0x09 + 0x61.01 tia sét) & Nguyên Khí Triều (0x7b type=0x0d mây trôi)
        self._loi_van_clouds: Dict[int, Tuple[float, dict]] = {}  # map_id -> (expire_ts, cloud_info)
        self._loi_van_bolts: Dict[str, List[Tuple[float, dict]]] = {}  # slot_key -> [(expire_ts, bolt_info)]
        self._bia_by_map: Dict[int, Tuple[float, List[dict]]] = {}  # map_id -> (expire_ts, [bia_dicts])
        self._bia_known_pos: Dict[int, dict] = {}  # eid -> {map_id, channel, tx, ty, ts}
        self._bia_solved_eids: Dict[str, Set[Tuple[int, int, int]]] = {}  # slot_key -> set((map_id, channel, eid) đã giải xong hôm nay)
        self._bia_solved_rem: Dict[Tuple[str, int, int, int], int] = {}  # (slot_key, mid, ch, eid) -> rem_sec lúc giải để phát hiện Bia mới spawn trùng eid
        self._bia_quiz_pending: Dict[Tuple[str, int], float] = {}  # (slot_key, eid) -> ts đang hẹn gửi đáp án Ngộ Đạo
        self._bia_active_submit: Dict[str, Tuple[int, int, int, float]] = {}  # slot_key -> (mid, ch, eid, submit_ts) đang chờ server xác nhận thưởng
        self._bia_lock_until: Dict[str, float] = {}  # slot_key -> ts khóa đứng yên tuyệt đối khi tương tác & giải Bia Truyền Thừa
        self._bia_interact_tries: Dict[Tuple[str, int], Tuple[int, float]] = {}  # (slot_key, eid) -> (tries, last_ts)
        self._bia_history_data: Dict[str, dict] = {}  # date_str -> {slot_key: {solved_keys, daily_ok, ngoc_gian, server_c}}
        self._load_bia_history()
        self._nk_chase_until: Dict[str, float] = {}  # slot_key -> ts mở rộng tầm đuổi Nguyên Khí Triều lên 2600px sau khi giải Bia
        self._event_active_slots: Set[str] = set()  # các ô đang tự làm sự kiện Lôi Vân / Nguyên Khí / Bia (ưu tiên hơn Theo ĐT)
        self._boss_active_slots: Set[str] = set()  # các ô đang được Né Tuyệt Sát / AoE / Freeze Boss điều khiển (nhường quyền 100%, không overlap với Theo ĐT)
        self._follower_dash_hold: Dict[str, Tuple[float, bool, bool, bool, bool]] = {}  # slot_key -> (until_ts, u, d, l, r) giữ hướng ổn định 0.30s sau Dash
        self._follower_use_trail_until: Dict[str, float] = {}  # slot_key -> chỉ dùng _leader_trail khi gặp tường/vật cản
        self._bag_full_until: Dict[str, float] = {}  # slot_key -> monotonic ts tạm nghỉ nhặt 10s khi đầy túi
        self._bag_full_notified_until: Dict[str, float] = {}
        self._boss_kill_loot_until: Dict[str, float] = {}  # slot_key -> ts spam nhặt mặc định 12s ngay khi hạ Boss
        self._loi_van_logged_until: Dict[str, float] = {}
        self._loi_van_engaged_until: Dict[str, float] = {}  # giữ bám vòng mây tối đa cloud_r+500px trong 35s để luôn tự vào lại!
        self._nk_clouds: Dict[Tuple[str, int], Tuple[float, dict]] = {}  # (slot_key, map_id) -> (expire_ts, nk_cloud_info)
        self._nk_milestone_logged: Dict[str, int] = {}  # slot_key -> last logged milestone (30/70/110/120)
        self._nk_logged_until: Dict[str, float] = {}
        self._nk_engaged_until: Dict[str, float] = {}  # giữ bám mây tối đa 1200px trong 25s khi phải đi vòng vật cản
        self._nk_stuck_pos: Dict[str, Tuple[float, float, float]] = {}  # slot_key -> (fx, fy, ts)
        self._nk_sidestep_until: Dict[str, Tuple[float, float, float]] = {}  # slot_key -> (until_ts, sx, sy)
        self._nk_sidestep_dir: Dict[str, int] = {}  # +1 / -1 hướng lách vật cản Nguyên Khí Triều
        # Sự kiện Uyên Khích (0x7b type=0x16 + 0x5a uyen_event.boss_up/boss_down + 0x51 Rương Uyên Khích)
        self._uyen_khich: Dict[Tuple[str, int], Tuple[float, dict]] = {}  # (slot_key, map_id) -> (expire_ts, uk_info)
        self._uyen_boss_up: Dict[int, float] = {}  # map_id -> expire_ts khi Khích Nhãn Yêu đang sống
        self._uyen_chest_pos: Dict[str, Tuple[float, float, float, float, int]] = {}  # slot_key -> (ready_ts, expire_ts, cx, cy, tries)
        self._uyen_chest_last_enter: Dict[str, float] = {}
        self._uyen_rift_idx: Dict[str, int] = {}
        self._uyen_rift_switch_ts: Dict[str, float] = {}
        self._uyen_logged_until: Dict[str, float] = {}
        # Sự kiện Hư Không Liệt Phùng (0x7b type=0x0c: tự bám khe đang mở <= 200px, tự nhảy khe kế tiếp khi khe cũ đóng!)
        self._liet_phung: Dict[Tuple[str, int], Tuple[float, dict]] = {}  # (slot_key, map_id) -> (expire_ts, lp_info)
        self._doat_xa: Dict[Tuple[str, int], Tuple[float, dict]] = {}  # (slot_key, map_id) -> (expire_ts, Đoạt Xá Tà Tu 0x10 info)
        # Tự động di chuyển 2 chặng tới map không có Truyền Tống Trận (vd Địa Hỏa Ma Uyên qua Long Uyên Phong)
        self._two_hop_walk: Dict[str, dict] = {}  # slot_key -> {via_map_id, target_map_id, target_name, door_x, door_y, expire_ts}
        self._dx_logged_until: Dict[str, float] = {}
        self._dx_stuck_pos: Dict[str, Tuple[float, float, float]] = {}
        self._dx_sidestep_until: Dict[str, Tuple[float, float, float]] = {}
        self._dx_sidestep_dir: Dict[str, int] = {}
        self._lp_logged_until: Dict[str, float] = {}
        self._lp_stuck_pos: Dict[str, Tuple[float, float, float]] = {}
        self._lp_sidestep_until: Dict[str, Tuple[float, float, float]] = {}
        self._lp_sidestep_dir: Dict[str, int] = {}
        # Sự kiện Quy Khư Triều Tịch (0x7b type=0x11): lưu RIÊNG theo (slot_key, map_id) để mỗi acc giữ đúng dig_mask d của riêng mình!
        self._quy_khu_tide: Dict[Tuple[str, int], Tuple[float, dict]] = {}  # (slot_key, map_id) -> (expire_ts, tide_info)
        self._qk_logged_until: Dict[str, float] = {}
        self._qk_last_enter_ts: Dict[str, float] = {}
        self._qk_stuck_pos: Dict[str, Tuple[float, float, float]] = {}
        self._qk_sidestep_until: Dict[str, Tuple[float, float, float]] = {}
        self._qk_sidestep_dir: Dict[str, int] = {}
        # Pha bay lên & bóng đáp xuống của Côn Bằng Tàn Hồn (0x5a boss_na.mech.3) + Bom vòng đỏ tách góc (mech.2)
        self._con_bang_air_until: Dict[str, float] = {}  # slot_key -> expire_ts (tối đa 9.5s)
        self._con_bang_air_hp: Dict[str, Tuple[float, int]] = {}  # slot_key -> (start_ts, frozen_hp)
        self._con_bang_bomb_until: Dict[str, float] = {}  # slot_key -> expire_ts (7.5s tách góc né bom vòng đỏ mech.2)
        # Cooldown chống spam 0x0c khi server khóa đồ Boss 5 giây ("Đồ boss chưa nhặt được, còn X giây")
        self._boss_loot_lock_until: Dict[str, float] = {}
        # Dòng vũ khí đang cầm của từng acc (0..9, tự đọc từ RECV 0x5f -> tự chỉnh cự ly đánh gần / đánh xa!)
        self._slot_weapon_kind: Dict[str, int] = {}
        self._slot_weapon_locked: Dict[str, bool] = {}  # True khi đã khóa chắc chắn qua đòn đánh thường
        # Dấu chân Đội trưởng (breadcrumb trail) & thời điểm khóa 0x11 sau lệnh Về làng (0x1e)
        self._leader_trail: List[Tuple[int, float, float]] = []  # [(map_id, x, y), ...]
        self._follower_trail_idx: Dict[str, int] = {}
        self._follower_last_dash_ts: Dict[str, float] = {}
        # Theo Đội trưởng vào Khe Nứt "Khích" / Linh Vực (SEND 0x12): (expire_ts, src_map_id, src_ch, lx, ly, raw_pkt, eid)
        self._pending_rift_enter: Optional[Tuple[float, int, int, float, float, bytes, int]] = None
        self._rift_enter_sent_ts: Dict[str, float] = {}
        # Tự động trả lời Cổ Bi Tàn Văn (kết hợp RECV 0x51 'Bi văn: ...' + RECV 0x5e 'K=...opts' -> SEND 0x13 610/611/612)
        self._tan_van_pending: Dict[str, dict] = {}
        self._tan_van_sent_key: Dict[str, str] = {}
        # Tự dí theo & khế ước Linh Thú hoang dã (RECV 0x49 + 0xb5 -> SEND 15 82 06 02 <zz(8400)> <zz(eid)>), nằm trong '☁ Sự kiện'
        self._wild_beasts: Dict[str, Dict[int, dict]] = {}  # slot_key -> {eid: {name, x, y, ts}}
        self._beast_blacklist: Dict[str, Dict[int, float]] = {}  # slot_key -> {eid: expire_ts}
        self._beast_last_throw_ts: Dict[str, float] = {}
        self._beast_active_eid: Dict[str, int] = {}
        self._beast_ack_fails: Dict[Tuple[str, int], int] = {}
        self._beast_paused_until: Dict[str, Tuple[float, str]] = {}  # chỉ dừng bắt khi hết cả 3 loại phù khế ước hoặc túi thú đầy
        self._beast_last_talisman: Dict[str, int] = {}  # slot_key -> item_id phù vừa ném gần nhất (8402/8401/8400)
        self._beast_empty_talisman: Dict[str, Dict[int, float]] = {}  # slot_key -> {item_id: expire_ts} phù tạm hết
        # Tự mở Rương Uyên trong map Bích Diễm Uyên (map_id=80, RECV 0xc4 + SEND 0x13 800..807 + RECV 0x5c 2.0s)
        self._uyen_map_chest_mask: Dict[Tuple[str, int], Tuple[int, int, float]] = {}  # (slot_key, map_id) -> (avail, opened, ts)
        self._uyen_map_chest_coords: Dict[int, Dict[int, Tuple[float, float]]] = self._load_uyen_map_chests()
        self._uyen_map_chest_opened_ts: Dict[Tuple[str, int], float] = {}
        self._uyen_map_chest_last_try: Dict[str, float] = {}
        self._uyen_map_chest_probe_pos: Dict[str, Tuple[float, float, int, float]] = {}
        self._uyen_map_chest_opening: Dict[str, Tuple[int, float]] = {}
        self._uyen_map_chest_walk_start: Dict[Tuple[str, int], float] = {}
        self._uyen_map_chest_skip_until: Dict[Tuple[str, int], float] = {}
        self._uyen_map_paused_ac: Dict[str, float] = {}
        self._uyen_map_ac_tap_ts: Dict[str, float] = {}
        self._uyen_map_chest_last_interrupt: Dict[str, Tuple[str, float]] = {}
        self._uyen_map_chest_too_far: Dict[Tuple[str, int], int] = {}
        # Theo dõi stack Dash thật (SEND 0x28) để xả triệt để cho Thiên Lý Hành Vân nhưng luôn giữ lại >= 1 stack né Tuyệt Sát!
        self._dash_charges: Dict[str, Tuple[float, float]] = {}  # slot_key -> (charges, last_ts)
        self._dash_max_stacks: Dict[str, int] = {}  # mặc định 3 stack, tự hiệu chỉnh xuống 2 nếu acc chỉ có 2 stack
        self._dash_pending_check: Dict[str, Tuple[float, float]] = {}  # slot_key -> (sent_ts, charges_before)
        self._follower_last_click_ts: Dict[str, float] = {}
        self._team_home_until: float = 0.0
        # Danh sách tọa độ cổng đi bộ (SEND 0x0b) tự học theo map_id để tool tự lách né, không chạy nhầm về thành
        self._known_portals: Dict[int, List[Tuple[int, int]]] = self._load_known_portals()
        # Tọa độ Truyền Tống Trận (tele) của toàn bộ map từ wiki__data__world.json -> cấm Ground Click trúng & tự Esc đóng World Map!
        self._map_tele_pads: Dict[int, Tuple[float, float]] = self._load_map_tele_pads()
        self._tele_esc_last_ts: Dict[str, float] = {}
        # Tự canh & ăn Khai Khẩu (x2 quà) cho mọi khe nứt / Linh Vực / Cổ Phủ đếm ngược (phase=1 -> phase=2, SEND 0x12)
        self._khai_khau_rifts: Dict[int, Tuple[float, List[dict]]] = {}  # map_id -> (expire_ts, [rift_dict, ...])
        self._linh_thu_events: Dict[int, Tuple[float, dict]] = {}  # map_id -> (expire_ts, Linh Thú Xuất Thế 0x0f dict)
        # Tự động hoàn thành Bí Cảnh (chỉ kích hoạt trên map_id >= 200 khi có RECV 0x7F -> KHÔNG nhầm Event Dị Hỏa!)
        self._dungeon_state: Dict[int, dict] = {}  # map_id -> {controller, enter_ts, linh_khi, tier_bao, boss_down, chest_opened, exit_at, boss_xy}
        self._khai_khau_armed: Dict[int, dict] = {}  # eid -> trạng thái khe nứt ĐÃ thấy ở phase=1 (bỏ qua khe đã mở sẵn!)
        self._khai_khau_ignored: Set[int] = set()  # eid lần đầu thấy đã ở phase=2 -> bỏ qua vĩnh viễn
        self._khai_khau_sent: Dict[Tuple[str, int], Tuple[int, float]] = {}  # (slot_key, eid) -> (tries, last_ts)
        self._khai_khau_logged: Dict[Tuple[str, int], float] = {}
        self._khai_khau_won_eids: Set[int] = set()  # eid đã báo Khai Khẩu thành công (chống báo lặp)
        self._kk_burst_targets: Dict[Tuple[str, int], dict] = {}  # (slot_key, eid) -> Turbo 35ms SEND 0x12 burst
        # Bộ lõi Lệch Pha Tự Nhiên (Centralized Desync Engine) dùng chung cho MỌI hoạt động trong map
        self._desync_offsets: Dict[Tuple[str, str], Tuple[float, float, float]] = {}  # (slot_key, scope) -> (ox, oy, exp_ts)
        self._desync_reactions: Dict[str, Tuple[Any, float]] = {}  # slot_key -> (last_target_sig, ready_ts)
        self._desync_dash_next: Dict[str, float] = {}  # slot_key -> next_dash_ts (có jitter riêng từng acc)
        self._desync_claims: Dict[Tuple[int, str], Dict[str, Tuple[Any, float]]] = {}  # (map_id, scope) -> {slot_key: (cand_key, exp_ts)}
        self._kk_stuck: Dict[str, Tuple[float, float, float]] = {}
        self._kk_slide_until: Dict[str, Tuple[float, int]] = {}  # slot_key -> (expire_ts, side +1/-1)
        self._last_boss_participants: Set[str] = set()  # Các acc đã tham gia đánh con Boss vừa hạ (dùng cho Tele Boss Real-Time)
        self._last_boss_kill_ts: float = 0.0
        self._pending_boss_tele: Dict[str, Tuple[int, int, str, float]] = {}  # slot_key -> (map_id, ch, bname, ready_ts) cho acc chết cần về thành trước khi tele
        # Ghi tuyến Chạy bãi 1 vòng mẫu (🔴 Ghi tuyến) & Bảng đo EXP / giờ (Tu Vi / giờ)
        self._route_recording: Optional[dict] = None
        self._exp_sessions: Dict[str, dict] = {}  # slot_key -> {start_ts, total_gain, samples: [(ts, gain)]}
        self._exp_ui_last_ts: float = 0.0
        # Bản đồ lưới tự học (64x64px) cho tìm đường A* & né chướng ngại vật khi Farm Quái / Farm Pack
        self._nav_grid: NavGridManager = NavGridManager()
        self._nav_mob_rec_ts: Dict[str, float] = {}
        self._route_interrupted: Dict[str, bool] = {}  # True khi hoạt động trong map tạm ngắt Chạy bãi -> tự quay lại điểm gần nhất khi xong
        self._farm_active_gc_until: Dict[str, float] = {}  # ts Unity còn đang chạy theo Ground Click của Chạy bãi / Farm quái

        self._build_ui()

        self._follow_timer = QTimer(self)
        self._follow_timer.setInterval(70)  # ~14Hz phản xạ nhanh gấp đôi cho chiêu đáp 0.85s (Côn Bằng) & giữ tầm Đánh xa!
        self._follow_timer.timeout.connect(self._tick_follow_leader)
        self._kk_burst_timer = QTimer(self)
        self._kk_burst_timer.setInterval(35)  # ~28.5 gói/giây chỉ kích hoạt trong 2 giây vàng mở khe Khai Khẩu!
        self._kk_burst_timer.timeout.connect(self._tick_khai_khau_burst)
        if bool(self.cfg.get("party_auto_maintain", False)):
            self._party_maintain_timer.start()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(4)

        tabs = QTabWidget()
        tabs.setStyleSheet("QTabBar::tab { padding: 3px 6px; font-size: 11px; }")

        # Tab 1: Bật/tắt riêng từng cửa sổ + chọn ô Đội trưởng
        slot_page = QWidget()
        sp_lay = QVBoxLayout(slot_page)
        sp_lay.setContentsMargins(2, 4, 2, 2)
        sp_lay.setSpacing(4)

        ldr_row = QHBoxLayout()
        ldr_row.setSpacing(4)
        lbl_ldr = QLabel("👑 Đội trưởng:")
        lbl_ldr.setStyleSheet("color: #f2cc60; font-weight: bold; font-size: 11px;")
        self.cmb_leader = QComboBox()
        self.cmb_leader.currentIndexChanged.connect(self._on_leader_changed)
        ldr_row.addWidget(lbl_ldr)
        ldr_row.addWidget(self.cmb_leader, 1)
        sp_lay.addLayout(ldr_row)

        # Thanh thao tác Tổ đội v3.3 (Tạo/Bù đội + Chuyển ĐT + Tự bù)
        pt_row = QHBoxLayout()
        pt_row.setSpacing(4)
        self.btn_party_form = QPushButton("🤝 Tạo/Bù (0/10)")
        self.btn_party_form.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_party_form.setToolTip("Mời các thành viên đã tick '👥 Đội' (đang online) chưa vào tổ đội của Đội trưởng")
        self.btn_party_form.setStyleSheet(
            "QPushButton { background-color: #1c3147; color: #79c0ff; border: 1px solid #388bfd; "
            "border-radius: 4px; padding: 3px 6px; font-size: 10px; font-weight: bold; }"
            "QPushButton:hover { background-color: #24405c; }"
        )
        self.btn_party_form.clicked.connect(lambda: self.start_party_formation(auto_retry=True))

        self.chk_party_auto = QCheckBox("🔄 Tự bù")
        self.chk_party_auto.setChecked(bool(self.cfg.get("party_auto_maintain", False)))
        self.chk_party_auto.setStyleSheet("color: #c9d1d9; font-size: 10px;")
        self.chk_party_auto.setToolTip("Cứ 15 giây tự kiểm tra & mời lại thành viên đội hình nếu vừa đăng nhập lại (tối đa 3 lần/acc/5 phút)")
        self.chk_party_auto.toggled.connect(self._on_party_auto_toggled)

        pt_row.addWidget(self.btn_party_form, 1)
        pt_row.addWidget(self.chk_party_auto)
        sp_lay.addLayout(pt_row)

        slot_scroll = QScrollArea()
        slot_scroll.setWidgetResizable(True)
        slot_scroll.setFrameShape(QFrame.Shape.NoFrame)
        slot_inner = QWidget()
        slot_lay = QVBoxLayout(slot_inner)
        slot_lay.setContentsMargins(0, 2, 0, 2)
        slot_lay.setSpacing(4)

        for s_idx in range(4):
            card = QFrame()
            card.setObjectName("SlotAutoCard")
            c_lay = QVBoxLayout(card)
            c_lay.setContentsMargins(4, 4, 4, 4)
            c_lay.setSpacing(3)

            hdr_row = QHBoxLayout()
            hdr_row.setContentsMargins(0, 0, 0, 0)
            hdr_row.setSpacing(6)
            lbl_name = QLabel(f"Acc {s_idx + 1}")
            lbl_name.setStyleSheet("font-weight: 700; color: #79c0ff; font-size: 11px; background: transparent;")
            lbl_bia = QLabel("")
            lbl_bia.setStyleSheet("color: #d2a8ff; font-size: 10px; font-weight: 600; background: transparent;")
            lbl_bia.setToolTip("Lượt Bia Truyền Thừa đã làm hôm nay (c[2] từ server) và số Bia đang hiện diện trên map/kênh hiện tại")
            hdr_row.addWidget(lbl_name)
            hdr_row.addStretch()
            hdr_row.addWidget(lbl_bia)

            row1 = QHBoxLayout()
            row1.setSpacing(4)
            chk_rev = QCheckBox("♻ HS")
            chk_rev.setToolTip("Hồi sinh tại chỗ ngay lập tức khi tử vong")
            chk_pt = QCheckBox("🤝 PT")
            chk_pt.setToolTip("Tự động chấp nhận lời mời Tổ đội từ người tin cậy")
            chk_sum = QCheckBox("🌀 Tele")
            chk_sum.setToolTip("Tự động nhận lệnh Dịch chuyển / Triệu tập của Đội trưởng")

            row2 = QHBoxLayout()
            row2.setSpacing(4)
            chk_follow = QCheckBox("🏃 Theo")
            chk_follow.setToolTip("Tự động đi theo Đội trưởng")
            chk_squad = QCheckBox("👥 Đội")
            chk_squad.setToolTip("Chọn làm thành viên tổ đội khi bấm 'Tạo/Bù' (tối đa 9 thành viên + 1 Đội trưởng = 10)")

            row3 = QHBoxLayout()
            row3.setSpacing(3)
            chk_dodge = QCheckBox("⚔ Boss")
            chk_dodge.setToolTip("Né Tuyệt Sát, né đa chiêu & tự giữ cự ly theo kiểu Đánh Boss bạn chọn bên cạnh (Cận chiến / Đánh xa)")
            cmb_boss_style = QComboBox()
            cmb_boss_style.addItem("Cận chiến", "melee")
            cmb_boss_style.addItem("Đánh xa", "ranged")
            cmb_boss_style.addItem("All in", "all_in")
            cmb_boss_style.addItem("Đứng im", "stand_still")
            cmb_boss_style.setFixedHeight(21)
            cmb_boss_style.setMinimumContentsLength(4)
            cmb_boss_style.setStyleSheet("font-size: 10px; padding: 0 3px;")
            cmb_boss_style.setToolTip(
                "Chọn kiểu đánh Boss:\n"
                "• Cận chiến: áp sát xoay vòng & né AoE\n"
                "• Đánh xa: giữ cự ly xa & né AoE\n"
                "• All in: áp sát tank Boss, CHỈ né Tuyệt Sát!\n"
                "• Đứng im: đứng im tại chỗ không di chuyển/không né, chỉ bật đánh & xả liên tục toàn bộ skill (1–6 + F2)!"
            )
            cmb_boss_style.currentIndexChanged.connect(lambda _=0, idx=s_idx: self._on_slot_toggle_changed(idx))
            chk_khai_khau = QCheckBox("⚡ Khai")
            chk_khai_khau.setToolTip(
                "Khai Khẩu (×2 quà): Khi đứng trên map có khe nứt / Linh Vực / Cổ Phủ đang đếm ngược sắp mở (chưa ai khai khẩu), "
                "tự chạy tới đúng tọa độ canh sẵn và bắn lệnh vào ngay khoảnh khắc vừa mở! Tự bỏ qua khe đã mở sẵn từ trước."
            )

            row4 = QHBoxLayout()
            row4.setSpacing(4)
            chk_event = QCheckBox("☁ SK")
            chk_event.setToolTip("Sự kiện: Tự làm Bia Truyền Thừa, Lôi Vân, Nguyên Khí Triều, Uyên Khích, Quy Khư Triều Tịch, Hư Không Liệt Phùng, Bắt Thú, Rương Uyên")
            chk_tt = QCheckBox("👁 T.Thức")
            chk_tt.setToolTip("CHỈ quét ở Khu 1 (6 map Thượng Giới; Khu khác KHÔNG BAO GIỜ quét để tránh quét trúng Linh Thú khi đánh Boss): tự phát Thần Thức Tảo dãn cách 420px đồng bộ CD 30s server")
            chk_spam = QCheckBox("⚡ Skill")
            chk_spam.setToolTip("Xả Skill: Tự động xả liên tục toàn bộ kỹ năng đang sẵn sàng trên cả 2 bảng skill (1–6 + F2)")

            row5 = QHBoxLayout()
            row5.setSpacing(4)
            chk_farm = QCheckBox("🌀 Farm")
            chk_farm.setToolTip(
                "Bật/tắt tự farm: chọn 'Farm quái' (chạy tự do theo pack) hoặc 'Chạy bãi' (theo tuyến điểm A→B→C→D cài trong Cài đặt Auto)"
            )
            cmb_farm_mode = QComboBox()
            cmb_farm_mode.addItem("Farm quái", "free")
            cmb_farm_mode.addItem("Chạy bãi", "route")
            cmb_farm_mode.setFixedHeight(21)
            cmb_farm_mode.setFixedWidth(88)
            cmb_farm_mode.setStyleSheet("font-size: 10px; padding: 0 3px;")
            cmb_farm_mode.setToolTip("Farm quái: di chuyển tự do săn pack lớn | Chạy bãi: xoay vòng các điểm A→B→C→D đã lưu theo map")
            cmb_farm_mode.currentIndexChanged.connect(lambda _=0, idx=s_idx: self._on_slot_toggle_changed(idx))
            chk_dungeon = QCheckBox("🏰 Bí cảnh")
            chk_dungeon.setToolTip(
                "Tự đi Bí Cảnh (tách riêng khỏi Sự kiện): Tự khám phá mê cung, dọn quái & Trận nhãn lên Bảo phẩm, "
                "đánh Boss, chạm Hòm cuối và đứng chờ đủ 10 phút rồi tự thoát (chỉ chạy trong map Bí Cảnh có gói 0x7F)."
            )

            for cb in (
                chk_rev, chk_pt, chk_sum, chk_follow, chk_squad,
                chk_dodge, chk_khai_khau, chk_event, chk_tt,
                chk_spam, chk_farm, chk_dungeon,
            ):
                cb.setStyleSheet("font-size: 10px;")
                cb.toggled.connect(lambda _=False, idx=s_idx: self._on_slot_toggle_changed(idx))

            row1.addWidget(chk_rev)
            row1.addWidget(chk_pt)
            row1.addWidget(chk_sum)
            row1.addStretch()

            row2.addWidget(chk_follow)
            row2.addWidget(chk_squad)
            row2.addStretch()

            row3.addWidget(chk_dodge)
            row3.addWidget(cmb_boss_style)
            row3.addWidget(chk_khai_khau)
            row3.addStretch()

            row4.addWidget(chk_event)
            row4.addWidget(chk_tt)
            row4.addWidget(chk_spam)
            row4.addStretch()

            row5.addWidget(chk_farm)
            row5.addWidget(cmb_farm_mode)
            row5.addStretch()

            row6 = QHBoxLayout()
            row6.setSpacing(4)
            row6.addWidget(chk_dungeon)
            row6.addStretch()

            c_lay.addLayout(hdr_row)
            c_lay.addLayout(row1)
            c_lay.addLayout(row2)
            c_lay.addLayout(row3)
            c_lay.addLayout(row4)
            c_lay.addLayout(row5)
            c_lay.addLayout(row6)
            slot_lay.addWidget(card)
            self._slot_rows.append(
                {
                    "card": card,
                    "lbl_name": lbl_name,
                    "lbl_bia": lbl_bia,
                    "revive": chk_rev,
                    "party": chk_pt,
                    "summon": chk_sum,
                    "follow": chk_follow,
                    "squad": chk_squad,
                    "dodge_boss": chk_dodge,
                    "boss_style": cmb_boss_style,
                    "auto_khai_khau": chk_khai_khau,
                    "auto_event": chk_event,
                    "auto_than_thuc": chk_tt,
                    "spam_skill": chk_spam,
                    "farm_mob": chk_farm,
                    "farm_mode": cmb_farm_mode,
                    "auto_dungeon": chk_dungeon,
                }
            )

        self._lbl_no_open_slots = QLabel("Chưa có cửa sổ nào đang mở trong nhóm này.")
        self._lbl_no_open_slots.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_no_open_slots.setWordWrap(True)
        self._lbl_no_open_slots.setStyleSheet("color: #8b949e; font-size: 11px; padding: 14px 6px;")
        slot_lay.addWidget(self._lbl_no_open_slots)
        slot_lay.addStretch()
        slot_scroll.setWidget(slot_inner)
        sp_lay.addWidget(slot_scroll, 1)
        tabs.addTab(slot_page, "🎮 Cửa sổ")

        # Tab 2: Cài đặt (Danh sách mời tổ đội + Độ trễ)
        cfg_scroll = QScrollArea()
        cfg_scroll.setWidgetResizable(True)
        cfg_scroll.setFrameShape(QFrame.Shape.NoFrame)
        cfg_inner = QWidget()
        cfg_lay = QVBoxLayout(cfg_inner)
        cfg_lay.setContentsMargins(6, 6, 6, 6)
        cfg_lay.setSpacing(6)

        lbl_pt = QLabel("👥 Danh sách tin cậy (👑 ĐT / 🤝 GD):")
        lbl_pt.setWordWrap(True)
        lbl_pt.setStyleSheet("color: #9ecbff; font-weight: bold; font-size: 11px;")
        cfg_lay.addWidget(lbl_pt)

        self.chk_auto_trade = QCheckBox("🤝 Tự mở GD (khớp tên)")
        self.chk_auto_trade.setChecked(bool(self.cfg.get("auto_trade_enabled", True)))
        self.chk_auto_trade.setStyleSheet("color: #f2cc60; font-size: 10px; font-weight: bold;")
        self.chk_auto_trade.setToolTip(
            "Chỉ chấp nhận mở bảng giao dịch khi tên người gửi khớp chính xác 100% từng ký tự (phân biệt hoa/thường) "
            "với nhân vật đã tick cột 🤝 GD. Tuyệt đối KHÔNG tự khóa hay tự xác nhận giao dịch!"
        )
        self.chk_auto_trade.toggled.connect(self._save_cfg)
        cfg_lay.addWidget(self.chk_auto_trade)

        pick_row = QHBoxLayout()
        pick_row.setSpacing(4)
        self.cmb_logged_chars = QComboBox()
        btn_add_logged = QPushButton("+ Chọn")
        btn_add_logged.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add_logged.clicked.connect(self._add_logged_char)
        pick_row.addWidget(self.cmb_logged_chars, 1)
        pick_row.addWidget(btn_add_logged)
        cfg_lay.addLayout(pick_row)

        add_row = QHBoxLayout()
        add_row.setSpacing(4)
        self.ed_inviter = QLineEdit()
        self.ed_inviter.setPlaceholderText("Nhập chính xác tên nhân vật (VD: MintTea)...")
        self.ed_inviter.returnPressed.connect(self._add_manual_inviter)
        btn_add_manual = QPushButton("+ Thêm")
        btn_add_manual.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add_manual.clicked.connect(self._add_manual_inviter)
        add_row.addWidget(self.ed_inviter, 1)
        add_row.addWidget(btn_add_manual)
        cfg_lay.addLayout(add_row)

        self.trusted_table = QTableWidget(0, 3)
        self.trusted_table.setHorizontalHeaderLabels(["Tên nhân vật", "👑 ĐT", "🤝 GD"])
        self.trusted_table.verticalHeader().setVisible(False)
        self.trusted_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.trusted_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.trusted_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.trusted_table.setMaximumHeight(130)
        self.trusted_table.setStyleSheet(
            "QTableWidget { background-color: #0d1117; border: 1px solid #30363d; font-size: 11px; gridline-color: #21262d; }"
            "QHeaderView::section { background-color: #161b22; color: #c9d1d9; border: 1px solid #21262d; padding: 2px; font-size: 10px; font-weight: bold; }"
        )
        hdr = self.trusted_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.trusted_table.setColumnWidth(1, 46)
        self.trusted_table.setColumnWidth(2, 46)
        cfg_lay.addWidget(self.trusted_table)

        btn_del_inv = QPushButton("🗑 Xóa tên đã chọn")
        btn_del_inv.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del_inv.clicked.connect(self._remove_selected_inviter)
        cfg_lay.addWidget(btn_del_inv)

        row_rev = QHBoxLayout()
        row_rev.addWidget(QLabel("Độ trễ hồi sinh (ms):"))
        self.spn_revive_ms = QSpinBox()
        self.spn_revive_ms.setRange(50, 1500)
        self.spn_revive_ms.setSingleStep(50)
        self.spn_revive_ms.setValue(int(self.cfg.get("revive_delay_ms", 200)))
        self.spn_revive_ms.valueChanged.connect(self._save_cfg)
        row_rev.addWidget(self.spn_revive_ms)
        cfg_lay.addLayout(row_rev)

        row_wait = QHBoxLayout()
        row_wait.addWidget(QLabel("Chờ ĐT hồi sinh (s):"))
        self.spn_wait_sec = QSpinBox()
        self.spn_wait_sec.setRange(1, 15)
        self.spn_wait_sec.setValue(int(self.cfg.get("wait_leader_sec", 6)))
        self.spn_wait_sec.valueChanged.connect(self._save_cfg)
        row_wait.addWidget(self.spn_wait_sec)
        cfg_lay.addLayout(row_wait)

        row_beast_tier = QHBoxLayout()
        row_beast_tier.addWidget(QLabel("🐾 Bắt thú từ:"))
        self.cmb_beast_min_tier = QComboBox()
        self.cmb_beast_min_tier.addItem("Tất cả (Phàm+)", 0)
        self.cmb_beast_min_tier.addItem("Linh giai trở lên", 1)
        self.cmb_beast_min_tier.addItem("Huyền giai trở lên", 2)
        self.cmb_beast_min_tier.addItem("Địa giai trở lên", 3)
        self.cmb_beast_min_tier.addItem("Thiên giai trở lên", 4)
        self.cmb_beast_min_tier.addItem("Chỉ Thần giai", 5)
        cur_bt = int(self.cfg.get("beast_min_tier", 0) or 0)
        idx_bt = self.cmb_beast_min_tier.findData(cur_bt)
        self.cmb_beast_min_tier.setCurrentIndex(idx_bt if idx_bt >= 0 else 0)
        self.cmb_beast_min_tier.currentIndexChanged.connect(self._save_cfg)
        row_beast_tier.addWidget(self.cmb_beast_min_tier, 1)
        cfg_lay.addLayout(row_beast_tier)

        row_beast_tal = QHBoxLayout()
        row_beast_tal.addWidget(QLabel("📜 Dùng phù:"))
        self.cmb_beast_talisman_mode = QComboBox()
        self.cmb_beast_talisman_mode.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_beast_talisman_mode.setMinimumContentsLength(8)
        self.cmb_beast_talisman_mode.addItem("Thượng → Trung → Hạ", "high_first")
        self.cmb_beast_talisman_mode.addItem("Hạ → Trung → Thượng", "low_first")
        self.cmb_beast_talisman_mode.addItem("Thông minh (Thần=Thượng)", "smart")
        cur_tm = str(self.cfg.get("beast_talisman_mode", "high_first") or "high_first")
        idx_tm = self.cmb_beast_talisman_mode.findData(cur_tm)
        self.cmb_beast_talisman_mode.setCurrentIndex(idx_tm if idx_tm >= 0 else 0)
        self.cmb_beast_talisman_mode.setToolTip("Thứ tự ưu tiên Phù Khế Ước khi bắt Linh Thú (tự chuyển loại kế tiếp khi hết)")
        self.cmb_beast_talisman_mode.currentIndexChanged.connect(self._save_cfg)
        row_beast_tal.addWidget(self.cmb_beast_talisman_mode, 1)
        cfg_lay.addLayout(row_beast_tal)

        row_desync = QHBoxLayout()
        row_desync.addWidget(QLabel("🎭 Lệch pha:"))
        self.cmb_desync_level = QComboBox()
        self.cmb_desync_level.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_desync_level.setMinimumContentsLength(8)
        self.cmb_desync_level.addItem("Tắt (đồng bộ)", "off")
        self.cmb_desync_level.addItem("Nhẹ", "light")
        self.cmb_desync_level.addItem("Vừa (Khuyên dùng)", "medium")
        self.cmb_desync_level.addItem("Mạnh", "strong")
        cur_ds = str(self.cfg.get("desync_level", "medium") or "medium")
        idx_ds = self.cmb_desync_level.findData(cur_ds)
        self.cmb_desync_level.setCurrentIndex(idx_ds if idx_ds >= 0 else 2)
        self.cmb_desync_level.setToolTip(
            "Tự động lệch nhịp phản xạ, tản vị trí đứng, chia mục tiêu & lệch pha Chạy bãi giữa các acc cùng map\n"
            "(Tự áp dụng cho mọi chức năng trong map; KHÔNG làm chậm Né Boss và Khai Khẩu Turbo!)"
        )
        self.cmb_desync_level.currentIndexChanged.connect(self._save_cfg)
        row_desync.addWidget(self.cmb_desync_level, 1)
        cfg_lay.addLayout(row_desync)

        # --- Cài đặt Chạy bãi (A -> B -> C -> D -> A) riêng từng nhân vật & từng map ---
        route_sep = QFrame()
        route_sep.setFrameShape(QFrame.Shape.HLine)
        route_sep.setStyleSheet("color: #30363d; margin-top: 4px;")
        cfg_lay.addWidget(route_sep)

        lbl_route = QLabel("📍 Cài đặt Chạy bãi (theo nhân vật & map):")
        lbl_route.setWordWrap(True)
        lbl_route.setStyleSheet("color: #7ee787; font-weight: bold; font-size: 11px;")
        cfg_lay.addWidget(lbl_route)

        row_r_char = QHBoxLayout()
        row_r_char.setSpacing(4)
        row_r_char.addWidget(QLabel("Nhân vật:"))
        self.cmb_route_char = QComboBox()
        self.cmb_route_char.currentIndexChanged.connect(self._on_route_char_changed)
        row_r_char.addWidget(self.cmb_route_char, 1)
        cfg_lay.addLayout(row_r_char)

        row_r_map = QHBoxLayout()
        row_r_map.setSpacing(4)
        row_r_map.addWidget(QLabel("Sơ đồ Map:"))
        self.cmb_route_map = QComboBox()
        self.cmb_route_map.currentIndexChanged.connect(self._render_route_points)
        row_r_map.addWidget(self.cmb_route_map, 1)
        cfg_lay.addLayout(row_r_map)

        row_r_btns = QHBoxLayout()
        row_r_btns.setSpacing(4)
        self.btn_route_rec = QPushButton("🔴 Ghi tuyến")
        self.btn_route_rec.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_route_rec.setStyleSheet("background-color: #9e2a2b; color: white; font-weight: bold; font-size: 10px; padding: 3px 5px;")
        self.btn_route_rec.setToolTip("Bấm để tự động ghi lại đường bạn chạy tay 1 vòng mẫu (tự lấy điểm mỗi ~320px thành vòng khép kín mượt không kẹt tường)")
        self.btn_route_rec.clicked.connect(self._on_route_toggle_record)
        btn_r_add = QPushButton("📍 Lưu điểm")
        btn_r_add.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_r_add.setStyleSheet("background-color: #238636; color: white; font-weight: bold; font-size: 10px; padding: 3px 5px;")
        btn_r_add.setToolTip("Lưu tọa độ hiện tại của nhân vật vào tuyến của map đang đứng (tự lấy tên map ở điểm đầu tiên)")
        btn_r_add.clicked.connect(self._on_route_add_point)
        row_r_btns.addWidget(self.btn_route_rec, 1)
        row_r_btns.addWidget(btn_r_add, 1)
        cfg_lay.addLayout(row_r_btns)

        row_r_btns2 = QHBoxLayout()
        row_r_btns2.setSpacing(4)
        btn_r_del = QPushButton("🗑 Xóa điểm")
        btn_r_del.setToolTip("Xóa điểm đang chọn khỏi tuyến")
        btn_r_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_r_del.setStyleSheet("font-size: 10px; padding: 3px 5px;")
        btn_r_del.clicked.connect(self._on_route_remove_point)
        btn_r_clr = QPushButton("🧹 Xóa map")
        btn_r_clr.setToolTip("Xóa toàn bộ tuyến của map đang chọn")
        btn_r_clr.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_r_clr.setStyleSheet("font-size: 10px; padding: 3px 5px;")
        btn_r_clr.clicked.connect(self._on_route_clear_map)
        row_r_btns2.addWidget(btn_r_del, 1)
        row_r_btns2.addWidget(btn_r_clr, 1)
        cfg_lay.addLayout(row_r_btns2)

        self.route_points_list = QListWidget()
        self.route_points_list.setMaximumHeight(92)
        self.route_points_list.setStyleSheet(
            "QListWidget { background-color: #0d1117; border: 1px solid #30363d; font-size: 10px; }"
        )
        cfg_lay.addWidget(self.route_points_list)

        row_r_opts = QHBoxLayout()
        row_r_opts.setSpacing(4)
        row_r_opts.addWidget(QLabel("Rời bãi:"))
        self.cmb_route_leave = QComboBox()
        self.cmb_route_leave.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_route_leave.setMinimumContentsLength(8)
        self.cmb_route_leave.addItem("Bỏ qua (lướt)", -1)
        self.cmb_route_leave.addItem("≤ 1 quái", 1)
        self.cmb_route_leave.addItem("≤ 2 quái", 2)
        self.cmb_route_leave.addItem("≤ 3 quái", 3)
        self.cmb_route_leave.addItem("≤ 4 quái", 4)
        self.cmb_route_leave.addItem("≤ 5 quái", 5)
        self.cmb_route_leave.addItem("0 quái (sạch)", 0)
        self.cmb_route_leave.setToolTip(
            "Bỏ qua (lướt): chạy vòng liên tục không đếm quái | 1..5 quái: dừng tại bãi đến khi còn ≤ N quái (hoặc hết thời gian chờ tối đa)"
        )
        self.cmb_route_leave.currentIndexChanged.connect(self._on_route_opts_changed)
        row_r_opts.addWidget(self.cmb_route_leave, 1)
        cfg_lay.addLayout(row_r_opts)

        row_r_opts2 = QHBoxLayout()
        row_r_opts2.setSpacing(4)
        row_r_opts2.addWidget(QLabel("Chờ:"))
        self.spn_route_max_wait = QSpinBox()
        self.spn_route_max_wait.setRange(5, 30)
        self.spn_route_max_wait.setValue(12)
        self.spn_route_max_wait.setSuffix("s")
        self.spn_route_max_wait.setToolTip("Thời gian chờ tối đa tại mỗi bãi trước khi bỏ sang bãi tiếp theo (khi không ở chế độ Bỏ qua)")
        self.spn_route_max_wait.valueChanged.connect(self._on_route_opts_changed)
        self.chk_route_pingpong = QCheckBox("A↔D")
        self.chk_route_pingpong.setStyleSheet("font-size: 10px;")
        self.chk_route_pingpong.setToolTip("Tắt: vòng tròn A→B→C→D→A | Bật: đi rồi quay ngược A→B→C→D→C→B→A")
        self.chk_route_pingpong.toggled.connect(self._on_route_opts_changed)
        btn_r_rev = QPushButton("⇄ Đảo")
        btn_r_rev.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_r_rev.setStyleSheet("font-size: 10px; padding: 2px 6px;")
        btn_r_rev.setToolTip("Đảo ngược thứ tự các điểm trong tuyến hiện tại (né chạy trùng chiều người khác)")
        btn_r_rev.clicked.connect(self._on_route_reverse)
        row_r_opts2.addWidget(self.spn_route_max_wait)
        row_r_opts2.addWidget(self.chk_route_pingpong)
        row_r_opts2.addStretch()
        row_r_opts2.addWidget(btn_r_rev)
        cfg_lay.addLayout(row_r_opts2)

        row_r_copy = QHBoxLayout()
        row_r_copy.setSpacing(4)
        row_r_copy.addWidget(QLabel("Chép:"))
        self.cmb_route_copy_dst = QComboBox()
        btn_r_copy = QPushButton("📋 Chép")
        btn_r_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_r_copy.setStyleSheet("background-color: #1f6feb; color: white; font-weight: bold; font-size: 10px; padding: 3px 6px;")
        btn_r_copy.setToolTip("Sao chép toàn bộ lộ tuyến của map đang chọn sang nhân vật đích (hoặc tất cả nhân vật khác)")
        btn_r_copy.clicked.connect(self._on_route_copy_to_char)
        row_r_copy.addWidget(self.cmb_route_copy_dst, 1)
        row_r_copy.addWidget(btn_r_copy)
        cfg_lay.addLayout(row_r_copy)

        # Hàng tiện ích KPM2: ✨ Tự sinh vòng Chạy Bãi từ KPM2 + 🗺 Bản đồ KPM2 trực quan
        row_kpm2 = QHBoxLayout()
        row_kpm2.setSpacing(4)
        btn_auto_route = QPushButton("✨ Auto Vẽ KPM2")
        btn_auto_route.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_auto_route.setStyleSheet("color: #3fb950; font-weight: bold; font-size: 10px; padding: 2px 6px;")
        btn_auto_route.setToolTip(
            "Tự động dùng sơ đồ KPM2 vẽ vòng Chạy Bãi phủ 1/2 map (Trái/Phải/Quanh đây) hoặc Toàn bản đồ, sạch tường & cổng!"
        )
        btn_auto_route.clicked.connect(lambda _=False, b=btn_auto_route: self._on_route_auto_generate_menu(b))

        btn_minimap = QPushButton("🗺 Bản đồ")
        btn_minimap.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_minimap.setStyleSheet("color: #79c0ff; font-weight: bold; font-size: 10px; padding: 2px 6px;")
        btn_minimap.setToolTip("Mở Bản đồ trực quan KPM2 (hiện tường tĩnh, cổng 145px, 3 acc, Boss, Sự kiện & Tuyến Chạy Bãi)")
        btn_minimap.clicked.connect(self._open_kpm2_minimap)

        row_kpm2.addWidget(btn_auto_route, 1)
        row_kpm2.addWidget(btn_minimap)
        cfg_lay.addLayout(row_kpm2)

        # Thanh đồng hồ đếm ngược Khai Khẩu trực quan (chỉ hiện khi có khe đang canh!)
        self.lbl_kk_status = QLabel("")
        self.lbl_kk_status.setWordWrap(True)
        self.lbl_kk_status.setVisible(False)
        self.lbl_kk_status.setStyleSheet(
            "background-color: #161b22; color: #f2cc60; border: 1px solid #d29922; "
            "border-radius: 4px; padding: 3px 5px; font-size: 10px; font-weight: bold;"
        )
        cfg_lay.addWidget(self.lbl_kk_status)

        # --- Danh sách Sự kiện Thượng Giới (Tự quét & thêm, sửa tên, chọn Mute) ---
        tg_sep = QFrame()
        tg_sep.setFrameShape(QFrame.Shape.HLine)
        tg_sep.setStyleSheet("color: #30363d; margin-top: 4px;")
        cfg_lay.addWidget(tg_sep)

        lbl_tg_hdr = QLabel("⚡ Sự kiện Thượng Giới (Thông báo sớm):")
        lbl_tg_hdr.setStyleSheet("color: #f2cc60; font-weight: bold; font-size: 11px;")
        cfg_lay.addWidget(lbl_tg_hdr)

        self.chk_tg_sound = QCheckBox("🔔 Chuông Thượng Giới")
        self.chk_tg_sound.setChecked(bool(self.cfg.get("thuong_gioi_sound", True)))
        self.chk_tg_sound.setStyleSheet("color: #f2cc60; font-size: 10px;")
        self.chk_tg_sound.setToolTip("Phát chuông độc lập cho sự kiện Thượng Giới ngay cả khi bạn tắt chuông báo Boss")
        self.chk_tg_sound.toggled.connect(self._save_cfg)
        cfg_lay.addWidget(self.chk_tg_sound)

        self.chk_tg_win_notify = QCheckBox("🪟 Thông báo Windows")
        self.chk_tg_win_notify.setChecked(bool(self.cfg.get("thuong_gioi_win_notify", True)))
        self.chk_tg_win_notify.setStyleSheet("color: #79c0ff; font-size: 10px;")
        self.chk_tg_win_notify.setToolTip("Bật/Tắt thông báo Windows góc dưới phải màn hình cho Sự kiện (vẫn giữ Toast & Tin Nhanh trong tool)")
        self.chk_tg_win_notify.toggled.connect(self._save_cfg)
        cfg_lay.addWidget(self.chk_tg_win_notify)

        tg_snd_row = QHBoxLayout()
        tg_snd_row.setSpacing(4)
        lbl_tg_snd = QLabel("Sắp mở:")
        lbl_tg_snd.setStyleSheet("color: #8b949e; font-size: 10px;")
        self.cmb_tg_sound = QComboBox()
        self.cmb_tg_sound.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_tg_sound.setMinimumContentsLength(8)
        self.cmb_tg_sound.setStyleSheet("font-size: 10px;")
        from modules.boss_radar import SOUND_PROFILES as _TG_SND_PROFILES
        for sid, slbl in _TG_SND_PROFILES:
            if sid != "custom_wav":
                self.cmb_tg_sound.addItem(slbl, sid)
        cur_tgs = str(self.cfg.get("thuong_gioi_sound_profile", "xianxia_flute") or "xianxia_flute")
        idx_tgs = self.cmb_tg_sound.findData(cur_tgs)
        self.cmb_tg_sound.setCurrentIndex(idx_tgs if idx_tgs >= 0 else 0)
        self.cmb_tg_sound.setToolTip("Chọn âm thanh riêng cho sự kiện Thượng Giới sắp mở (mặc định: Sáo Trúc Tiên Hiệp)")
        self.cmb_tg_sound.currentIndexChanged.connect(self._save_cfg)
        btn_tg_snd_test = QPushButton("🔊")
        btn_tg_snd_test.setFixedWidth(28)
        btn_tg_snd_test.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_tg_snd_test.setToolTip("Nghe thử âm thanh sự kiện sắp mở")
        btn_tg_snd_test.clicked.connect(self._test_tg_sound)
        tg_snd_row.addWidget(lbl_tg_snd)
        tg_snd_row.addWidget(self.cmb_tg_sound, 1)
        tg_snd_row.addWidget(btn_tg_snd_test)
        cfg_lay.addLayout(tg_snd_row)

        ev_done_snd_row = QHBoxLayout()
        ev_done_snd_row.setSpacing(4)
        lbl_ev_done_snd = QLabel("Xong SK:")
        lbl_ev_done_snd.setStyleSheet("color: #3fb950; font-size: 10px;")
        self.cmb_ev_done_sound = QComboBox()
        self.cmb_ev_done_sound.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_ev_done_sound.setMinimumContentsLength(8)
        self.cmb_ev_done_sound.setStyleSheet("font-size: 10px;")
        for sid, slbl in _TG_SND_PROFILES:
            if sid != "custom_wav":
                self.cmb_ev_done_sound.addItem(slbl, sid)
        cur_eds = str(self.cfg.get("event_done_sound_profile", "xianxia_guzheng") or "xianxia_guzheng")
        idx_eds = self.cmb_ev_done_sound.findData(cur_eds)
        self.cmb_ev_done_sound.setCurrentIndex(idx_eds if idx_eds >= 0 else 0)
        self.cmb_ev_done_sound.setToolTip("Chọn âm thanh thông báo khi hoàn thành / kết thúc sự kiện trong map (mặc định: Đàn Tranh Cổ Phong)")
        self.cmb_ev_done_sound.currentIndexChanged.connect(self._save_cfg)
        btn_ed_snd_test = QPushButton("🔊")
        btn_ed_snd_test.setFixedWidth(28)
        btn_ed_snd_test.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ed_snd_test.setToolTip("Nghe thử âm thanh hoàn thành sự kiện")
        btn_ed_snd_test.clicked.connect(self._test_ev_done_sound)
        ev_done_snd_row.addWidget(lbl_ev_done_snd)
        ev_done_snd_row.addWidget(self.cmb_ev_done_sound, 1)
        ev_done_snd_row.addWidget(btn_ed_snd_test)
        cfg_lay.addLayout(ev_done_snd_row)

        lbl_tg_hint = QLabel("Tự thêm mã mới quét được · Nháy đúp Tên để sửa · Tick Mute để tắt báo")
        lbl_tg_hint.setWordWrap(True)
        lbl_tg_hint.setStyleSheet("color: #8b949e; font-size: 10px;")
        cfg_lay.addWidget(lbl_tg_hint)

        self._tg_table_updating = False
        self.tg_event_table = QTableWidget(0, 3)
        self.tg_event_table.setHorizontalHeaderLabels(["Mã", "Tên sự kiện", "Mute"])
        self.tg_event_table.verticalHeader().setVisible(False)
        self.tg_event_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tg_event_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tg_event_table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.tg_event_table.setMinimumHeight(145)
        self.tg_event_table.setMaximumHeight(190)
        self.tg_event_table.setStyleSheet(
            "QTableWidget { background-color: #0d1117; border: 1px solid #30363d; font-size: 10px; gridline-color: #21262d; }"
            "QHeaderView::section { background-color: #161b22; color: #c9d1d9; border: 1px solid #21262d; padding: 2px; font-size: 10px; font-weight: bold; }"
        )
        tghdr = self.tg_event_table.horizontalHeader()
        tghdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        tghdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        tghdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.tg_event_table.setColumnWidth(0, 44)
        self.tg_event_table.setColumnWidth(2, 46)
        self.tg_event_table.itemChanged.connect(self._on_tg_event_item_changed)
        cfg_lay.addWidget(self.tg_event_table)

        tg_btn_row = QHBoxLayout()
        tg_btn_row.setSpacing(4)
        btn_tg_mute_all = QPushButton("🔇 Mute hết")
        btn_tg_mute_all.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_tg_mute_all.setStyleSheet("font-size: 10px; padding: 2px 6px;")
        btn_tg_mute_all.clicked.connect(lambda: self._set_all_tg_events_muted(True))
        btn_tg_unmute_all = QPushButton("🔔 Bật hết")
        btn_tg_unmute_all.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_tg_unmute_all.setStyleSheet("font-size: 10px; padding: 2px 6px;")
        btn_tg_unmute_all.clicked.connect(lambda: self._set_all_tg_events_muted(False))
        tg_btn_row.addWidget(btn_tg_mute_all, 1)
        tg_btn_row.addWidget(btn_tg_unmute_all, 1)
        cfg_lay.addLayout(tg_btn_row)

        self._init_default_tg_events()
        self._refresh_tg_event_table()

        cfg_lay.addStretch()
        cfg_scroll.setWidget(cfg_inner)
        tabs.addTab(cfg_scroll, "⚙ Cài đặt")

        # Tab 3: Hoạt động realtime
        act_page = QWidget()
        act_lay = QVBoxLayout(act_page)
        act_lay.setContentsMargins(2, 4, 2, 2)
        act_lay.setSpacing(4)
        self.activity_list = QListWidget()
        self.activity_list.setWordWrap(True)
        self.activity_list.setStyleSheet(
            "QListWidget { background-color: #0d1117; border: none; font-size: 10px; }"
        )
        btn_clear_act = QPushButton("🗑 Xóa lịch sử")
        btn_clear_act.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear_act.clicked.connect(self.activity_list.clear)
        act_lay.addWidget(self.activity_list, 1)
        act_lay.addWidget(btn_clear_act)
        tabs.addTab(act_page, "🔴 Hoạt động")

        root.addWidget(tabs, 1)
        self._render_inviter_list()

    # ---------------- Quản lý tuyến Chạy bãi (A -> B -> C -> D -> A) riêng từng nhân vật & map ----------------
















    @staticmethod
    def _fmt_exp_short(val: float) -> str:
        v = float(val)
        if v >= 1_000_000_000:
            return f"{v / 1_000_000_000:.2f}B"
        if v >= 1_000_000:
            return f"{v / 1_000_000:.2f}M"
        if v >= 1_000:
            return f"{v / 1_000:.1f}k"
        return f"{int(round(v))}"



    def _build_minimap_snapshot(self, focus_sk: str) -> Dict[str, Any]:
        """Tổng hợp nhanh dữ liệu địa hình KPM2, cổng, 3 acc, Boss, Sự kiện & Tuyến Chạy Bãi cho Mini-Map."""
        ch_f = self._slot_char.get(focus_sk)
        if ch_f is None or ch_f.map_id < 0:
            return {"map_id": -1}
        mid = int(ch_f.map_id)
        now = time.monotonic()
        smap = self._nav_grid._static_maps.get(mid)
        gw = 0
        gh = 0
        blocked_set = None
        if isinstance(smap, tuple) and len(smap) == 3:
            gw, gh, bits = int(smap[0]), int(smap[1]), smap[2]
            blocked_set = [
                (tx, ty)
                for ty in range(gh)
                for tx in range(gw)
                if ((ty * gw + tx) >> 3) < len(bits) and ((bits[(ty * gw + tx) >> 3] >> ((ty * gw + tx) & 7)) & 1)
            ]

        players = []
        for g_i, gw_w in enumerate(self.context.get_groups()):
            for s_i, sl in enumerate(gw_w.slots):
                if not sl.is_open:
                    continue
                sk = f"G{g_i + 1}S{s_i + 1}"
                c_s = self._slot_char.get(sk)
                p_s = self._slot_pos.get(sk)
                if c_s is not None and int(c_s.map_id) == mid and p_s is not None:
                    players.append({"name": sl.display_name, "x": p_s[0], "y": p_s[1], "focus": sk == focus_sk})

        bosses = []
        for b in self._realtime_bosses.get(focus_sk) or []:
            bosses.append({"x": b.get("x", 0), "y": b.get("y", 0), "label": f"{b.get('name', 'Boss')} ({b.get('hp_pct', 0):.0f}%)"})

        events = []
        lp_e = self._liet_phung.get((focus_sk, mid))
        if lp_e is not None and now < lp_e[0]:
            events.append({"x": lp_e[1]["cx"], "y": lp_e[1]["cy"], "r": 200, "color": "#f2cc60", "label": "Liệt Phùng"})
        dx_e = self._doat_xa.get((focus_sk, mid))
        if dx_e is not None and now < dx_e[0]:
            events.append({"x": dx_e[1]["cx"], "y": dx_e[1]["cy"], "r": 220, "color": "#ffa657", "label": "Đoạt Xá"})
        nk_e = self._nk_clouds.get((focus_sk, mid))
        if nk_e is not None and now < nk_e[0]:
            events.append({"x": nk_e[1]["cx"], "y": nk_e[1]["cy"], "r": 220, "color": "#79c0ff", "label": "Nguyên Khí"})
        uk_e = self._uyen_khich.get((focus_sk, mid))
        if uk_e is not None and now < uk_e[0]:
            events.append({"x": uk_e[1]["cx"], "y": uk_e[1]["cy"], "r": 200, "color": "#d2a8ff", "label": "Uyên Khích"})
        kk_e = self._khai_khau_rifts.get(mid)
        if kk_e is not None and now < kk_e[0]:
            for r in kk_e[1]:
                events.append({"x": r["cx"], "y": r["cy"], "r": 140, "color": "#3fb950", "label": f"Khe #{r['eid']}"})

        ck = self._route_char_key(focus_sk)
        rt = (self._farm_routes.get(ck) or {}).get(str(mid))
        route_pts = list(rt.get("points") or []) if isinstance(rt, dict) else []

        return {
            "map_id": mid,
            "map_name": ch_f.map_name or MAP_ID_TO_NAME.get(mid, f"Map #{mid}"),
            "channel": int(ch_f.channel or 1),
            "grid_w": gw,
            "grid_h": gh,
            "static_blocked": blocked_set,
            "portals": list(self._known_portals.get(mid) or []),
            "players": players,
            "bosses": bosses,
            "events": events,
            "route_points": route_pts,
        }

    def _open_kpm2_minimap(self) -> None:
        from minimap_dialog import Kpm2MiniMapDialog

        choices: List[Tuple[str, str]] = []
        for g_i, gw in enumerate(self.context.get_groups()):
            for s_i, sl in enumerate(gw.slots):
                if sl.is_open:
                    sk = f"G{g_i + 1}S{s_i + 1}"
                    choices.append((sk, f"{sk} · {sl.display_name}"))
        if not choices:
            self.context.log("Bản đồ", "⚠ Chưa có cửa sổ game nào đang mở!")
            return
        dlg = Kpm2MiniMapDialog(self._build_minimap_snapshot, choices, self)
        dlg.show()
        self._minimap_dlg = dlg


    def on_attach(self) -> None:
        self.context.active_group_changed.connect(lambda _g: self.refresh_slots())
        self.refresh_slots()
        self._follow_timer.start()

    def on_shutdown(self) -> None:
        self._follow_timer.stop()
        self._kk_burst_timer.stop()
        self._kk_burst_targets.clear()
        self._party_invite_timer.stop()
        self._party_maintain_timer.stop()
        for t in self._summon_timers.values():
            t.stop()
        self._summon_timers.clear()
        self._pending_summons.clear()
        for rb in self._boss_reward_buf.values():
            tmr = rb.get("timer")
            if tmr is not None:
                try:
                    tmr.stop()
                except Exception as _exc:
                    log_suppressed('auto_helper.on_shutdown', _exc)
        self._boss_reward_buf.clear()

    def _slot_cfg(self, slot_key: str) -> Dict[str, bool]:
        slots_map = self.cfg.setdefault("slots", {})
        sc = slots_map.setdefault(
            slot_key,
            {
                "revive": False,
                "party": False,
                "summon": False,
                "loot": False,
                "follow": False,
                "squad": False,
                "dodge_boss": False,
                "farm_mob": False,
                "auto_event": False,
                "auto_dungeon": False,
                "spam_skill": False,
            },
        )
        # Tương thích ngược cấu hình cũ: gộp 'follow_boss' -> 'dodge_boss', và 'farm_pack' -> 'farm_mob' (🌀 Farm quái)
        if sc.get("follow_boss", False) and not sc.get("dodge_boss", False):
            sc["dodge_boss"] = True
        if sc.pop("farm_pack", False):
            sc["farm_mob"] = True
        for k in (
            "revive", "party", "summon", "loot", "follow", "squad",
            "dodge_boss", "auto_khai_khau", "auto_event", "auto_dungeon",
            "auto_than_thuc", "spam_skill", "farm_mob",
        ):
            sc.setdefault(k, False)
        if sc.get("farm_mode") not in ("free", "route"):
            sc["farm_mode"] = "free"
        if sc.get("boss_style") not in ("melee", "ranged", "all_in", "stand_still"):
            sc["boss_style"] = "ranged"
        return sc

    def is_follow_master_enabled(self) -> bool:
        return bool(self.cfg.get("follow_master_enabled", True))

    def set_follow_master_enabled(self, enabled: bool) -> None:
        val = bool(enabled)
        if val == self.is_follow_master_enabled():
            return
        self.cfg["follow_master_enabled"] = val
        self.context.save_module_config(self.module_id, self.cfg)
        if not val:
            self._follower_moving.clear()
            self._follower_sidestep_until.clear()
            self._follower_stuck_pos.clear()
            for gw in self.context.get_groups():
                for sl in gw.slots:
                    if sl.is_open:
                        sl.release_all_move_keys()
        self._sync_bg_keep_alive()
        self.follow_master_changed.emit(val)
        self.context.log(
            "Auto",
            f"🏃 Công tắc tổng Theo Đội trưởng: {'BẬT (các acc đã chọn sẽ tự chạy theo)' if val else 'TẮT (tạm dừng toàn bộ acc theo ĐT)'}",
        )

    def is_boss_dodge_master_enabled(self) -> bool:
        return bool(self.cfg.get("boss_dodge_master_enabled", True))

    def is_summon_master_enabled(self) -> bool:
        return bool(self.cfg.get("summon_master_enabled", True))

    def is_farm_master_enabled(self) -> bool:
        return bool(self.cfg.get("farm_master_enabled", True))

    def is_khai_khau_master_enabled(self) -> bool:
        return bool(self.cfg.get("khai_khau_master_enabled", True))

    def set_khai_khau_master_enabled(self, enabled: bool) -> None:
        val = bool(enabled)
        if val == self.is_khai_khau_master_enabled():
            return
        self.cfg["khai_khau_master_enabled"] = val
        self.context.save_module_config(self.module_id, self.cfg)
        if not val:
            self._kk_burst_targets.clear()
            kk_act = getattr(self, "_kk_active_slots", None)
            if isinstance(kk_act, set):
                kk_act.clear()
        self._sync_bg_keep_alive()
        self.khai_khau_master_changed.emit(val)
        self.context.log(
            "Auto",
            f"⚡ Công tắc tổng Khai Khẩu: {'BẬT' if val else 'TẮT (tạm dừng toàn bộ canh Khai Khẩu)'}",
        )

    def set_farm_master_enabled(self, enabled: bool) -> None:
        val = bool(enabled)
        if val == self.is_farm_master_enabled():
            return
        self.cfg["farm_master_enabled"] = val
        self.context.save_module_config(self.module_id, self.cfg)
        if not val:
            self._farm_target_eid.clear()
            self._farm_stuck.clear()
            self._farm_active_gc_until.clear()
            for g_i, gw in enumerate(self.context.get_groups()):
                for s_i, sl in enumerate(gw.slots):
                    sk = f"G{g_i + 1}S{s_i + 1}"
                    if self._boss_moving.get(sk, False) and not self.is_following(sk):
                        self._boss_moving[sk] = False
                        if sl.is_open:
                            sl.release_all_move_keys()
        self._sync_bg_keep_alive()
        self.farm_master_changed.emit(val)
        self.context.log(
            "Auto",
            f"🗡 Công tắc tổng Farm quái / Chạy bãi: {'BẬT' if val else 'TẮT (tạm dừng toàn bộ Farm quái & Chạy bãi)'}",
        )

    # --- Quản lý danh sách Sự kiện Thượng Giới (tự quét, đổi tên, Mute) ---
    _DEFAULT_TG_EVENTS: Dict[str, str] = {
        "0x01": "Khe Nứt Linh Vực",
        "0x02": "Linh Mạch",
        "0x03": "Đợt Yêu Thú",
        "0x05": "Cổ Phủ",
        "0x09": "Lôi Vân Tụ Đỉnh",
        "0x0a": "Tinh Thạch",
        "0x0c": "Hư Không Liệt Phùng",
        "0x0d": "Nguyên Khí Triều",
        "0x0e": "Bia Truyền Thừa",
        "0x11": "Quy Khư Triều Tịch",
        "0x13": "Huyết Hải Khích",
        "0x14": "Hư Thiên Khích",
        "0x15": "Vạn Yêu Khích",
        "0x16": "Uyên Khích",
    }

    def _tg_events_dict(self) -> Dict[str, dict]:
        d = self.cfg.get("thuong_gioi_events")
        if not isinstance(d, dict):
            d = {}
            self.cfg["thuong_gioi_events"] = d
        return d

    def _init_default_tg_events(self) -> None:
        d = self._tg_events_dict()
        changed = False
        for code, def_name in self._DEFAULT_TG_EVENTS.items():
            if code not in d or not isinstance(d[code], dict):
                d[code] = {"name": def_name, "muted": False}
                changed = True
            else:
                if not str(d[code].get("name") or "").strip():
                    d[code]["name"] = def_name
                    changed = True
                if "muted" not in d[code]:
                    d[code]["muted"] = False
                    changed = True
        if changed:
            self.context.save_module_config(self.module_id, self.cfg)

    def _refresh_tg_event_table(self) -> None:
        if not hasattr(self, "tg_event_table"):
            return
        d = self._tg_events_dict()
        codes = sorted(d.keys(), key=lambda c: int(c, 16) if c.startswith("0x") else 9999)
        self._tg_table_updating = True
        try:
            self.tg_event_table.setRowCount(len(codes))
            for row, code in enumerate(codes):
                rec = d[code] if isinstance(d[code], dict) else {"name": str(code), "muted": False}
                it_code = QTableWidgetItem(code)
                it_code.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                it_code.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.tg_event_table.setItem(row, 0, it_code)

                it_name = QTableWidgetItem(str(rec.get("name") or code))
                it_name.setData(Qt.ItemDataRole.UserRole, code)
                it_name.setFlags(
                    Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEditable
                )
                self.tg_event_table.setItem(row, 1, it_name)

                it_mute = QTableWidgetItem("")
                it_mute.setData(Qt.ItemDataRole.UserRole, code)
                it_mute.setFlags(
                    Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable
                )
                it_mute.setCheckState(
                    Qt.CheckState.Checked if bool(rec.get("muted", False)) else Qt.CheckState.Unchecked
                )
                self.tg_event_table.setItem(row, 2, it_mute)
        finally:
            self._tg_table_updating = False

    def _on_tg_event_item_changed(self, item: QTableWidgetItem) -> None:
        if self._tg_table_updating or item is None:
            return
        col = item.column()
        code = item.data(Qt.ItemDataRole.UserRole)
        if not code:
            return
        d = self._tg_events_dict()
        rec = d.setdefault(code, {"name": self._DEFAULT_TG_EVENTS.get(code, f"Sự kiện ({code})"), "muted": False})
        if col == 1:
            new_name = item.text().strip()
            if not new_name:
                new_name = self._DEFAULT_TG_EVENTS.get(code, f"Sự kiện Thượng Giới ({code})")
                self._tg_table_updating = True
                item.setText(new_name)
                self._tg_table_updating = False
            if rec.get("name") != new_name:
                rec["name"] = new_name
                self.context.save_module_config(self.module_id, self.cfg)
        elif col == 2:
            muted = item.checkState() == Qt.CheckState.Checked
            if bool(rec.get("muted", False)) != muted:
                rec["muted"] = muted
                self.context.save_module_config(self.module_id, self.cfg)

    def _set_all_tg_events_muted(self, muted: bool) -> None:
        d = self._tg_events_dict()
        for rec in d.values():
            if isinstance(rec, dict):
                rec["muted"] = bool(muted)
        self.context.save_module_config(self.module_id, self.cfg)
        self._refresh_tg_event_table()
        self.context.log("Thượng Giới", f"{'🔇 Đã Mute' if muted else '🔔 Đã Bật thông báo'} toàn bộ sự kiện Thượng Giới.")

    def register_tg_events(self, events: List[dict]) -> None:
        """Tự động thêm bất kỳ mã sự kiện Thượng Giới nào mới quét được từ RECV 0x7b vào danh sách Cài đặt."""
        if not events:
            return
        d = self._tg_events_dict()
        added = False
        for ev in events:
            et = int(ev.get("etype", 0) or 0)
            if et <= 0:
                continue
            code = f"0x{et:02x}"
            if code not in d or not isinstance(d[code], dict):
                ev_name = str(ev.get("ev_name") or self._DEFAULT_TG_EVENTS.get(code, f"Sự kiện Thượng Giới ({code})"))
                d[code] = {"name": ev_name, "muted": False}
                added = True
        if added:
            self.context.save_module_config(self.module_id, self.cfg)
            self._refresh_tg_event_table()

    def is_tg_sound_enabled(self) -> bool:
        return bool(self.cfg.get("thuong_gioi_sound", True))

    def is_tg_win_notify_enabled(self) -> bool:
        return bool(self.cfg.get("thuong_gioi_win_notify", True))

    def get_tg_sound_profile(self) -> str:
        return str(self.cfg.get("thuong_gioi_sound_profile", "xianxia_flute") or "xianxia_flute")

    def _test_tg_sound(self) -> None:
        from modules.boss_radar import play_sfx_profile
        play_sfx_profile(self.get_tg_sound_profile())

    def get_event_done_sound_profile(self) -> str:
        return str(self.cfg.get("event_done_sound_profile", "xianxia_guzheng") or "xianxia_guzheng")

    def _test_ev_done_sound(self) -> None:
        from modules.boss_radar import play_sfx_profile
        play_sfx_profile(self.get_event_done_sound_profile())

    def resolve_tg_event_notify(self, ev: dict) -> Tuple[bool, str]:
        """Tự đăng ký sự kiện Thượng Giới nếu mới gặp, trả về (should_notify, custom_display_name)."""
        et = int(ev.get("etype", 0) or 0)
        code = f"0x{et:02x}" if et > 0 else ""
        default_nm = str(ev.get("ev_name") or (self._DEFAULT_TG_EVENTS.get(code, f"Sự kiện Thượng Giới ({code})") if code else "Sự kiện Thượng Giới"))
        if not code:
            return (True, default_nm)
        d = self._tg_events_dict()
        if code not in d or not isinstance(d[code], dict):
            d[code] = {"name": default_nm, "muted": False}
            self.context.save_module_config(self.module_id, self.cfg)
            self._refresh_tg_event_table()
        rec = d[code]
        if bool(rec.get("muted", False)):
            return (False, str(rec.get("name") or default_nm))
        return (True, str(rec.get("name") or default_nm))

    def set_summon_master_enabled(self, enabled: bool) -> None:
        val = bool(enabled)
        if bool(self.cfg.get("summon_master_enabled", True)) == val:
            return
        self.cfg["summon_master_enabled"] = val
        self._save_cfg()
        self.summon_master_changed.emit(val)
        self.context.log("Auto", f"🌀 Công tắc tổng Dịch chuyển: {'BẬT' if val else 'TẮT'}")

    def set_boss_dodge_master_enabled(self, enabled: bool) -> None:
        val = bool(enabled)
        if val == self.is_boss_dodge_master_enabled():
            return
        self.cfg["boss_dodge_master_enabled"] = val
        self.context.save_module_config(self.module_id, self.cfg)
        if not val:
            self._boss_safe_zones.clear()
            self._boss_heavy_aoe.clear()
            self._boss_dodge_logged_until.clear()
            self._boss_strafe_until.clear()
            self._loi_van_bolts.clear()
            self._loi_van_logged_until.clear()
            for g_i, gw in enumerate(self.context.get_groups()):
                for s_i, sl in enumerate(gw.slots):
                    sk = f"G{g_i + 1}S{s_i + 1}"
                    self._boss_moving[sk] = False
                    if sl.is_open and not self.is_following(sk):
                        sl.release_all_move_keys()
        self._sync_bg_keep_alive()
        self.boss_dodge_master_changed.emit(val)
        self.context.log(
            "Auto",
            f"🛡 Công tắc tổng Né / Theo Boss: {'BẬT' if val else 'TẮT (nhường quyền điều khiển 100% cho bạn)'}",
        )

    def _sync_bg_keep_alive(self) -> None:
        """Giữ các tab nền đang cần điều khiển WASD (Theo ĐT / Né Boss / Theo Boss) ở trạng thái render 20 FPS."""
        leader_key = self.get_leader_slot_key()
        master_on = self.is_follow_master_enabled()
        dodge_master_on = self.is_boss_dodge_master_enabled()
        for g_i, gw in enumerate(self.context.get_groups()):
            changed = False
            for s_i, sl in enumerate(gw.slots):
                sk = f"G{g_i + 1}S{s_i + 1}"
                sc = self._slot_cfg(sk)
                want_follow = master_on and bool(sc.get("follow", False)) and (sk != leader_key)
                want_boss = (not want_follow) and (
                    (dodge_master_on and bool(sc.get("dodge_boss", False)))
                    or bool(sc.get("auto_khai_khau", False))
                )
                want_event = bool(sc.get("auto_event", False))
                want_dungeon = bool(sc.get("auto_dungeon", False))
                want_farm = self.is_farm_master_enabled() and (not want_follow) and bool(sc.get("farm_mob", False))
                want_spam = bool(sc.get("spam_skill", False))
                want = want_follow or want_boss or want_event or want_dungeon or want_farm or want_spam
                if sl.keep_alive_in_bg != want:
                    sl.keep_alive_in_bg = want
                    changed = True
            if changed:
                gw._apply_layout()

    def is_following(self, slot_key: str) -> bool:
        return (
            self.is_follow_master_enabled()
            and bool(self._slot_cfg(slot_key).get("follow", False))
            and slot_key != self.get_leader_slot_key()
        )

    def get_leader_slot_key(self) -> str:
        return str(self.cfg.get("leader_slot_key", "G1S1"))

    def refresh_slots(self) -> None:
        groups = self.context.get_groups()
        if not groups:
            return
        g_idx = self.context._get_current_group_index()
        if not (0 <= g_idx < len(groups)):
            g_idx = 0
        gw = groups[g_idx]

        self._updating_ui = True
        try:
            saved_leader = self.get_leader_slot_key()
            real_leaders = self.get_real_leader_slot_keys()
            self.cmb_leader.clear()
            open_cnt = 0
            for s_idx, slot in enumerate(gw.slots):
                slot_key = f"G{g_idx + 1}S{s_idx + 1}"
                is_open = bool(getattr(slot, "is_open", False))
                if is_open:
                    open_cnt += 1
                is_real_ldr = slot_key in real_leaders
                crown = "👑 " if is_real_ldr else ""
                self.cmb_leader.addItem(f"{crown}{slot_key} · {slot.display_name}", slot_key)
                sc = self._slot_cfg(slot_key)
                row = self._slot_rows[s_idx]
                card_w = row.get("card")
                if card_w is not None:
                    card_w.setVisible(is_open)
                row["lbl_name"].setText(f"{crown}{slot_key} · {slot.display_name}")
                row["lbl_name"].setStyleSheet(
                    "font-weight: bold; color: #f2cc60; font-size: 11px; border: none;"
                    if is_real_ldr
                    else "font-weight: bold; color: #79c0ff; font-size: 11px; border: none;"
                )
                row["revive"].setChecked(bool(sc["revive"]))
                row["party"].setChecked(bool(sc["party"]))
                row["summon"].setChecked(bool(sc["summon"]))
                row["follow"].setChecked(bool(sc["follow"]))
                row["squad"].setChecked(bool(sc["squad"]))
                row["dodge_boss"].setChecked(bool(sc["dodge_boss"]))
                bs_val = sc.get("boss_style", "ranged")
                bs_idx = row["boss_style"].findData(bs_val)
                row["boss_style"].setCurrentIndex(bs_idx if bs_idx >= 0 else 1)
                row["auto_khai_khau"].setChecked(bool(sc["auto_khai_khau"]))
                row["auto_event"].setChecked(bool(sc["auto_event"]))
                row["auto_dungeon"].setChecked(bool(sc["auto_dungeon"]))
                row["auto_than_thuc"].setChecked(bool(sc["auto_than_thuc"]))
                row["spam_skill"].setChecked(bool(sc["spam_skill"]))
                row["farm_mob"].setChecked(bool(sc["farm_mob"]))
                fm_val = sc.get("farm_mode", "free")
                fm_idx = row["farm_mode"].findData(fm_val)
                row["farm_mode"].setCurrentIndex(fm_idx if fm_idx >= 0 else 0)
                self._update_slot_bia_badge(slot_key, s_idx)

            if hasattr(self, "_lbl_no_open_slots"):
                self._lbl_no_open_slots.setVisible(open_cnt == 0)

            l_idx = self.cmb_leader.findData(saved_leader)
            if l_idx >= 0:
                self.cmb_leader.setCurrentIndex(l_idx)
            elif self.cmb_leader.count() > 0:
                self.cmb_leader.setCurrentIndex(0)

            self._update_party_form_button_label()

            current_txt = self.cmb_logged_chars.currentText()
            names = []
            seen = set()
            for g in groups:
                for sl in g.slots:
                    nm = sl.display_name.strip()
                    if nm and not nm.startswith("Nhóm ") and nm.lower() not in seen:
                        seen.add(nm.lower())
                        names.append(nm)
            self.cmb_logged_chars.clear()
            if names:
                self.cmb_logged_chars.addItems(names)
                idx = self.cmb_logged_chars.findText(current_txt)
                if idx >= 0:
                    self.cmb_logged_chars.setCurrentIndex(idx)
            else:
                self.cmb_logged_chars.addItem("(Chưa có nhân vật login)")
            self._refresh_route_char_combo()
        finally:
            self._updating_ui = False

    def _on_leader_changed(self) -> None:
        if self._updating_ui:
            return
        lk = self.cmb_leader.currentData()
        if lk:
            self.cfg["leader_slot_key"] = lk
            self._follower_sidestep_until.clear()
            self._follower_stuck_pos.clear()
            self._save_cfg()

    def _on_slot_toggle_changed(self, s_idx: int) -> None:
        if self._updating_ui:
            return
        g_idx = self.context._get_current_group_index()
        slot_key = f"G{g_idx + 1}S{s_idx + 1}"
        row = self._slot_rows[s_idx]
        was_follow = self._slot_cfg(slot_key).get("follow", False)
        was_revive = self._slot_cfg(slot_key).get("revive", False)
        was_farm = self._slot_cfg(slot_key).get("farm_mob", False)
        now_revive = row["revive"].isChecked()
        # Cảnh báo khi bật Tự hồi sinh cho nhân vật cảnh giới Kim Đan trở lên (tốn linh thạch mỗi lần hồi sinh!)
        if now_revive and not was_revive:
            ch_rev = self._slot_char.get(slot_key)
            is_kim_dan_plus = False
            realm_txt = ""
            if ch_rev is not None:
                realm_txt = ch_rev.realm or ""
                r_low = realm_txt.lower()
                if ch_rev.tier >= 9 or any(k in r_low for k in ("kim đan", "nguyên anh", "hóa thần", "luyện hư", "hợp thể", "đại thừa", "độ kiếp")):
                    is_kim_dan_plus = True
            if is_kim_dan_plus:
                sl_rev = self._get_slot_widget(g_idx, s_idx)
                cname = (sl_rev.display_name if sl_rev else slot_key)
                ans = QMessageBox.warning(
                    self,
                    "⚠ Cảnh báo tốn Linh thạch",
                    f"Nhân vật '{cname}' đang ở cảnh giới {realm_txt} (Kim Đan trở lên).\n\n"
                    "Bật Tự hồi sinh sẽ TỐN LINH THẠCH mỗi lần tử vong!\n"
                    "Bạn có chắc chắn muốn bật cho nhân vật này không?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if ans != QMessageBox.StandardButton.Yes:
                    self._updating_ui = True
                    row["revive"].setChecked(False)
                    self._updating_ui = False
                    now_revive = False

        now_follow = row["follow"].isChecked()
        now_squad = row["squad"].isChecked()
        # Khóa giới hạn tối đa 9 thành viên đội (cộng 1 Đội trưởng = 10 người/tổ đội)
        leader_key = self.get_leader_slot_key()
        if now_squad and slot_key != leader_key:
            prefix = f"G{g_idx + 1}S"
            other_squad = sum(
                1
                for k, v in self.cfg.get("slots", {}).items()
                if k.startswith(prefix) and k != slot_key and k != leader_key and v.get("squad", False)
            )
            if other_squad >= 9:
                self._updating_ui = True
                row["squad"].setChecked(False)
                self._updating_ui = False
                now_squad = False
                self._log_activity(slot_key, "⚠ Mỗi tổ đội tối đa 10 người (1 Đội trưởng + 9 thành viên)!")

        now_farm = row["farm_mob"].isChecked()
        now_farm_mode = str(row["farm_mode"].currentData() or "free")
        was_farm_mode = str(self._slot_cfg(slot_key).get("farm_mode", "free"))
        now_boss_style = str(row["boss_style"].currentData() or "ranged")
        was_boss_style = str(self._slot_cfg(slot_key).get("boss_style", "ranged"))
        self.cfg.setdefault("slots", {})[slot_key] = {
            "revive": row["revive"].isChecked(),
            "party": row["party"].isChecked(),
            "summon": row["summon"].isChecked(),
            "follow": now_follow,
            "squad": now_squad,
            "dodge_boss": row["dodge_boss"].isChecked(),
            "boss_style": now_boss_style,
            "auto_khai_khau": row["auto_khai_khau"].isChecked(),
            "auto_event": row["auto_event"].isChecked(),
            "auto_dungeon": row["auto_dungeon"].isChecked(),
            "auto_than_thuc": row["auto_than_thuc"].isChecked(),
            "spam_skill": row["spam_skill"].isChecked(),
            "farm_mob": now_farm,
            "farm_mode": now_farm_mode,
        }
        if now_boss_style != was_boss_style:
            repost_m = getattr(self, "_ranged_repost_mode", None)
            if isinstance(repost_m, dict):
                repost_m.pop(slot_key, None)
        # Khi người dùng bật lại Farm quái hoặc đổi chế độ Farm quái <-> Chạy bãi -> xóa sạch trạng thái cũ
        if (now_farm and not was_farm) or (now_farm_mode != was_farm_mode):
            self._slot_dead[slot_key] = False
            self._revive_pending.discard(slot_key)
            self._farm_revive_attempts.pop(slot_key, None)
            self._farm_revive_last_ts.pop(slot_key, None)
            self._farm_revive_gen[slot_key] = self._farm_revive_gen.get(slot_key, 0) + 1
            self._farm_target_eid.pop(slot_key, None)
            self._farm_visited.pop(slot_key, None)
            self._farm_stuck.pop(slot_key, None)
            self._farm_last_click_ts.pop(slot_key, None)
            self._farm_next_click_ts.pop(slot_key, None)
            self._farm_last_click_pos.pop(slot_key, None)
            self._farm_gc_fallback_until.pop(slot_key, None)
            self._route_state.pop(slot_key, None)
            self._route_no_map_log_ts.pop(slot_key, None)
            self._boss_moving[slot_key] = False
        if was_follow and not now_follow:
            sl = self._get_slot_widget(g_idx, s_idx)
            if sl is not None:
                sl.release_all_move_keys()
        self._sync_bg_keep_alive()
        self._save_cfg()
        self._update_party_form_button_label()

    def move_slot(self, group_idx: int, from_idx: int, to_idx: int) -> None:
        """Dịch chuyển đồng bộ toàn bộ cấu hình Auto, Đội trưởng và trạng thái runtime khi người dùng kéo thả đổi vị trí tab."""
        if from_idx == to_idx or not (0 <= from_idx < 4 and 0 <= to_idx < 4):
            return
        g_num = group_idx + 1
        keys = [f"G{g_num}S{i + 1}" for i in range(4)]

        def _reorder_dict(d: dict) -> None:
            vals = [d.pop(k, None) for k in keys]
            vals.insert(to_idx, vals.pop(from_idx))
            for k, v in zip(keys, vals):
                if v is not None:
                    d[k] = v

        def _reorder_set(s: set) -> None:
            flags = [k in s for k in keys]
            for k in keys:
                s.discard(k)
            flags.insert(to_idx, flags.pop(from_idx))
            for k, fl in zip(keys, flags):
                if fl:
                    s.add(k)

        # 1. Dịch chuyển cấu hình các ô Auto (revive, party, summon, loot, follow, squad, dodge_boss, follow_boss, hunt_elite)
        slots_map = self.cfg.setdefault("slots", {})
        _reorder_dict(slots_map)

        # 2. Cập nhật leader_slot nếu Đội trưởng nằm trong nhóm đang kéo
        ldr = str(self.cfg.get("leader_slot", "G1S1"))
        if ldr in keys:
            order = list(range(4))
            order.insert(to_idx, order.pop(from_idx))
            old_i = keys.index(ldr)
            new_i = order.index(old_i)
            self.cfg["leader_slot"] = keys[new_i]

        # 3. Dịch chuyển các bảng runtime theo slot_key
        for d in (
            self._last_revive_ts,
            self._last_party_state,
            self._active_drops,
            self._loot_last_sched_ts,
            self._slot_char,
            self._slot_pos,
            self._follower_last_tele_ts,
            self._follower_last_ch_ts,
            self._follower_pk_until,
            self._follower_unstuck_cd_until,
            self._follower_unstuck_retele,
            self._follower_stuck_pos,
            self._follower_sidestep_until,
            self._follower_sidestep_dir,
            self._follower_moving,
            self._follower_channeling_until,
            self._watchdog_potion_alert_ts,
            self._slot_last_ws_ts,
            self._slot_pids,
            self._party_invite_history,
            self._boss_safe_zones,
            self._boss_heavy_aoe,
            self._boss_ult_names,
            self._boss_dodge_logged_until,
            self._boss_last_dash_ts,
            self._recent_boss_pos,
            self._boss_moving,
            self._boss_strafe_next,
            self._boss_strafe_until,
            self._boss_strafe_dir,
            self._boss_freeze_until,
            self._manual_override_until,
            self._boss_aggro_until,
            self._boss_orbit_stuck,
            self._slot_last_tu_vi,
            self._loi_van_bolts,
            self._loi_van_logged_until,
            self._nk_milestone_logged,
            self._nk_logged_until,
            self._boss_loot_lock_until,
            self._slot_dead,
            self._slot_nearby_mobs,
            self._farm_target_eid,
            self._farm_visited,
            self._farm_last_dash_ts,
            self._farm_heading,
            self._farm_revive_attempts,
            self._farm_revive_last_ts,
            self._farm_last_atk,
            self._farm_anchor,
            self._farm_engaged_until,
            self._farm_still_ref,
            self._farm_dir,
            self._farm_next_flip,
            self._farm_stuck,
            self._farm_last_click_ts,
            self._farm_next_click_ts,
            self._farm_last_click_pos,
            self._farm_gc_fallback_until,
            self._route_state,
            self._route_no_map_log_ts,
            self._route_interrupted,
            self._farm_active_gc_until,
            self._tele_esc_last_ts,
            self._exp_sessions,
            self._manual_mouse_held,
            self._realtime_bosses,
            self._boss_return_state,
            self._boss_return_stuck,
            self._boss_arena_clamp,
            self._boss_kill_loot_until,
            self._last_boss_engaged,
            self._con_bang_air_until,
            self._con_bang_air_hp,
            self._con_bang_bomb_until,
            self._loot_blacklist,
            self._loot_last_sent_did,
            self._bag_full_until,
            self._bag_full_notified_until,
            self._than_thuc_last_ts,
            self._skill_spam_idx,
            self._skill_spam_next_ts,
            self._wild_beasts,
            self._beast_active_eid,
            self._beast_blacklist,
            self._beast_last_throw_ts,
            self._beast_paused_until,
            self._beast_last_talisman,
            self._beast_empty_talisman,
            self._bia_lock_until,
            self._bia_solved_eids,
            self._bia_active_submit,
            self._nk_chase_until,
            self._dash_charges,
            self._dash_max_stacks,
            self._dash_pending_check,
            self._tan_van_pending,
            self._tan_van_sent_key,
            self._uyen_map_chest_last_interrupt,
            self._uyen_map_chest_last_try,
            self._uyen_map_chest_opening,
            self._uyen_map_chest_probe_pos,
        ):
            _reorder_dict(d)

        for s in (
            self._pending_auto_combat,
            self._slot_was_in_world,
            self._auto_combat_before_dc,
            self._boss_auto_engaged,
            self._revive_pending,
            self._boss_active_slots,
            self._event_active_slots,
        ):
            _reorder_set(s)
        warned = getattr(self, "_revive_warned_slots", None)
        if isinstance(warned, set):
            _reorder_set(warned)

        self._sync_bg_keep_alive()
        self._save_cfg()
        self.refresh_slots()

    def _get_trusted_contacts(self) -> List[str]:
        """Hợp nhất danh sách tên hiển thị trong bảng tin cậy (tương thích ngược với trusted_inviters cũ)."""
        contacts = list(self.cfg.get("trusted_contacts", []))
        seen = set(contacts)
        for key in ("trusted_inviters", "trusted_traders"):
            for nm in self.cfg.get(key, []):
                s = str(nm).strip()
                if s and s not in seen:
                    contacts.append(s)
                    seen.add(s)
        self.cfg["trusted_contacts"] = contacts
        return contacts

    def _render_inviter_list(self) -> None:
        contacts = self._get_trusted_contacts()
        inviters = set(str(x).strip() for x in self.cfg.get("trusted_inviters", []) if str(x).strip())
        traders = set(str(x).strip() for x in self.cfg.get("trusted_traders", []) if str(x).strip())

        self.trusted_table.setRowCount(len(contacts))
        for r, nm in enumerate(contacts):
            self.trusted_table.setRowHeight(r, 24)
            it = QTableWidgetItem(nm)
            self.trusted_table.setItem(r, 0, it)

            def _make_chk_cell(checked: bool, on_toggle) -> QWidget:
                w = QWidget()
                lay = QHBoxLayout(w)
                lay.setContentsMargins(0, 0, 0, 0)
                lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
                cb = QCheckBox()
                cb.setChecked(checked)
                cb.toggled.connect(on_toggle)
                lay.addWidget(cb)
                return w

            self.trusted_table.setCellWidget(
                r, 1, _make_chk_cell(nm in inviters, lambda chk, name=nm: self._toggle_trusted_role(name, "inviter", chk))
            )
            self.trusted_table.setCellWidget(
                r, 2, _make_chk_cell(nm in traders, lambda chk, name=nm: self._toggle_trusted_role(name, "trader", chk))
            )

    def _toggle_trusted_role(self, name: str, role: str, enabled: bool) -> None:
        key = "trusted_inviters" if role == "inviter" else "trusted_traders"
        lst = [str(x).strip() for x in self.cfg.get(key, []) if str(x).strip()]
        if enabled:
            if name not in lst:
                lst.append(name)
        else:
            lst = [x for x in lst if x != name]
        self.cfg[key] = lst
        self._save_cfg()

    def _add_inviter_name(self, name: str) -> None:
        cleaned = name.strip()
        if not cleaned or cleaned.startswith("(Chưa có"):
            return
        contacts = self._get_trusted_contacts()
        if cleaned not in contacts:
            contacts.append(cleaned)
            self.cfg["trusted_contacts"] = contacts
            # Mặc định khi thêm mới: bật 👑 ĐT, còn 🤝 GD để TẮT để người dùng chủ động tick cho an toàn
            inv_lst = self.cfg.setdefault("trusted_inviters", [])
            if cleaned not in inv_lst:
                inv_lst.append(cleaned)
            self._save_cfg()
            self._render_inviter_list()

    def _add_logged_char(self) -> None:
        self._add_inviter_name(self.cmb_logged_chars.currentText())

    def _add_manual_inviter(self) -> None:
        self._add_inviter_name(self.ed_inviter.text())
        self.ed_inviter.clear()

    def _remove_selected_inviter(self) -> None:
        row = self.trusted_table.currentRow()
        contacts = self._get_trusted_contacts()
        if 0 <= row < len(contacts):
            removed = contacts.pop(row)
            self.cfg["trusted_contacts"] = contacts
            self.cfg["trusted_inviters"] = [x for x in self.cfg.get("trusted_inviters", []) if x != removed]
            self.cfg["trusted_traders"] = [x for x in self.cfg.get("trusted_traders", []) if x != removed]
            self._save_cfg()
            self._render_inviter_list()

    def _save_cfg(self) -> None:
        self.cfg["revive_delay_ms"] = int(self.spn_revive_ms.value())
        if hasattr(self, "cmb_beast_min_tier"):
            self.cfg["beast_min_tier"] = int(self.cmb_beast_min_tier.currentData() or 0)
        if hasattr(self, "cmb_beast_talisman_mode"):
            self.cfg["beast_talisman_mode"] = str(self.cmb_beast_talisman_mode.currentData() or "high_first")
        if hasattr(self, "cmb_desync_level"):
            self.cfg["desync_level"] = str(self.cmb_desync_level.currentData() or "medium")
        if hasattr(self, "chk_tg_sound"):
            self.cfg["thuong_gioi_sound"] = bool(self.chk_tg_sound.isChecked())
        if hasattr(self, "chk_tg_win_notify"):
            self.cfg["thuong_gioi_win_notify"] = bool(self.chk_tg_win_notify.isChecked())
        if hasattr(self, "cmb_tg_sound"):
            self.cfg["thuong_gioi_sound_profile"] = str(self.cmb_tg_sound.currentData() or "xianxia_flute")
        if hasattr(self, "cmb_ev_done_sound"):
            self.cfg["event_done_sound_profile"] = str(self.cmb_ev_done_sound.currentData() or "xianxia_guzheng")
        self.cfg["wait_leader_sec"] = int(self.spn_wait_sec.value())
        if hasattr(self, "chk_auto_trade"):
            self.cfg["auto_trade_enabled"] = bool(self.chk_auto_trade.isChecked())
        self.context.save_module_config(self.module_id, self.cfg)

    def _log_activity(self, slot_label: str, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.activity_list.insertItem(0, f"[{ts}] [{slot_label}] {msg}")
        while self.activity_list.count() > 100:
            self.activity_list.takeItem(self.activity_list.count() - 1)
        self.context.log("Auto", f"[{slot_label}] {msg}")

    # ==================== BỘ LÕI LỆCH PHA TỰ NHIÊN (CENTRALIZED DESYNC ENGINE) ====================
    # Quy tắc kiến trúc: MỌI chức năng auto trong map (hiện tại & tương lai) dùng chung 4 hàm này
    # để tự động lệch nhịp giữa các acc cùng map. Ngoại lệ: Né Boss & Khai Khẩu luôn 0ms delay!









    def _get_slot_widget(self, group_idx: int, slot_idx: int):
        groups = self.context.get_groups()
        if 0 <= group_idx < len(groups) and 0 <= slot_idx < len(groups[group_idx].slots):
            return groups[group_idx].slots[slot_idx]
        return None

    @staticmethod
    def _parse_slot_key(slot_key: str) -> Optional[Tuple[int, int]]:
        if len(slot_key) >= 4 and slot_key[0] == "G" and "S" in slot_key:
            try:
                g_str, s_str = slot_key[1:].split("S", 1)
                return int(g_str) - 1, int(s_str) - 1
            except ValueError:
                return None
        return None

    # ==================== 1. HỒI SINH, TỔ ĐỘI & DỊCH CHUYỂN ====================




































    # ==================== 1B. TỰ TẠO / BÙ TỔ ĐỘI & CHUYỂN ĐỘI TRƯỞNG (16 0b / 16 0f) ====================

















    # ==================== 2. TỰ NHẶT TOÀN BỘ ĐỒ RƠI (0x4e / 0x4f / 0x0c — ĐỘC LẬP 100%) ====================

    LOOT_PICKUP_RANGE = 240.0  # Gửi lệnh nhặt 0x0c từ <= 240px (tầm server nhận thật ~160px)
    LOOT_WALK_STOP = 95.0      # Chạy áp sát hẳn tới <= 95px quanh món đồ (xóa vùng chết 160..340px!)
    LOOT_WALK_RANGE = 680.0    # ~10.6 ô (tự chạy tới nhặt mọi đồ rơi quanh Boss)







    # ==================== 3. TỰ ĐI THEO ĐỘI TRƯỞNG + GIẢI KẸT ĐỔI KHU + TỰ BẬT H ====================















    # ==================== 4. TỰ NÉ TUYỆT SÁT BOSS (0x59) & TỰ ĐI THEO BOSS (0x58/0x59) ====================















































    def _tick_boss_and_loot_movement(self, slots_cfg: Dict[str, Any], now: float) -> None:
        """
        Điều phối di chuyển WASD cho các ô KHÔNG bật 'Theo ĐT':
        - Tôn trọng Manual Override (nhường tay 2.5s khi người chơi bấm phím/chuột thật).
        - Ưu tiên 1: Tự né Tuyệt Sát Boss (tạm tắt H -> chạy vào vòng sáng flag_safe==2 -> hết chiêu tự bật lại H).
        - Ưu tiên 2: Tự chạy nhặt đồ Boss vô chủ trong bán kính <= 6 ô.
        - Ưu tiên 3: Tự đi theo Boss (0x58 đổi tile*64 sang pixel + fallback tâm 0x59) kèm đánh võng tự nhiên.
        """
        self._event_active_slots.clear()
        self._boss_active_slots.clear()
        self._update_kk_countdown_label(now)
        for slot_key, sc in list(slots_cfg.items()):
            following_now = self.is_following(slot_key)
            # Khóa đứng yên tuyệt đối khi Boss hô "ĐỨNG YÊN!" (vd Độc Thiềm Vương · Thiềm Minh Chấn Hồn)
            if now < self._boss_freeze_until.get(slot_key, 0.0):
                self._boss_active_slots.add(slot_key)
                parsed = self._parse_slot_key(slot_key)
                if parsed is not None:
                    sl = self._get_slot_widget(parsed[0], parsed[1])
                    if sl is not None and sl.is_open:
                        sl.release_all_move_keys()
                self._boss_moving[slot_key] = False
                continue

            parsed_chk = self._parse_slot_key(slot_key)
            if parsed_chk is None:
                continue
            slot_chk = self._get_slot_widget(parsed_chk[0], parsed_chk[1])
            if slot_chk is None or not slot_chk.is_open:
                continue

            # 1) Tự dùng Thần Thức Tảo (SEND 15 bd 05 00) ĐỘC LẬP từng acc: CHỈ ở 6 map Thượng Giới (41..46),
            #    đồng bộ chuẩn đồng hồ CD 30s của server; CẤM spam khi đang giải Ngộ Đạo (s=1) hoặc Bia trên map đã lộ/giải xong!
            if bool(sc.get("auto_than_thuc", False)) and not getattr(slot_chk, "is_fishing_active", False):
                ch_tt = self._slot_char.get(slot_key)
                bia_busy_tt = (now < self._bia_lock_until.get(slot_key, 0.0)) or any(
                    k_b[0] == slot_key and now < exp_b for k_b, exp_b in self._bia_quiz_pending.items()
                )
                bia_all_revealed = False
                if ch_tt is not None and ch_tt.map_id in self._bia_by_map:
                    b_exp_tt, b_lst_tt = self._bia_by_map[ch_tt.map_id]
                    if now < b_exp_tt and b_lst_tt:
                        # Nếu mọi Bia trên map này đã lộ vị trí (v=1) hoặc đã đủ 5/5 -> không cần spam Thần Thức Tảo tìm Bia nữa
                        bia_all_revealed = all(
                            bool(b.get("visible", False)) or int(b.get("done_cnt", 0)) >= 5 or int(b.get("state", 0)) == 4
                            for b in b_lst_tt
                        )
                pos_tt = self._slot_pos.get(slot_key)
                px_tt = float(pos_tt[0]) if pos_tt is not None else 0.0
                py_tt = float(pos_tt[1]) if pos_tt is not None else 0.0
                already_scanned_tt = (
                    ch_tt is not None
                    and self._is_than_thuc_zone_scanned(ch_tt.map_id, ch_tt.channel, px_tt, py_tt, spacing_px=420.0)
                )
                if (
                    ch_tt is not None
                    and int(ch_tt.channel or 0) == 1
                    and ch_tt.map_id in THUONG_GIOI_MAP_IDS
                    and ch_tt.tier >= 9
                    and not bia_busy_tt
                    and not bia_all_revealed
                    and not already_scanned_tt
                    and not self._slot_dead.get(slot_key, False)
                    and (ch_tt.hp is None or ch_tt.hp > 0)
                    and now >= self._than_thuc_last_ts.get(slot_key, 0.0)
                ):
                    # Tạm chờ 4.5s đợi server trả RECV 0x62 (thành công -> +31.8s & khóa vùng 210s) hoặc 0x51 ('hồi còn X giây')
                    # Đồng thời giữ chỗ tạm 12s để 2 acc đứng gần nhau không cùng bấm quét trùng 1 vùng trong cùng giây!
                    self._than_thuc_last_ts[slot_key] = now + 4.5
                    self._record_than_thuc_zone(ch_tt.map_id, ch_tt.channel, px_tt, py_tt, ttl_sec=12.0)
                    # Lệch nhịp quét Thần Thức Tảo giữa các acc cùng map (3–7s) tránh quét đồng loạt như bot!
                    if self._desync_is_active(slot_key, ch_tt.map_id):
                        p_sc = self._desync_preset()
                        s_lo, s_hi = float(p_sc["scan"][0]), float(p_sc["scan"][1])
                        if s_hi > 0.0:
                            for peer_sk in self._desync_peers_on_map(slot_key, ch_tt.map_id):
                                if peer_sk != slot_key:
                                    self._than_thuc_last_ts[peer_sk] = max(
                                        self._than_thuc_last_ts.get(peer_sk, 0.0),
                                        now + random.uniform(s_lo, s_hi),
                                    )
                    slot_chk.send_ws_bytes(b"\x15\xbd\x05\x00")

            pos_ov = self._slot_pos.get(slot_key)

            # ƯU TIÊN SỐ 1 TUYỆT ĐỐI: Đang trong trạng thái VẬN (mở rương, thu hoạch, đào Khư Bảo, đọc/giải Bia Truyền Thừa...)
            # -> khóa đứng yên 100%, nhả sạch WASD và KHÔNG cho bất kỳ chức năng nào di chuyển làm ngắt thao tác vận!
            if (
                now < self._follower_channeling_until.get(slot_key, 0.0)
                or now < self._bia_lock_until.get(slot_key, 0.0)
            ):
                self._event_active_slots.add(slot_key)
                self._yield_farm_to_activity(slot_key, slot_chk, now, stop_gc=True)
                if self._boss_moving.get(slot_key, False):
                    self._boss_moving[slot_key] = False
                    slot_chk.release_all_move_keys()
                continue

            # Nhường quyền điều khiển khi người chơi đang giữ chuột (Click & Hold), thao tác tay (WASD/1-6/F2).
            # Nâng cấp v6.0: khi đang có Tuyệt Sát chết ngay (vòng sáng flag=2/4 hoặc _is_lethal_ult flag=1), rút ngắn thời gian chờ sau
            # khi thả chuột/phím xuống 0.6s (vẫn tuyệt đối tôn trọng khi đang giữ chuột __pointerHeld) để acc chính không bỏ lỡ né Tuyệt Sát!
            has_lethal_ult = bool(self._boss_safe_zones.get(slot_key)) or any(
                bool(h[1].get("_is_lethal_ult", False)) for h in (self._boss_heavy_aoe.get(slot_key) or [])
            )
            if has_lethal_ult:
                manual_blk = bool(self._manual_mouse_held.get(slot_key, False)) or (
                    now < (self._manual_override_until.get(slot_key, 0.0) - 1.4)
                )
            else:
                manual_blk = self._is_manual_override(slot_key, now)
            if manual_blk:
                continue

            if getattr(slot_chk, "is_fishing_active", False):
                continue

            # Fail-safe: luôn khôi phục Auto-Combat Unity nếu đã hết thời gian tạm dừng mở Rương Uyên
            _ru_ac_res = self._uyen_map_paused_ac.get(slot_key)
            if _ru_ac_res is not None and now >= _ru_ac_res:
                self._restore_uyen_paused_auto_combat(slot_key)

            boss_master_on = self.is_boss_dodge_master_enabled()
            # Thứ tự ưu tiên chuẩn: Né Boss > Khai Khẩu > Giao chiến Boss > Sự kiện > Nhặt đồ > Theo ĐT > Farm / Chạy bãi
            want_khai_khau = self.is_khai_khau_master_enabled() and bool(sc.get("auto_khai_khau", False))
            want_event = bool(sc.get("auto_event", False))
            want_dungeon = bool(sc.get("auto_dungeon", False))
            want_dodge = boss_master_on and bool(sc.get("dodge_boss", False))
            want_fboss = (not following_now) and want_dodge
            want_loot = False
            in_boss_kill_burst_w = (not following_now) and (now < self._boss_kill_loot_until.get(slot_key, 0.0)) and (now >= self._bag_full_until.get(slot_key, 0.0))
            want_farm = self.is_farm_master_enabled() and (not following_now) and bool(sc.get("farm_mob", False))
            want_two_hop = slot_key in self._two_hop_walk
            if not (want_dodge or want_fboss or want_khai_khau or want_event or want_dungeon or want_loot or in_boss_kill_burst_w or want_farm or want_two_hop):
                if (not following_now) and self._boss_moving.get(slot_key, False):
                    self._boss_moving[slot_key] = False
                    slot_chk.release_all_move_keys()
                continue

            slot = slot_chk
            pos = pos_ov
            if pos is None:
                continue
            fx, fy, _ = pos

            # --- Ưu tiên 0: TỰ ĐI BỘ XUYÊN CỔNG 2 CHẶNG TỚI MAP KHÔNG CÓ TRUYỀN TỐNG TRẬN (vd Long Uyên Phong -> Địa Hỏa Ma Uyên) ---
            th_job = self._two_hop_walk.get(slot_key)
            if th_job is not None:
                ch_th = self._slot_char.get(slot_key)
                if now >= float(th_job.get("expire_ts", 0.0)) or (
                    ch_th is not None and int(ch_th.map_id) == int(th_job["target_map_id"])
                ):
                    self._two_hop_walk.pop(slot_key, None)
                    if self._boss_moving.get(slot_key, False):
                        self._boss_moving[slot_key] = False
                        slot.release_all_move_keys()
                    if ch_th is not None and int(ch_th.map_id) == int(th_job["target_map_id"]):
                        self._log_activity(slot.display_name, f"✅ Đã tự xuyên cổng vào {th_job['target_name']}!")
                elif ch_th is not None and int(ch_th.map_id) == int(th_job["via_map_id"]):
                    dx_th, dy_th = float(th_job["door_x"]), float(th_job["door_y"])
                    # Loại cửa đích ra khỏi danh sách cổng cần né để A* dẫn thẳng xuyên qua cửa!
                    other_pts = [
                        pt for pt in (self._known_portals.get(int(ch_th.map_id)) or [])
                        if math.hypot(pt[0] - dx_th, pt[1] - dy_th) > 160.0
                    ]
                    aim_tx, aim_ty = self._nav_step_target(
                        int(ch_th.map_id), fx, fy, dx_th, dy_th, portals=other_pts, min_dist=140.0, max_nodes=1600
                    )
                    tvx, tvy = aim_tx - fx, aim_ty - fy
                    tlen = max(1.0, math.hypot(tvx, tvy))
                    tux, tuy = tvx / tlen, tvy / tlen
                    slot.set_move_keys_bg(
                        up=(tuy < -0.25),
                        down=(tuy > 0.25),
                        left=(tux < -0.25),
                        right=(tux > 0.25),
                    )
                    if (
                        math.hypot(dx_th - fx, dy_th - fy) > 320.0
                        and (now - self._boss_last_dash_ts.get(slot_key, 0.0)) >= 1.2
                        and self._nav_grid.is_dash_path_clear(int(ch_th.map_id), fx, fy, tux, tuy, 210.0, portals=other_pts)
                    ):
                        self._boss_last_dash_ts[slot_key] = now
                        slot.tap_dash_bg()
                    self._boss_moving[slot_key] = True
                    continue

            # --- Ưu tiên 1: NÉ TUYỆT SÁT & AoE BOSS (delegated to BossCombatMixin) ---
            want_dodge_any = want_dodge
            if self._tick_boss_dodge_slot(slot_key, slot, fx, fy, now, want_dodge, following_now):
                continue

            in_boss_zone = want_dodge_any and self._is_in_boss_range(slot_key, fx, fy, now, 1400.0)

            # --- Ưu tiên 1a-khaikhau: ⚡ KHAI KHẨU ĐỘC LẬP (delegated to KhaiKhauMixin) ---
            if want_khai_khau and not self._slot_dead.get(slot_key, False):
                if self._tick_khai_khau_slot(slot_key, parsed_chk, slot, fx, fy, now):
                    continue

            # --- Ưu tiên 1d: 🏰 BÍ CẢNH (delegated to DungeonMixin) ---
            if want_dungeon and not in_boss_zone:
                if self._tick_dungeon_slot(slot_key, slot, fx, fy, now):
                    continue

            # --- Ưu tiên 2: TỰ LÀM SỰ KIỆN '☁ Sự kiện' (delegated to EventsMixin) ---
            if want_event and not in_boss_zone:
                if self._tick_events_slot(slot_key, parsed_chk, slot, fx, fy, now, want_farm, in_boss_zone=in_boss_zone, want_loot=want_loot):
                    continue

            # --- Ưu tiên 2b: 💰 NHẶT ĐỒ RƠI (delegated to FarmMixin) ---
            in_boss_kill_walk = (
                (not following_now)
                and (now < self._boss_kill_loot_until.get(slot_key, 0.0))
                and (now >= self._bag_full_until.get(slot_key, 0.0))
            )
            if self._tick_loot_slot(slot_key, slot, fx, fy, now, want_loot, in_boss_kill_burst_w, in_boss_zone, following_now=following_now):
                continue

            # --- Ưu tiên 3: GIAO CHIẾN BOSS CẬN CHIẾN / ĐÁNH XA / ALL-IN (delegated to BossCombatMixin) ---
            if self._tick_boss_combat_slot(slot_key, slot, fx, fy, now, want_dodge, want_fboss, following_now):
                continue

            # --- Ưu tiên 4: 🌀 FARM QUÁI & CHẠY BÃI (delegated to FarmMixin) ---
            if self._tick_farm_slot(slot_key, sc, slot, fx, fy, now, want_farm, in_boss_zone=in_boss_zone, in_boss_kill_walk=in_boss_kill_walk, following_now=following_now):
                continue









