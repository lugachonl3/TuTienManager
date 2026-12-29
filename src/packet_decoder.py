"""Facade & main dispatcher for PacketDecoder (modularized into src/decoder/* in v7.76)."""
from __future__ import annotations
from diag_logger import log_suppressed

import json
import math
import re
import struct
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from boss_catalog import (
    BOSS_ID_TO_INFO,
    HERB_KIND_TO_NAME,
    MAP_ID_TO_NAME,
    classify_boss_category,
    get_boss_info,
    is_real_boss_kind,
    learn_map_name,
    tier_to_realm_name,
)
from ws_hook import extract_utf8_strings
from decoder.binary import _read_varint, _zigzag_decode, encode_zigzag_varint, unpack_0xde
from decoder.models import *  # noqa: F401,F403
from decoder.models import (
    _ITEM_ID_TO_NAME,
    _ITEM_NAME_TO_ID,
    _RE_GAIN_ITEM,
    _RE_PORTAL_MAP,
    BossRealtimeEvent,
    CharacterState,
    LiveBossState,
    LootDropEvent,
    WorldEventItem,
    classify_color_rarity,
    learn_item_name,
    merge_static_catalog,
    update_char_exp_and_canco,
)
from decoder.events_0x7b import Events0x7bMixin
from decoder.boss_combat import BossCombatMixin
from decoder.economy import EconomyMixin
from decoder.social_life import SocialLifeMixin


class PacketDecoder(Events0x7bMixin, BossCombatMixin, EconomyMixin, SocialLifeMixin):
    """Giải mã các gói tin WebSocket cho TuTienManager."""

    def __init__(self) -> None:
        self.characters: Dict[str, CharacterState] = {}
        self.player_names: Dict[int, str] = {}
        self.my_player_ids: Dict[str, int] = {}
        self._boss_entities: Dict[str, Dict[int, Tuple[int, str]]] = {}  # slot_key -> {eid: (boss_type, boss_name)}


    def get_or_create_char(self, slot_key: str) -> CharacterState:
        if slot_key not in self.characters:
            self.characters[slot_key] = CharacterState()
        return self.characters[slot_key]


    def process_packet(
        self, slot_key: str, direction: str, raw: bytes
    ) -> Dict[str, Any]:
        """
        Xử lý 1 gói tin và trả về dict các thay đổi phát hiện được.
        """
        result: Dict[str, Any] = {
            "char_updated": False,
            "char_name_changed": False,
            "boss_events": [],
            "live_bosses": None,  # List[LiveBossState] khi nhận gói sub=0x58
            "login_stage": None,  # 'login_ready' (0x40) | 'char_select' (0x43) | 'in_world' (0x44)
            "self_dead": None,  # True / False từ 0x5e
            "party_state": None,  # dict từ 0x68: {leader_id, members: [...]}
            "party_invite": None,  # dict từ 0x66 03: {inviter_pid, inviter_name}
            "trade_request": None,  # dict từ 0x66 04: {sender_pid, sender_name}
            "leader_summon": None,  # dict từ 0x66 08: {leader_pid, leader_name}
            "self_pos": None,  # dict từ SEND 0x09 hoặc RECV 0x44: {x, y, moving}
            "gather_send": None,  # dict từ SEND 0x13: {node_id}
            "rift_enter": None,  # dict từ SEND 0x12: {eid, raw} (Đội trưởng bước vào Khe Nứt / Linh Vực)
            "gather_state": None,  # dict từ RECV 0x5c: {state, node_id}
            "gather_empty": False,  # True khi 0x51 báo 'Không có linh thảo ở đây.'
            "ruins_exhausted": False,  # True khi 0x51 báo hết lượt tầm kinh
            "loot_drops_spawn": [],  # List[dict] từ RECV 0x4e: {drop_id, item_id, qty, x, y, owner_pid}
            "loot_drops_remove": [],  # List[int] từ RECV 0x4f: drop_id
            "combat_ch_blocked": False,  # True khi 0x51 báo 'thoát chiến 5 giây'
            "pk_blocked": False,  # True khi 0x51 báo đang vướng 10 giây PK
            "unstuck_cd": False,  # True khi 0x51 báo 'Vừa về làng: chờ...'
            "out_of_potion": "",  # Chuỗi cảnh báo khi hết đan hồi máu/linh lực (Watchdog)
            "portal_walk": False,  # True khi SEND 0x0b (đi bộ qua cổng chuyển map)
            "map_teleport": None,  # map_id khi SEND 0x11 (tele bằng Truyền Tống Trận)
            "market_summary": None,  # List[dict] từ RECV 0x73 04 (toàn bộ ~229 món trên Chợ)
            "market_history": None,  # List[dict] từ RECV 0x73 05: lịch sử giao dịch HBĐ của chính nhân vật
            "herb_nodes": None,  # List[dict] từ RECV 0x82 (toàn bộ Linh Dược đang mọc trên toàn server)
            "channel_bosses": None,  # dict từ RECV 0xaa: {map_id, map_name, boss_channels: [int]}
            "wanted_bosses": [],  # List[dict] từ RECV 0x49 khi thấy Boss 「Truy nã」
            "boss_spawns": [],  # List[dict] từ RECV 0x49: thực thể Boss thật đang trên màn hình {eid, boss_type, name, x, y, hp, max_hp}
            "ruins_left": None,  # int từ RECV 0x51 ("còn X lượt tầm kinh")
            "tien_khu_active": False,  # True CHỈ khi nhận 0x96 sub 3/4/5 hoặc 0x97 (đang thực sự trong trận Tiên Khư)
            "tien_khu_inactive": False,  # True khi nhận 0x96 sub 0/1/2/6 (ngoài Khư / đang xếp hàng / bảng tổng kết)
            "tien_khu_bo": None,  # dict từ RECV 0x96 (sub 3/4/5): {cx, cy, r, phase} vòng Bo an toàn Tiên Khư
            "tien_khu_objects": None,  # dict từ RECV 0x97: {is_full: bool, items: [...]}
            "tien_khu_enemies": None,  # List[dict] từ RECV 0x46: [{pid, name, x, y, hp}]
            "pvp_hits": [],  # List[dict] từ RECV 0x4D: [{target_pid, attacker_pid, dmg, flags}]
            "pvp_casts": [],  # List[dict] từ RECV 0x4B: [{pid, skill_id}] chiêu người chơi khác tung
            "pvp_player_gear": [],  # List[dict] từ RECV 0x47: [{pid, name, weapon}]
            "tien_khu_death": False,  # True khi 0x51 báo 'Đã thành Khư Hồn'
            "nearby_mobs": None,  # List[dict] từ RECV 0x46 (10Hz): [{eid, x, y, hp}] toàn bộ quái sống quanh nhân vật
            "revive_no_stones": False,  # True khi RECV 0x51 báo không đủ/hết linh thạch để hồi sinh
            "bag_full": False,  # True khi RECV 0x51 báo 'Hành trang đã đầy' -> tạm nghỉ spam nhặt 10s
            "loot_other_owner": False,  # True khi RECV 0x51 báo '... là chiến lợi phẩm của <Tên khác>'
            "boss_loot_same_device": False,  # True khi RECV 0x51 báo 'Máy này đã nhận quà con boss này qua nhân vật khác'
            "truyen_thua_bia": None,  # Dict[int, List[dict]] từ RECV 0x7b (etype=0x0e): danh sách Bia Truyền Thừa theo map_id
            "uyen_khich": None,  # Dict[int, dict] từ RECV 0x7b (etype=0x16): sự kiện Uyên Khích theo map_id
            "liet_phung": None,  # Dict[int, dict] từ RECV 0x7b (etype=0x0c): sự kiện Hư Không Liệt Phùng theo map_id
            "doat_xa_ta_tu": None,  # Dict[int, dict] từ RECV 0x7b (etype=0x10): sự kiện Đoạt Xá Tà Tu theo map_id
            "quy_khu_tide": None,  # Dict[int, dict] từ RECV 0x7b (etype=0x11): sự kiện Quy Khư Triều Tịch theo map_id
            "khai_khau_rifts": None,  # Dict[int, List[dict]] từ RECV 0x7b (etype 0x01/0x05/0x13...): khe nứt đếm ngược & vừa mở cho Khai Khẩu
            "thuong_gioi_upcoming": None,  # List[dict] từ RECV 0x7b (phase=1, map 41..46): mọi sự kiện Thượng Giới sắp mở
            "thuong_gioi_seen": None,  # List[dict] từ RECV 0x7b (map 41..46, mọi phase): tự động ghi nhận etype vào danh sách Cài đặt
            "map_event_completed": None,  # List[dict] từ RECV 0x7b: sự kiện trong map vừa hoàn thành / nhận quà / 120 điểm
            "active_map_events_0x7b": None,  # List[dict] từ RECV 0x7b: sự kiện đang chạy (phase=2) để bắt lúc kết thúc
            "uyen_boss_up": "",  # tên map từ RECV 0x5a (uyen_event.boss_up): Khích Nhãn Yêu đã xuất hiện
            "uyen_boss_down": "",  # tên map từ RECV 0x5a (uyen_event.boss_down): Khích Nhãn Yêu bị hạ -> Rương Uyên Khích xuất hiện
            "uyen_chest_opened": False,  # True khi RECV 0x51 báo 'Rương Uyên Khích: ...'
            "uyen_map_chests": None,  # dict từ RECV 0xc4 (Bích Diễm Uyên): {avail_mask, opened_mask} (bit i = eid 800+i)
            "uyen_map_chest_interrupt": "",  # 'hit' | 'moved' khi RECV 0x51 báo 'dừng mở Rương Uyên'
            "dong_phu_herbs": None,  # dict từ RECV 0xa3: {owner_pid, owner_name, plots: [{item_id, name, planted_ts, dry_ts, ripe_ts}]}
            "alchemy_start_send": None,  # dict từ SEND 0x15 96 01 02: {slot, recipe_id}
            "alchemy_collect_send": None,  # int furnace_slot từ SEND 0x15 97 01 01
            "alchemy_done": False,  # True khi RECV 0x51 báo 'Lò đan: mẻ ... đã xong'
            "alchemy_started_info": None,  # dict từ RECV 0x51 'Khai lô: <tên>, X phút nữa thì xong'
            "alchemy_start_ack": None,  # Optional[bool] từ RECV 0x62 96 01 <00|01>
            "alchemy_collect_ack": None,  # Optional[bool] từ RECV 0x62 97 01 <00|01>
            "tien_khu_enemy_left": None,  # int pid từ RECV 0x48
            "rare_drops": [],  # List[dict] từ RECV 0x51: [{item_id, name, qty, tier: 'S'|'A'}]
            "boss_zones": None,  # List[dict] từ RECV 0x59: [{zid, x, y, r1, dur, flag_safe}]
            "boss_ultimate": None,  # dict từ RECV 0x5a: {boss_name, skill_name, hint}
            "boss_killed": None,  # dict từ RECV 0x5a: {boss_name, killer, top_dmg}
            "boss_engaged": None,
            "combat_hits": [],  # List[dict] từ RECV 0x4C: {skill_id, target_eid, dmg, crit} của nhân vật mình  # dict từ RECV 0x4c (khi acc chạm/gây dmg lên Boss 0x49): {eid, boss_type, boss_name}
            "guild_boss_dmg": "",  # chuỗi đóng góp sát thương Bang Hội Tranh Phong từ 0x51
            "party_invite_cd": False,  # True khi 0x51 báo 'Gửi lời mời chậm thôi'
            "party_invite_busy": False,  # True khi 0x51 báo mục tiêu đã ở tổ đội khác
            "combat_action": False,  # True khi SEND 0x0a (tung chiêu/đánh quái -> đồng hồ 5s giao chiến)
            "combat_attack": None,  # dict từ SEND 0x0a: {x, y, dx, dy, kind, skill_id} (dùng cho Farm quái dao động)
            "dungeon_exit": False,  # True khi SEND 15 df 01 00 (bước qua Truyền Tống Môn rời Tàng Kinh Các)
            "boss_quota_msgs": [],  # List[str] từ RECV 0x51: thông báo đủ lượt quà Boss trong ngày
            "boss_quota_updated": False,  # True khi đọc được chuỗi lượt hạ Boss trong ngày từ 0x44 / 0x5e
            "ho_dao_msgs": [],  # List[str] từ RECV 0x51: thông báo Hộ đạo / Thiện duyên
            "thien_co_msgs": [],  # List[str] từ RECV 0x51: thông báo Thiên Cơ Chỉ Lộ
            "elite_spawns": [],  # List[dict] từ RECV 0x49: Quái Tinh Anh spawn {eid, kind, name, tier, hp, max_hp, x, y}
            "entity_despawns": [],  # List[int] từ RECV 0x4a: eid vừa chết / rời tầm quét
            "fishing_event": None,  # dict sự kiện câu cá mới nhất (giữ tương thích ngược)
            "fishing_events": [],  # List[dict] đầy đủ sự kiện câu cá trong gói gộp 0xde (không bị ghi đè!)
            "boss_reward_msgs": [],  # List[str] từ RECV 0x51: phần thưởng trực tiếp & đồ nhặt từ Boss
            "bia_result_msgs": [],  # List[dict] từ RECV 0x51: kết quả & phần thưởng Ngộ Đạo Bia Truyền Thừa
            "daily_event_counters": None,  # Dict từ RECV 0xde/0x5e: d=<day>;c=<nums> bộ đếm sự kiện trong ngày
            "boss_direct_msgs": [],  # List[str] thưởng trực tiếp vào túi (Hồn Điểm, Thiên Ma Hạch, Thiện duyên, Tự ghép...)
            "boss_picked_msgs": [],  # List[str] vật phẩm / trang bị nhặt được (+N <Vật phẩm>)
            "tu_vi_gain": 0,  # lượng Tu vi (EXP) tăng thêm vừa nhận
            "than_thuc_scan": None,  # dict từ RECV 0xf5: kết quả quét Thần Thức Tảo
            "than_thuc_ack": False,  # True khi RECV 0x62 bd 05 01 (kích hoạt Quét Thần Thức)
            "thuong_gioi_event": None,  # BossRealtimeEvent từ RECV 0x5a: sự kiện Thượng Giới (KHÔNG gồm Khe Nứt)
            "world_notice_5b": "",  # Thông báo thế giới từ RECV 0x5b
            "thien_duyen": None,  # Optional[int]: mức Thiện duyên hiện tại (0..300)
            "weapon_kind": None,  # Optional[int]: dòng vũ khí đang cầm (0..9 từ RECV 0x5f)
            "personal_notices": [],  # List[dict] từ RECV 0x51: tin riêng hữu ích đưa vào Tin Nhanh của tab
            "stall_listings": None,  # List[dict] từ RECV 0x81 01: kết quả tìm kiếm Sạp cá nhân (Linh Văn Đỏ, Trang bị...)
            "my_stall_listings": None,  # List[dict] từ RECV 0x81 02: danh sách đồ cá nhân đang treo / đã bán trên HBĐ
            "stall_buy_ack": None,   # Optional[bool] từ RECV 0x62 da 01 <00|01> (ACK mua đồ lẻ Sạp cá nhân)
            "tan_van_riddle": None,  # Optional[dict] từ RECV 0x51 'Bi văn: "..."' -> {question, answer}
            "tan_van_state": None,   # Optional[dict] từ RECV 0x5e 'K=...<map>_<bia>_<exp>_<el>_<qt>_<o0>_<o1>_<o2>'
            "tan_van_result": None,  # Optional[dict] từ RECV 0x51 'Phù văn ... sáng rực / sai' -> {ok, text}
            "stall_buy_toast": "",   # Chuỗi 0x51 liên quan đến mua sạp/nhận đồ để FeatureVerifier đối chiếu tên món về túi
            "wild_beasts": [],       # List[dict] từ RECV 0x49 + 0xb5: Linh Thú hoang dã bắt được {eid, name, x, y}
            "beast_capture_ack": None,  # Optional[bool] từ RECV 0x62 82 06 <00|01>
            "beast_capture_msg": None,  # Optional[dict] từ RECV 0x51: {kind: ok|gone|no_talisman|bag_full, text}
            "reforge_send": None,       # Optional[bytes] từ SEND 0x15 89 04 ... (Tẩy Luyện Thạch)
            "reforge_ack": None,        # Optional[bool] từ RECV 0x62 89 04 <00|01>
            "gear_snapshot": None,      # Optional[Dict[str, str]] từ RECV 0x5e ('Weapon=...;b201=...')
            "dash_sent": False,         # True khi SEND 0x28 (Nhân vật vừa lướt Dash thật)
        }
        if not raw:
            return result

        opcode = raw[0]
        ch = self.get_or_create_char(slot_key)

        # 1. Xử lý các gói SEND quan trọng (Auto đánh H, Đổi khu, Tọa độ 0x09, Cổng 0x0b, Tele 0x11, Hái cây 0x13)
        if direction == "SEND":
            if opcode == 0x15 and len(raw) == 4 and raw == b"\x15\xdf\x01\x00":
                result["dungeon_exit"] = True
            elif opcode == 0x15 and len(raw) >= 6 and raw[1] == 0x96 and raw[2] == 0x01 and raw[3] == 0x02:
                sl_z, off_a = _read_varint(raw, 4)
                rc_z, _ = _read_varint(raw, off_a) if sl_z is not None else (None, off_a)
                if sl_z is not None and rc_z is not None:
                    result["alchemy_start_send"] = {
                        "slot": _zigzag_decode(sl_z),
                        "recipe_id": _zigzag_decode(rc_z),
                    }
            elif opcode == 0x15 and len(raw) >= 4 and raw[1] == 0xBD and raw[2] == 0x05:
                result["than_thuc_sent"] = True
            elif opcode == 0x15 and len(raw) >= 5 and raw[1] == 0x89 and raw[2] == 0x04:
                result["reforge_send"] = raw
            elif opcode == 0x15 and len(raw) >= 5 and raw[1] == 0x97 and raw[2] == 0x01 and raw[3] == 0x01:
                sl_z, _ = _read_varint(raw, 4)
                if sl_z is not None:
                    result["alchemy_collect_send"] = _zigzag_decode(sl_z)
            elif opcode == 0x15 and len(raw) >= 3 and raw[2] == 0x02:
                if raw[1] == 0x9A:
                    ev_f = {"type": "cast_sent"}
                    result["fishing_event"] = ev_f
                    result["fishing_events"].append(ev_f)
                elif raw[1] == 0x9D and len(raw) >= 5 and raw[4] == 0x04:
                    ev_f = {"type": "reel_start"}
                    result["fishing_event"] = ev_f
                    result["fishing_events"].append(ev_f)
                elif raw[1] == 0x9B:
                    ev_f = {"type": "reel_end"}
                    result["fishing_event"] = ev_f
                    result["fishing_events"].append(ev_f)
                elif len(raw) >= 5 and raw[1] == 0x81 and raw[3] == 0x01:
                    new_auto = raw[4] != 0x00
                    if ch.auto_combat != new_auto:
                        ch.auto_combat = new_auto
                        ch.last_updated = datetime.now().strftime("%H:%M:%S")
                        result["char_updated"] = True
                elif len(raw) >= 6 and raw[1] == 0xC0 and raw[3] == 0x02 and raw[4] == 0x02:
                    ch_z, _ = _read_varint(raw, 5)
                    if ch_z is not None:
                        new_ch = _zigzag_decode(ch_z) + 1
                        if 1 <= new_ch <= 65 and ch.channel != new_ch:
                            ch.channel = new_ch
                            result["char_updated"] = True
            elif opcode == 0x09 and len(raw) >= 6:
                _seq, off = _read_varint(raw, 1)
                xz, off = _read_varint(raw, off)
                yz, off = _read_varint(raw, off)
                if xz is not None and yz is not None and off + 2 <= len(raw):
                    result["self_pos"] = {
                        "x": _zigzag_decode(xz),
                        "y": _zigzag_decode(yz),
                        "moving": raw[off + 1] != 0,
                    }
            elif opcode == 0x0A:
                result["combat_action"] = True
                if len(raw) >= 15:
                    xz, off = _read_varint(raw, 3)
                    yz, off = _read_varint(raw, off)
                    if xz is not None and yz is not None and off + 8 <= len(raw):
                        dx_a, dy_a = struct.unpack_from("<ff", raw, off)
                        if not (math.isnan(dx_a) or math.isnan(dy_a) or abs(dx_a) > 2.0 or abs(dy_a) > 2.0):
                            result["combat_attack"] = {
                                "x": _zigzag_decode(xz),
                                "y": _zigzag_decode(yz),
                                "dx": float(dx_a),
                                "dy": float(dy_a),
                                "kind": int(raw[1]),
                                "skill_id": int(raw[2]),
                            }
            elif opcode == 0x28:
                result["dash_sent"] = True
            elif opcode == 0x0B:
                result["portal_walk"] = True
            elif opcode == 0x11 and len(raw) >= 2:
                mid_z, off_11 = _read_varint(raw, 1)
                if mid_z is not None:
                    result["map_teleport"] = _zigzag_decode(mid_z)
                    # Nếu tele chọn thẳng khu (SEND 0x11 <zz(map)> <zz(ch_0based)>) -> cập nhật ch.channel ngay!
                    if off_11 < len(raw):
                        ch11_z, _ = _read_varint(raw, off_11)
                        if ch11_z is not None:
                            new_ch11 = _zigzag_decode(ch11_z) + 1
                            if 1 <= new_ch11 <= 65 and ch.channel != new_ch11:
                                ch.channel = new_ch11
                                result["char_updated"] = True
            elif opcode == 0x12 and len(raw) >= 2:
                reid_z, _ = _read_varint(raw, 1)
                result["rift_enter"] = {
                    "eid": _zigzag_decode(reid_z) if reid_z is not None else 0,
                    "raw": bytes(raw),
                }
            elif opcode == 0x13 and len(raw) >= 2:
                nid_z, _ = _read_varint(raw, 1)
                if nid_z is not None:
                    result["gather_send"] = {"node_id": _zigzag_decode(nid_z)}
            return result

        # 1b. Gói RECV 0x40: Handshake xong — Màn hình đăng nhập Unity sẵn sàng
        if opcode == 0x40:
            result["login_stage"] = "login_ready"
            return result

        # 2. Gói RECV 0x43: Danh sách chọn nhân vật (chứa tên nhân vật)
        if opcode == 0x43:
            result["login_stage"] = "char_select"
            strings = extract_utf8_strings(raw)
            if strings:
                candidate = strings[0].strip()
                if candidate and ";" not in candidate and candidate != ch.name:
                    ch.name = candidate
                    ch.last_updated = datetime.now().strftime("%H:%M:%S")
                    result["char_updated"] = True
                    result["char_name_changed"] = True
            return result

        # 2b. Gói RECV 0x51: Các thông báo hệ thống (chặn đổi khu / PK / về làng / hết đan / linh thảo / tầm kinh)
        if opcode == 0x51:
            txt51 = raw.decode("utf-8", errors="ignore")
            self._check_toast_51_flags(txt51, result)
            if result.get("ruins_left") is not None:
                ch.ruins_left = int(result["ruins_left"])
                result["char_updated"] = True
            if result.get("thien_duyen") is not None:
                ch.thien_duyen = int(result["thien_duyen"])
                result["char_updated"] = True
            return result

        # 3. Gói RECV 0xde: giải nén ĐÚNG 1 LẦN duy nhất để tối ưu CPU
        full_text = ""
        boss_events: List[BossRealtimeEvent] = []
        subs: List[bytes] = []
        text_subs: List[bytes] = []

        if opcode == 0xDE or opcode in (0x44, 0x46, 0x47, 0x48, 0x49, 0x4A, 0x4C, 0x4E, 0x4F, 0x58, 0x59, 0x5A, 0x5B, 0x5C, 0x5E, 0x5F, 0x61, 0x62, 0x66, 0x68, 0x73, 0x7B, 0x7F, 0x81, 0x82, 0x96, 0x97, 0x9B, 0xA3, 0xAA, 0xB5, 0xC4, 0xCE, 0xCF, 0xF5):
            subs = unpack_0xde(raw) if opcode == 0xDE else [raw]
            beast_candidates_49: Dict[int, dict] = {}
            beast_confirmed_b5: Dict[int, Tuple[int, int]] = {}  # eid -> (species_b, tier_b)
            for sub in subs:
                if not sub:
                    continue
                sop = sub[0]
                if sop == 0x58:
                    parsed_58 = self._parse_world_bosses_0x58(sub)
                    if parsed_58 is not None:
                        result["live_bosses"] = parsed_58
                elif sop == 0x96 and len(sub) >= 2:
                    sub96 = sub[1]
                    if sub96 in (3, 4, 5) and len(sub) > 80:
                        result["tien_khu_active"] = True
                        o96 = 2
                        v96: List[int] = []
                        while o96 < len(sub) and len(v96) < 22:
                            val96, o96 = _read_varint(sub, o96)
                            if val96 is None:
                                break
                            v96.append(_zigzag_decode(val96))
                        if len(v96) >= 20:
                            bcx, bcy, br = v96[16] * 4, v96[17] * 4, v96[18] * 4
                            if br > 200 and 0 < bcx < 40000 and 0 < bcy < 40000:
                                result["tien_khu_bo"] = {
                                    "cx": bcx,
                                    "cy": bcy,
                                    "r": br,
                                    "phase": max(0, int(v96[19])),
                                }
                    elif sub96 in (0, 1, 2, 6):
                        result["tien_khu_inactive"] = True
                elif sop == 0x97 and len(sub) >= 10:
                    tk_obj = self._parse_tien_khu_objects_0x97(sub)
                    if tk_obj is not None:
                        result["tien_khu_active"] = True
                        result["tien_khu_objects"] = tk_obj
                elif sop == 0x46 and len(sub) > 34:
                    tk_en, nb_mobs = self._parse_0x46_entities(sub)
                    if tk_en:
                        result["tien_khu_enemies"] = tk_en
                    if nb_mobs is not None:
                        if ch.map_id < 200:
                            sb_ign = getattr(self, "_summoned_boss_eids", {}).get(slot_key)
                            if sb_ign:
                                nb_mobs = [m for m in nb_mobs if int(m.get("eid", 0) or 0) not in sb_ign]
                        result["nearby_mobs"] = nb_mobs
                elif sop == 0x48 and len(sub) >= 2:
                    lpid_z, _ = _read_varint(sub, 1)
                    if lpid_z is not None:
                        result["tien_khu_enemy_left"] = _zigzag_decode(lpid_z)
                elif sop == 0x82 and len(sub) >= 2:
                    parsed_herbs = self._parse_herb_nodes_0x82(sub)
                    if parsed_herbs is not None:
                        result["herb_nodes"] = parsed_herbs
                elif sop == 0xAA and len(sub) >= 18:
                    ch_info = self._parse_channel_grid_0xaa_raw(sub)
                    if ch_info is not None:
                        result["channel_bosses"] = ch_info
                elif sop == 0x49 and len(sub) >= 16:
                    if b"Truy" in sub:
                        wb = self._parse_wanted_boss_0x49(sub, ch)
                        if wb is not None:
                            result["wanted_bosses"].append(wb)
                    # Ghi nhận thực thể Boss (eid 900000..909999, kind >= 900) để báo ngay khi acc chạm/gây sát thương
                    off_b = 1
                    eid_zb, off_b = _read_varint(sub, off_b)
                    kind_zb, off_b = _read_varint(sub, off_b)
                    if eid_zb is not None and kind_zb is not None:
                        eid_b = _zigzag_decode(eid_zb)
                        kind_b = _zigzag_decode(kind_zb)
                        if (900000 <= eid_b < 910000 or 140 <= kind_b <= 199) and off_b < len(sub):
                            nlen_b, off_b = _read_varint(sub, off_b)
                            if nlen_b and 2 <= nlen_b <= 80 and off_b + nlen_b <= len(sub):
                                nm_b = sub[off_b : off_b + nlen_b].decode("utf-8", errors="ignore").strip()
                                off_b += nlen_b
                                _tb, off_b = _read_varint(sub, off_b)
                                hpb_z, off_b = _read_varint(sub, off_b)
                                mhpb_z, off_b = _read_varint(sub, off_b)
                                xb_z, off_b = _read_varint(sub, off_b)
                                yb_z, off_b = _read_varint(sub, off_b)
                                if 900000 <= eid_b < 910000 and kind_b >= 900 and nm_b:
                                    mhp_b_val = max(1, _zigzag_decode(mhpb_z)) if mhpb_z is not None else 0
                                    is_real_b = is_real_boss_kind(kind_b, nm_b) and (
                                        ch.map_id >= 200
                                        or kind_b in BOSS_ID_TO_INFO
                                        or mhp_b_val >= 1_000_000
                                    )
                                    if is_real_b:
                                        self._boss_entities.setdefault(slot_key, {})[eid_b] = (kind_b, nm_b)
                                        if None not in (hpb_z, mhpb_z, xb_z, yb_z):
                                            result["boss_spawns"].append(
                                                {
                                                    "eid": eid_b,
                                                    "boss_type": kind_b,
                                                    "name": nm_b,
                                                    "hp": _zigzag_decode(hpb_z),
                                                    "max_hp": mhp_b_val,
                                                    "x": _zigzag_decode(xb_z),
                                                    "y": _zigzag_decode(yb_z),
                                                }
                                            )
                                    elif ch.map_id < 200:
                                        # Ghi nhận eid của Boss triệu hồi bởi Linh Thú hoang (1400..1499 / '· Triệu Hồi' / < 1M HP)
                                        # để loại bỏ luôn khỏi nearby_mobs (Farm Quái / Chạy Bãi không bao giờ đánh nhầm!)
                                        if not hasattr(self, "_summoned_boss_eids"):
                                            self._summoned_boss_eids: Dict[str, Set[int]] = {}
                                        sb_set = self._summoned_boss_eids.setdefault(slot_key, set())
                                        if len(sb_set) > 256:
                                            sb_set.clear()
                                        sb_set.add(eid_b)
                                elif kind_b < 900 and nm_b and None not in (xb_z, yb_z):
                                    hp_wb = _zigzag_decode(hpb_z) if hpb_z is not None else 0
                                    mhp_wb = max(1, _zigzag_decode(mhpb_z)) if mhpb_z is not None else 0
                                    beast_candidates_49[eid_b] = {
                                        "eid": eid_b,
                                        "kind": kind_b,
                                        "name": nm_b,
                                        "x": _zigzag_decode(xb_z),
                                        "y": _zigzag_decode(yb_z),
                                        "hp": hp_wb,
                                        "max_hp": mhp_wb,
                                    }
                elif sop == 0xB5 and len(sub) >= 4:
                    # RECV 0xb5 01 <zz(eid)> <species_byte> <tier_byte> <timer_byte>:
                    # Đánh dấu Linh Thú hoang dã bắt được + phẩm chất (0=Phàm, 1=Linh, 2=Huyền, 3=Địa, 4=Thiên, 5=Thần)!
                    be_z, off_b5 = _read_varint(sub, 2)
                    if be_z is not None:
                        be_id = _zigzag_decode(be_z)
                        if be_id > 0:
                            sp_b = int(sub[off_b5]) if off_b5 < len(sub) else -1
                            tier_b = int(sub[off_b5 + 1]) if (off_b5 + 1) < len(sub) else -1
                            beast_confirmed_b5[be_id] = (sp_b, tier_b)
                elif sop == 0x4C and len(sub) >= 6:
                    my_pid_4c = self.my_player_ids.get(slot_key, 0)
                    if my_pid_4c > 0:
                        off_c = 1
                        aid_z, off_c = _read_varint(sub, off_c)
                        sk_z, off_c = _read_varint(sub, off_c)
                        tid_z, off_c = _read_varint(sub, off_c)
                        if aid_z is not None and tid_z is not None and _zigzag_decode(aid_z) == my_pid_4c:
                            tid_c = _zigzag_decode(tid_z)
                            boss_map = self._boss_entities.get(slot_key)
                            if boss_map and result.get("boss_engaged") is None:
                                binfo = boss_map.get(tid_c)
                                if binfo is not None:
                                    result["boss_engaged"] = {
                                        "eid": tid_c,
                                        "boss_type": binfo[0],
                                        "boss_name": binfo[1],
                                    }
                            # Giải mã sát thương & cờ chí mạng cho Combat Meter Pro (GĐ 3)
                            _tx_z, off_c = _read_varint(sub, off_c)
                            _ty_z, off_c = _read_varint(sub, off_c)
                            dmg_z, off_c = _read_varint(sub, off_c)
                            if dmg_z is not None and off_c < len(sub):
                                dmg_v = _zigzag_decode(dmg_z)
                                if dmg_v > 0:
                                    result["combat_hits"].append(
                                        {
                                            "skill_id": _zigzag_decode(sk_z) if sk_z is not None else 0,
                                            "target_eid": tid_c,
                                            "dmg": dmg_v,
                                            "crit": int(sub[off_c]),
                                        }
                                    )
                elif sop == 0x4A and len(sub) >= 2:
                    eid_z, _ = _read_varint(sub, 1)
                    if eid_z is not None:
                        eid_rm = _zigzag_decode(eid_z)
                        result["entity_despawns"].append(eid_rm)
                        bm_rm = self._boss_entities.get(slot_key)
                        if bm_rm:
                            bm_rm.pop(eid_rm, None)
                elif sop == 0x73 and len(sub) >= 6 and sub[1] == 0x04:
                    parsed_mkt = self._parse_market_summary_0x73(sub)
                    if parsed_mkt:
                        result["market_summary"] = parsed_mkt
                elif sop == 0x73 and len(sub) >= 6 and sub[1] == 0x05:
                    parsed_mhist = self._parse_market_history_0x73_05(sub)
                    if parsed_mhist is not None:
                        result["market_history"] = parsed_mhist
                elif sop == 0x81 and len(sub) >= 5 and sub[1] == 0x01:
                    parsed_stall = self._parse_stall_listings_0x81(sub)
                    if parsed_stall is not None:
                        result["stall_listings"] = parsed_stall
                elif sop == 0x81 and len(sub) >= 6 and sub[1] == 0x02:
                    parsed_my_stall = self._parse_my_stall_listings_0x81(sub)
                    if parsed_my_stall is not None:
                        result["my_stall_listings"] = parsed_my_stall
                elif sop == 0x4E and len(sub) >= 16:
                    drop = self._parse_loot_drop_0x4e(sub)
                    if drop is not None:
                        result["loot_drops_spawn"].append(drop)
                elif sop == 0x4F and len(sub) >= 2:
                    did_z, _ = _read_varint(sub, 1)
                    if did_z is not None:
                        result["loot_drops_remove"].append(_zigzag_decode(did_z))
                elif sop == 0x5C and len(sub) >= 3:
                    nid_z, off_5c = _read_varint(sub, 2)
                    if nid_z is not None:
                        st_5c = sub[1]
                        dur_5c = 0.0
                        rewards_5c: List[str] = []
                        if st_5c == 0 and len(sub) >= off_5c + 6:
                            try:
                                dval = struct.unpack_from("<f", sub, len(sub) - 5)[0]
                                if 0.5 <= dval <= 30.0:
                                    dur_5c = float(dval)
                            except Exception as _exc:
                                log_suppressed('packet_decoder.process_packet', _exc)
                        elif st_5c == 2:
                            tail = sub[off_5c:]
                            if len(tail) >= 11:
                                cnt = tail[9]
                                if 1 <= cnt <= 10:
                                    toff = 10
                                    for _ in range(cnt):
                                        iz, toff = _read_varint(tail, toff)
                                        qz, toff = _read_varint(tail, toff)
                                        if iz is None or qz is None:
                                            break
                                        iid = _zigzag_decode(iz)
                                        qty = _zigzag_decode(qz)
                                        nm = _ITEM_ID_TO_NAME.get(iid, f"Vật phẩm #{iid}")
                                        rewards_5c.append(f"+{qty} {nm}")
                        result["gather_state"] = {
                            "state": st_5c,
                            "node_id": _zigzag_decode(nid_z),
                            "duration": dur_5c,
                            "rewards": rewards_5c,
                        }
                elif sop == 0xC4 and len(sub) >= 3:
                    result["uyen_map_chests"] = {
                        "avail_mask": int(sub[1]),
                        "opened_mask": int(sub[2]),
                    }
                elif sop == 0x44 and len(sub) > 12:
                    result["login_stage"] = "in_world"
                    self._boss_entities.pop(slot_key, None)
                    # Lấy my_player_id từ gói 0x44 (44 [v1] [v2] [v3] [my_pid_varint])
                    off = 1
                    v1, off = _read_varint(sub, off)
                    v2, off = _read_varint(sub, off)
                    v3, off = _read_varint(sub, off)
                    pid_z, off = _read_varint(sub, off)
                    if v2 is not None and v3 is not None:
                        sx0, sy0 = _zigzag_decode(v2), _zigzag_decode(v3)
                        # Tọa độ trong RECV 0x44 được server nén chia 4 (tile*16+8) -> nhân 4 sang hệ pixel gốc của SEND 0x09 (tile*64+32)
                        if 0 < sx0 < 20000 and 0 < sy0 < 20000:
                            result["self_pos"] = {"x": sx0 * 4, "y": sy0 * 4, "moving": False}
                    if pid_z is not None:
                        my_pid = _zigzag_decode(pid_z)
                        if my_pid > 0:
                            self.my_player_ids[slot_key] = my_pid
                            if ch.name:
                                self.player_names[my_pid] = ch.name
                    if len(sub) > 100:
                        txt44 = sub.decode("utf-8", errors="ignore")
                        if "|" in txt44:
                            self._try_parse_character_blob(ch, txt44, result)
                        self._parse_boss_daily_kills_blob(ch, txt44, result)
                elif sop == 0x47 and len(sub) > 6:
                    pid_z, off = _read_varint(sub, 1)
                    if pid_z is not None and off < len(sub):
                        pid_47 = _zigzag_decode(pid_z)
                        nlen = sub[off]
                        off += 1
                        pname = ""
                        if 1 <= nlen <= 32 and off + nlen <= len(sub):
                            try:
                                pname = sub[off : off + nlen].decode("utf-8").strip()
                                if pname:
                                    self.player_names[pid_47] = pname
                            except UnicodeDecodeError:
                                pass
                        if pid_47 > 0:
                            raw_tail47 = sub[off:].decode("utf-8", errors="ignore").lower()
                            wpn_47 = ""
                            for k_pb, w_lbl in (
                                ("pb_cham", "Châm"),
                                ("pb_cung", "Cung"),
                                ("pb_kiem", "Kiếm"),
                                ("pb_dao", "Đao"),
                                ("pb_thuong", "Thương"),
                                ("pb_liem", "Liêm"),
                                ("pb_quat", "Quạt"),
                                ("pb_but", "Bút"),
                                ("pb_truong", "Trượng"),
                                ("pb_quyen", "Quyền"),
                                ("pb_phien", "Phiên"),
                            ):
                                if k_pb in raw_tail47:
                                    m_tier = re.search(rf"{k_pb}_(\d+)", raw_tail47)
                                    wpn_47 = f"{w_lbl} B{m_tier.group(1)}" if m_tier else w_lbl
                                    break
                            mount_47 = ""
                            for k_mt, m_lbl in (
                                ("can_dau_van", "Cân Đẩu Vân"),
                                ("phuong_hoang", "Phượng Hoàng"),
                                ("bach_trach", "Bạch Trạch"),
                                ("cuu_tieu_loi_te", "Lôi Tê"),
                                ("loi_giac_thanh_nguu", "Thanh Ngưu"),
                                ("huyet_nguyet_u_buc", "U Bức"),
                                ("thu_cac_linh_giap", "Linh Giáp"),
                                ("thanh_loc", "Thanh Lộc"),
                            ):
                                if k_mt in raw_tail47:
                                    mount_47 = m_lbl
                                    break
                            if wpn_47 or mount_47 or pname:
                                result["pvp_player_gear"].append(
                                    {"pid": pid_47, "name": pname, "weapon": wpn_47, "mount": mount_47}
                                )
                elif sop == 0x4B and len(sub) >= 8:
                    o4b = 1
                    vs4b: List[int] = []
                    while o4b < len(sub) and len(vs4b) < 7:
                        v4b, o4b = _read_varint(sub, o4b)
                        if v4b is None:
                            break
                        vs4b.append(_zigzag_decode(v4b))
                    if len(vs4b) >= 6:
                        caster_pid = vs4b[0]
                        sid_4b = vs4b[5]
                        my_pid_4b = self.my_player_ids.get(slot_key, 0)
                        if caster_pid > 0 and caster_pid != my_pid_4b and 1 <= sid_4b <= 2000:
                            result["pvp_casts"].append({"pid": caster_pid, "skill_id": sid_4b})
                elif sop == 0x4D and len(sub) >= 10:
                    o4d = 1
                    vs4d: List[int] = []
                    while o4d < len(sub) and len(vs4d) < 7:
                        v4d, o4d = _read_varint(sub, o4d)
                        if v4d is None:
                            break
                        vs4d.append(_zigzag_decode(v4d))
                    if len(vs4d) >= 7:
                        tgt_pid, _u1, dmg_4d, flg_4d, _x4d, _y4d, atk_pid = vs4d[:7]
                        my_pid_4d = self.my_player_ids.get(slot_key, 0)
                        if dmg_4d > 0 and atk_pid > 0 and (my_pid_4d <= 0 or tgt_pid == my_pid_4d) and atk_pid != tgt_pid:
                            result["pvp_hits"].append(
                                {
                                    "target_pid": tgt_pid,
                                    "attacker_pid": atk_pid,
                                    "dmg": dmg_4d,
                                    "flags": flg_4d,
                                }
                            )
                elif sop == 0x59 and len(sub) > 2:
                    zones = self._parse_boss_zones_0x59(sub)
                    if zones:
                        result["boss_zones"] = zones
                elif sop == 0x61 and 24 <= len(sub) <= 36 and sub[1] == 0x01:
                    bolt = self._parse_loi_van_bolt_0x61(sub)
                    if bolt is not None:
                        result.setdefault("loi_van_bolts", []).append(bolt)
                elif sop == 0x7B and len(sub) >= 16:
                    parsed_7b = self._parse_loi_van_clouds_0x7b(sub)
                    if parsed_7b is not None:
                        result["loi_van_clouds"] = parsed_7b["loi_van"]
                        result["nguyen_khi_clouds"] = parsed_7b["nguyen_khi"]
                        result["truyen_thua_bia"] = parsed_7b["truyen_thua_bia"]
                        result["uyen_khich"] = parsed_7b["uyen_khich"]
                        result["liet_phung"] = parsed_7b["liet_phung"]
                        result["doat_xa_ta_tu"] = parsed_7b["doat_xa_ta_tu"]
                        result["quy_khu_tide"] = parsed_7b["quy_khu_tide"]
                        result["khai_khau_rifts"] = parsed_7b["khai_khau_rifts"]
                        result["linh_thu_xuat_the"] = parsed_7b["linh_thu_xuat_the"]
                        result["thuong_gioi_upcoming"] = parsed_7b["thuong_gioi_upcoming"]
                        result["thuong_gioi_seen"] = parsed_7b["thuong_gioi_seen"]
                        result["map_event_completed"] = parsed_7b["map_event_completed"]
                        result["active_map_events_0x7b"] = parsed_7b["active_map_events_0x7b"]
                elif sop == 0x5A and len(sub) > 12:
                    self._parse_boss_announce_0x5a(sub, result)
                elif sop == 0x5B and len(sub) > 8:
                    msg_5b = self._parse_world_notice_0x5b(sub)
                    if msg_5b:
                        result["world_notice_5b"] = msg_5b
                elif sop == 0x7F and len(sub) >= 16:
                    dg_7f = self._parse_dungeon_state_0x7f(sub)
                    if dg_7f is not None:
                        result["dungeon_state_7f"] = dg_7f
                        dg_mid = int(dg_7f.get("map_id", 0) or 0)
                        if dg_mid >= 200 and ch.map_id != dg_mid:
                            ch.map_id = dg_mid
                            result["char_updated"] = True
                elif sop == 0x9B and len(sub) >= 4:
                    bz = self._parse_bazaar_0x9b(sub)
                    if bz is not None:
                        if bz[0] == "list":
                            result["bazaar_stalls_list"] = bz[1]
                        elif bz[0] == "detail":
                            result["bazaar_stall_detail"] = bz[1]
                elif sop == 0xA3 and len(sub) > 16:
                    dp_herbs = self._parse_dong_phu_0xa3(sub, ch)
                    if dp_herbs is not None:
                        result["dong_phu_herbs"] = dp_herbs
                elif sop == 0xCE and len(sub) > 4:
                    self._parse_specialty_tab_0xce(sub, ch, result)
                elif sop == 0xCF and len(sub) > 4:
                    self._parse_specialty_bag_0xcf(sub, ch, result)
                elif sop == 0xF5 and len(sub) >= 12:
                    scan_f5 = self._parse_than_thuc_0xf5(sub)
                    if scan_f5 is not None:
                        result["than_thuc_scan"] = scan_f5
                elif sop == 0x5E and len(sub) >= 20:
                    dead_flag = self._parse_self_death_0x5e(sub)
                    if dead_flag is not None:
                        result["self_dead"] = dead_flag
                    if len(sub) >= 35:
                        sub_txt_5e = sub.decode("utf-8", errors="ignore")
                        self._parse_boss_daily_kills_blob(ch, sub_txt_5e, result)
                        # Cập nhật Căn Cơ realtime từ RECV 0x5e (vd '2:4395439595' hoặc '0:9228,1:15609000,2:4395439595')
                        if ":" in sub_txt_5e and ("=" not in sub_txt_5e[:40]):
                            cc_matches = re.findall(r"(?:^|[\x00-\x1f,])([0-3]):(\d{6,13})(?=[\x00-\x1f,]|$)", sub_txt_5e)
                            if cc_matches:
                                cc_changed = False
                                for r_s, v_s in cc_matches:
                                    ri, vi = int(r_s), int(v_s)
                                    if vi >= ch.can_co_raw.get(ri, 0):
                                        ch.can_co_raw[ri] = vi
                                        cc_changed = True
                                if cc_changed:
                                    update_char_exp_and_canco(ch)
                                    result["char_updated"] = True
                        if "d=" in sub_txt_5e and ";c=" in sub_txt_5e:
                            m_dc5e = re.search(r"d=(\d+);c=([0-9]+(?:\.[0-9]+){3,})", sub_txt_5e)
                            if m_dc5e:
                                result["daily_event_counters"] = {
                                    "day": int(m_dc5e.group(1)),
                                    "counts": [int(x) for x in m_dc5e.group(2).split(".") if x.isdigit()],
                                }
                        if "K=" in sub_txt_5e:
                            m_tvk = re.search(
                                r"K=\d+\.\d+\.[^.\x00-\x1f]*\.(\d+)_(\d+)_(\d+)_(\d+)_(\d+)_(\d+)_(\d+)_(\d+)",
                                sub_txt_5e,
                            )
                            if m_tvk:
                                result["tan_van_state"] = {
                                    "map_id": int(m_tvk.group(1)),
                                    "bia_idx": int(m_tvk.group(2)),
                                    "expire_ts": int(m_tvk.group(3)),
                                    "elem_id": int(m_tvk.group(4)),
                                    "qtype": int(m_tvk.group(5)),
                                    "opts": [int(m_tvk.group(6)), int(m_tvk.group(7)), int(m_tvk.group(8))],
                                    "raw_k": m_tvk.group(0),
                                }
                        fish_5e = self._parse_fishing_state_0x5e(sub)
                        if fish_5e is not None:
                            result["fishing_events"].append(fish_5e)
                            if result.get("fishing_event") is None:
                                result["fishing_event"] = fish_5e
                        wp_pos = sub_txt_5e.find("Weapon=")
                        if wp_pos >= 0:
                            gmap: Dict[str, str] = {}
                            for seg in sub_txt_5e[wp_pos:].split(";"):
                                if "=" in seg:
                                    gk, gv = seg.split("=", 1)
                                    if gk and len(gk) <= 20:
                                        gmap[gk] = gv
                            if gmap:
                                result["gear_snapshot"] = gmap
                elif sop == 0x68 and len(sub) >= 12:
                    pstate = self._parse_party_state_0x68(sub)
                    if pstate is not None:
                        result["party_state"] = pstate
                        my_pid = self.my_player_ids.get(slot_key, -1)
                        if my_pid > 0:
                            for m in pstate["members"]:
                                if m["pid"] == my_pid:
                                    changed = False
                                    if 1 <= m["channel"] <= 65 and ch.channel != m["channel"]:
                                        ch.channel = m["channel"]
                                        changed = True
                                    if m["map_id"] >= 0 and ch.map_id != m["map_id"]:
                                        ch.map_id = m["map_id"]
                                        ch.map_name = MAP_ID_TO_NAME.get(m["map_id"], f"Map #{m['map_id']}")
                                        changed = True
                                    if changed:
                                        result["char_updated"] = True
                                    break
                elif sop == 0x62 and len(sub) >= 4:
                    if sub[2] == 0x02:
                        if sub[1] == 0x9A:
                            ev_f = {"type": "cast_ack", "ok": sub[3] == 0x01}
                            result["fishing_event"] = ev_f
                            result["fishing_events"].append(ev_f)
                        elif sub[1] == 0x9E:
                            ev_f = {"type": "challenge_done", "ok": sub[3] == 0x01}
                            result["fishing_event"] = ev_f
                            result["fishing_events"].append(ev_f)
                    elif sub[1] == 0xBD and sub[2] == 0x05 and sub[3] == 0x01:
                        result["than_thuc_ack"] = True
                    elif sub[2] == 0x01 and sub[1] == 0x96:
                        result["alchemy_start_ack"] = sub[3] == 0x01
                    elif sub[2] == 0x01 and sub[1] == 0x97:
                        result["alchemy_collect_ack"] = sub[3] == 0x01
                    elif sub[2] == 0x01 and sub[1] == 0xDA:
                        result["stall_buy_ack"] = sub[3] == 0x01
                    elif sub[1] == 0x82 and sub[2] == 0x06:
                        result["beast_capture_ack"] = sub[3] == 0x01
                    elif sub[1] == 0x89 and sub[2] == 0x04:
                        result["reforge_ack"] = sub[3] == 0x01
                elif sop == 0x5F and len(sub) >= 12:
                    wk_info = self._detect_weapon_kind_0x5f(sub)
                    if wk_info is not None:
                        result["weapon_kind"] = wk_info
                elif sop == 0x66 and len(sub) >= 6:
                    self._parse_social_prompt_0x66(sub, result)
                elif sop == 0x51 or (sop == 0x5D and len(sub) >= 2 and sub[1] == 0x01):
                    text_subs.append(sub)
                    if sop == 0x51:
                        txt_51_ch = sub.decode("utf-8", errors="ignore")
                        if "thành khư hồn" in txt_51_ch.lower():
                            result["tien_khu_death"] = True
                        self._check_toast_51_flags(txt_51_ch, result)
                        m_ch51 = re.search(r"(?:sang|vào|đổi)\s+[Kk]hu\s+(\d{1,2})\b", txt_51_ch)
                        if m_ch51:
                            new_ch51 = int(m_ch51.group(1))
                            if 1 <= new_ch51 <= 65 and ch.channel != new_ch51:
                                ch.channel = new_ch51
                                result["char_updated"] = True
                        if result.get("thien_duyen") is not None:
                            ch.thien_duyen = int(result["thien_duyen"])
                            result["char_updated"] = True
            if beast_confirmed_b5:
                _BEAST_TIER_NAMES = {0: "Phàm", 1: "Linh", 2: "Huyền", 3: "Địa", 4: "Thiên", 5: "Thần"}
                for b_eid, (sp_b, tier_b) in beast_confirmed_b5.items():
                    b_info = dict(beast_candidates_49.get(b_eid) or {"eid": b_eid, "name": f"Linh Thú #{b_eid}", "x": 0, "y": 0})
                    b_info["species"] = sp_b
                    b_info["tier"] = tier_b
                    b_info["tier_name"] = _BEAST_TIER_NAMES.get(tier_b, f"Bậc {tier_b}" if tier_b >= 0 else "")
                    result["wild_beasts"].append(b_info)

        if opcode == 0xDE:
            # 3a. Đọc số Khu hiện tại của nhân vật (pattern 28 3c 00 00 00 00 ... 00 00 01 <digits>)
            pos_khu = raw.find(b"\x28\x3c\x00\x00\x00\x00")
            if pos_khu != -1:
                sub = raw[pos_khu : pos_khu + 24]
                idx01 = sub.find(b"\x00\x00\x01")
                if idx01 != -1:
                    digits = "".join(
                        chr(b) for b in sub[idx01 + 3 : idx01 + 6] if 48 <= b <= 57
                    )
                    if digits.isdigit():
                        new_ch = int(digits)
                        if 1 <= new_ch <= 65 and ch.channel != new_ch:
                            ch.channel = new_ch
                            ch.last_updated = datetime.now().strftime("%H:%M:%S")
                            result["char_updated"] = True

            # 3b. Chuỗi đồng bộ nhân vật dạng "slot|Name|...|tier|..." & tự học tên Map
            if len(raw) > 400:
                full_text = raw.decode("utf-8", errors="ignore")
                if "|" in full_text:
                    self._try_parse_character_blob(ch, full_text, result)
                pm = _RE_PORTAL_MAP.search(full_text)
                if pm and ch.map_id >= 0:
                    learned_map = learn_map_name(ch.map_id, pm.group(1))
                    if learned_map and ch.map_name != learned_map:
                        ch.map_name = learned_map
                        result["char_updated"] = True

        # 4. Chỉ giải mã text/regex khi thực sự có sub-packet chứa thông báo hệ thống (0x51, 0x5d kênh 0x01)
        if len(raw) >= 16 and opcode not in (0x46, 0x4B, 0x4C, 0x4D, 0x52, 0x61):
            scan_text = ""
            if opcode == 0xDE:
                if text_subs:
                    scan_text = b"\n".join(text_subs).decode("utf-8", errors="ignore")
            elif not (opcode == 0x5D and len(raw) >= 2 and raw[1] != 0x01):
                if opcode in (0x51, 0x5D):
                    scan_text = raw.decode("utf-8", errors="ignore")

            if scan_text:
                if "notices." in scan_text:
                    boss_events.extend(self._detect_notice_key_events(scan_text))

                self._check_toast_51_flags(scan_text, result)

                lower_text = scan_text.lower()
                if any(kw in lower_text for kw in ("yêu vương", "tuần sơn")):
                    strings = extract_utf8_strings(raw)
                    boss_events.extend(self._detect_boss_events(strings, scan_text))

        if boss_events:
            dedup = {}
            for ev in boss_events:
                dedup[ev.event_key] = ev
            result["boss_events"] = list(dedup.values())

        return result

