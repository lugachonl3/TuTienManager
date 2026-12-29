"""Map Events (Uyên Khích, Liệt Phùng, Nguyên Khí, Lôi Vân, Quy Khư, Đoạt Xá, Bia, Linh Thú, Rương Uyên) mixin (Giai Đoạn 3B)."""
from __future__ import annotations
from diag_logger import diag_log, log_suppressed

import json
import math
import os
import random
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from PySide6.QtCore import QTimer

from boss_catalog import MAP_ID_TO_NAME
from packet_decoder import _ITEM_ID_TO_NAME, encode_zigzag_varint


class EventsMixin:
    def handle_linh_thu_xuat_the(self, events: Dict[int, dict]) -> None:
        """Cập nhật sự kiện Linh Thú Xuất Thế (RECV 0x7b etype=0x0f) theo map_id (tách riêng khỏi Khai Khẩu)."""
        now = time.monotonic()
        self._linh_thu_events = {
            int(mid): (now + 20.0, dict(info))
            for mid, info in (events or {}).items()
        }


    def handle_wild_beasts(self, slot_key: str, beasts: List[dict]) -> None:
        """Ghi nhận Linh Thú hoang dã bắt được từ RECV 0x49 + 0xb5 (eid >= 900000)."""
        if not beasts:
            return
        now = time.monotonic()
        bl = self._beast_blacklist.get(slot_key) or {}
        wb_map = self._wild_beasts.setdefault(slot_key, {})
        for b in beasts:
            eid = int(b.get("eid", 0) or 0)
            if eid <= 0 or now < bl.get(eid, 0.0):
                continue
            prev_b = wb_map.get(eid)
            new_x = float(b.get("x", 0.0))
            new_y = float(b.get("y", 0.0))
            if new_x == 0.0 and new_y == 0.0 and prev_b is not None:
                new_x, new_y = float(prev_b.get("x", 0.0)), float(prev_b.get("y", 0.0))
            new_tier = int(b.get("tier", -1) if b.get("tier") is not None else -1)
            if new_tier < 0 and prev_b is not None:
                new_tier = int(prev_b.get("tier", -1))
            new_tnm = str(b.get("tier_name") or (prev_b.get("tier_name", "") if prev_b else ""))
            new_nm = str(b.get("name") or "")
            if (not new_nm or new_nm.startswith("Linh Thú #")) and prev_b and prev_b.get("name"):
                new_nm = str(prev_b["name"])
            new_hp = int(b.get("hp", 0) or 0)
            new_mhp = int(b.get("max_hp", 0) or 0)
            if new_mhp <= 0 and prev_b is not None:
                new_hp = int(prev_b.get("hp", 0) or 0)
                new_mhp = int(prev_b.get("max_hp", 0) or 0)
            wb_map[eid] = {
                "eid": eid,
                "name": new_nm or f"Linh Thú #{eid}",
                "x": new_x,
                "y": new_y,
                "hp": new_hp,
                "max_hp": new_mhp,
                "tier": new_tier,
                "tier_name": new_tnm,
                "ts": now,
            }
            # Ghi nhớ lâu dài (5 phút) mọi Linh Thú hoang dưới bậc tối thiểu để Farm Quái / Chạy Bãi KHÔNG BAO GIỜ dí đánh
            # ngay cả sau khi wb_map hết hạn 6.5s (do gói 0xB5 chỉ gửi 1 lần khi thú xuất hiện)!
            min_btier_h = int(self.cfg.get("beast_min_tier", 0) or 0)
            if min_btier_h > 0 and new_tier >= 0 and new_tier < min_btier_h:
                if not hasattr(self, "_ignored_beast_eids"):
                    self._ignored_beast_eids: Dict[str, Dict[int, float]] = {}
                self._ignored_beast_eids.setdefault(slot_key, {})[eid] = now + 300.0


    def handle_beast_capture_ack(self, slot_key: str, ok: bool) -> None:
        """Xử lý ACK RECV 0x62 82 06 <00|01> sau khi gửi lệnh Khế Ước Linh Thú."""
        from feature_verifier import get_verifier
        eid = self._beast_active_eid.get(slot_key, 0)
        if eid <= 0:
            return
        if ok:
            self._beast_ack_fails.pop((slot_key, eid), None)
            get_verifier().step("BEAST_CAPTURE", f"{slot_key}:{eid}", "ACK_OK")
        else:
            fails = self._beast_ack_fails.get((slot_key, eid), 0) + 1
            self._beast_ack_fails[(slot_key, eid)] = fails
            get_verifier().finish("BEAST_CAPTURE", f"{slot_key}:{eid}", "FAIL", f"ACK=False lần {fails} (ngoài tầm / không thể khế ước)")
            if fails >= 3:
                # Thực thể không thể khế ước (đã có chủ / sai cảnh giới / vật thể ảo) -> đưa vào blacklist 180s tránh spam!
                self._beast_ack_fails.pop((slot_key, eid), None)
                self._wild_beasts.get(slot_key, {}).pop(eid, None)
                self._beast_blacklist.setdefault(slot_key, {})[eid] = time.monotonic() + 180.0


    def _pick_beast_talisman_id(self, slot_key: str, now: float, beast_tier: int = -1) -> Optional[Tuple[int, str]]:
        """Chọn Phù Khế Ước theo tùy chọn người dùng (Thượng->Hạ / Hạ->Thượng / Thông minh theo phẩm chất thú), đọc chuẩn từ Túi Chuyên Dụng & Túi đồ."""
        mode = str(self.cfg.get("beast_talisman_mode", "high_first") or "high_first")
        if mode == "low_first":
            tiers = ((8400, "Hạ"), (8401, "Trung"), (8402, "Thượng"))
        elif mode == "smart":
            if int(beast_tier) >= 5:
                tiers = ((8402, "Thượng"), (8401, "Trung"), (8400, "Hạ"))
            else:
                tiers = ((8401, "Trung"), (8400, "Hạ"), (8402, "Thượng"))
        else:
            tiers = ((8402, "Thượng"), (8401, "Trung"), (8400, "Hạ"))
        empty_map = self._beast_empty_talisman.get(slot_key) or {}
        ch = self._slot_char.get(slot_key)
        spec_inv = getattr(ch, "specialty_inventory", None) if ch is not None else None
        main_inv = getattr(ch, "inventory", None) if ch is not None else None
        has_bag_data = (isinstance(spec_inv, list) and len(spec_inv) > 0) or (
            isinstance(main_inv, list) and len(main_inv) > 0
        )
        if has_bag_data:
            counts: Dict[int, int] = {8402: 0, 8401: 0, 8400: 0}
            for bag in (spec_inv, main_inv):
                if isinstance(bag, list):
                    for it in bag:
                        if isinstance(it, dict):
                            iid = int(it.get("item_id", 0) or 0)
                            if iid in counts:
                                counts[iid] += int(it.get("qty", 0) or 0)
            for tid, tname in tiers:
                if counts[tid] > 0 and now >= float(empty_map.get(tid, 0.0)):
                    return (tid, tname)
            # Túi đã đồng bộ và cả 3 loại đều = 0 (hoặc bị server báo hết)
            return None
        # Nếu túi chưa kịp đồng bộ (vừa đăng nhập) -> fallback Thượng -> Trung -> Hạ chưa bị server báo hết
        for tid, tname in tiers:
            if now >= float(empty_map.get(tid, 0.0)):
                return (tid, tname)
        return None


    def handle_beast_capture_msg(self, slot_key: str, msg_info: dict) -> None:
        """Xử lý kết quả Khế Ước Linh Thú từ RECV 0x51: chỉ dừng bắt khi hết phù khế ước hoặc túi thú đầy."""
        from feature_verifier import get_verifier
        kind = str(msg_info.get("kind") or "")
        txt = str(msg_info.get("text") or "")
        now = time.monotonic()
        eid = self._beast_active_eid.get(slot_key, 0)
        parsed = self._parse_slot_key(slot_key)
        sl = self._get_slot_widget(parsed[0], parsed[1]) if parsed is not None else None
        sname = sl.display_name if sl is not None else slot_key

        if kind == "ok":
            idx_ok = txt.find("Khế ước thành công")
            if idx_ok > 0:
                txt = txt[idx_ok:]
            if eid > 0:
                self._wild_beasts.get(slot_key, {}).pop(eid, None)
                self._beast_blacklist.setdefault(slot_key, {})[eid] = now + 60.0
                get_verifier().finish("BEAST_CAPTURE", f"{slot_key}:{eid}", "PASS", txt, slot_name=sname)
            self._log_activity(sname, f"🐾 Khế ước Linh Thú thành công: {txt}")
        elif kind == "max_attempts":
            # Patch 26/12/2026: hụt 2 lần với con thú này -> không khế ước được nữa -> bỏ qua 10 phút
            if eid > 0:
                self._wild_beasts.get(slot_key, {}).pop(eid, None)
                self._beast_blacklist.setdefault(slot_key, {})[eid] = now + 600.0
                get_verifier().finish("BEAST_CAPTURE", f"{slot_key}:{eid}", "FAIL", txt, slot_name=sname)
            self._log_activity(sname, f"🐾 Hết lượt bắt thú này (2/2) -> bỏ qua: {txt}")
        elif kind == "hp_above_25":
            # Patch 26/12/2026: thú hồi lên >25% HP -> đứt khế ước (không mất phù), KHÔNG blacklist, đợi đánh tụt <=25% sẽ tự ném lại!
            self._beast_last_throw_ts[slot_key] = now
            self._log_activity(sname, f"🐾 {txt} (đợi đánh tụt ≤ 25% HP sẽ tự ném lại)")
        elif kind == "gone":
            if eid > 0:
                self._wild_beasts.get(slot_key, {}).pop(eid, None)
                self._beast_blacklist.setdefault(slot_key, {})[eid] = now + 60.0
                get_verifier().finish("BEAST_CAPTURE", f"{slot_key}:{eid}", "FAIL", txt, slot_name=sname)
            self._log_activity(sname, f"🐾 {txt}")
        elif kind in ("no_talisman", "bag_full", "daily_limit"):
            if kind == "no_talisman":
                last_tid = int(self._beast_last_talisman.get(slot_key, 8400) or 8400)
                self._beast_empty_talisman.setdefault(slot_key, {})[last_tid] = now + 120.0
                nxt_tal = self._pick_beast_talisman_id(slot_key, now)
                if nxt_tal is not None:
                    # Vẫn còn loại phù khác (Thượng -> Trung -> Hạ) -> chuyển sang ném ngay loại kế tiếp!
                    self._beast_last_throw_ts[slot_key] = 0.0
                    self._log_activity(sname, f"🐾 Hết phù #{last_tid} -> tự chuyển sang Phù Khế Ước {nxt_tal[1]} (#{nxt_tal[0]})!")
                    return
                reason = "Đã hết cả 3 loại Phù Khế Ước (Thượng/Trung/Hạ)"
                pause_sec = 300.0
            elif kind == "daily_limit":
                reason = "Đã đủ 3 linh thú hôm nay"
                pause_sec = 3600.0
            else:
                reason = "Túi Linh Thú đã đầy"
                pause_sec = 300.0
            self._beast_paused_until[slot_key] = (now + pause_sec, reason)
            self._wild_beasts.pop(slot_key, None)
            if eid > 0:
                get_verifier().finish("BEAST_CAPTURE", f"{slot_key}:{eid}", "FAIL", f"{reason}: {txt}", slot_name=sname)
            self._log_activity(sname, f"⚠ Tạm dừng tự bắt thú ({reason}): {txt}")
            self.context.show_toast(
                f"🐾 Dừng tự bắt thú · {sname}",
                f"{reason}\n{txt}",
                accent_color="#d29922",
                timeout_ms=7000,
            )


    def handle_uyen_map_chests(self, slot_key: str, data: dict) -> None:
        """Ghi nhận bitmask Rương Uyên trong map Bích Diễm Uyên từ RECV 0xc4 (avail_mask, opened_mask)."""
        ch = self._slot_char.get(slot_key)
        if ch is None or int(ch.map_id) != 80:
            return
        avail = int(data.get("avail_mask", 0) or 0)
        opened = int(data.get("opened_mask", 0) or 0)
        self._uyen_map_chest_mask[(slot_key, 80)] = (avail, opened, time.monotonic())


    @staticmethod
    def _uyen_chests_file_path() -> str:
        return os.path.join("memory", "uyen_map_chests.json")


    def _load_uyen_map_chests(self) -> Dict[int, Dict[int, Tuple[float, float]]]:
        """Nạp tọa độ cố định các Rương Uyên đã học (lưu bền vững qua memory/uyen_map_chests.json)."""
        data: Dict[int, Dict[int, Tuple[float, float]]] = {
            80: {802: (480.0, 2400.0), 803: (2848.0, 3062.0)},
        }
        path = self._uyen_chests_file_path()
        try:
            if os.path.exists(path):
                raw = json.load(open(path, encoding="utf-8"))
                if isinstance(raw, dict):
                    for mid_s, cmap in raw.items():
                        mid = int(mid_s)
                        if isinstance(cmap, dict):
                            dest = data.setdefault(mid, {})
                            for eid_s, xy in cmap.items():
                                if isinstance(xy, (list, tuple)) and len(xy) >= 2:
                                    dest[int(eid_s)] = (float(xy[0]), float(xy[1]))
        except Exception as _exc:
            log_suppressed('events._load_uyen_map_chests', _exc)
        return data


    def _save_uyen_map_chests(self) -> None:
        """Lưu bền vững tọa độ Rương Uyên đã học xuống memory/uyen_map_chests.json."""
        path = self._uyen_chests_file_path()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            out = {
                str(mid): {str(eid): [round(xy[0], 1), round(xy[1], 1)] for eid, xy in cmap.items()}
                for mid, cmap in self._uyen_map_chest_coords.items()
            }
            with open(path, "w", encoding="utf-8") as f:
                json.dump(out, f, ensure_ascii=False, indent=2)
        except Exception as _exc:
            log_suppressed('events._save_uyen_map_chests', _exc)


    def handle_uyen_map_chest_interrupt(self, slot_key: str, reason: str) -> None:
        """Ghi nhận RECV 0x51 'Bị đánh trúng / Di chuyển / Lại gần Rương Uyên hơn để mở'."""
        now = time.monotonic()
        r = str(reason or "interrupted")
        self._uyen_map_chest_last_interrupt[slot_key] = (r, now)
        if r == "gone":
            op = self._uyen_map_chest_opening.pop(slot_key, None)
            if op is not None and (now - float(op[1])) <= 3.0:
                ce = int(op[0])
                self._uyen_map_chest_walk_start.pop((slot_key, ce), None)
                self._uyen_map_chest_too_far.pop((slot_key, ce), None)
                self._uyen_map_chest_skip_until[(slot_key, ce)] = now + 90.0
            return
        if r == "too_far":
            op = self._uyen_map_chest_opening.get(slot_key)
            if op is not None and (now - float(op[1])) <= 3.0:
                ce = int(op[0])
                key_tf = (slot_key, ce)
                cnt = self._uyen_map_chest_too_far.get(key_tf, 0) + 1
                self._uyen_map_chest_too_far[key_tf] = cnt
                if cnt >= 3:
                    # Đứng sát tọa độ đã lưu mà server vẫn báo 'Lại gần hơn' 3 lần -> tạm bỏ qua rương 45s & khôi phục Tự đánh!
                    self._uyen_map_chest_too_far.pop(key_tf, None)
                    self._uyen_map_chest_opening.pop(slot_key, None)
                    self._uyen_map_chest_walk_start.pop(key_tf, None)
                    self._uyen_map_chest_skip_until[key_tf] = now + 45.0
                    self._restore_uyen_paused_auto_combat(slot_key)
                    parsed = self._parse_slot_key(slot_key)
                    sl = self._get_slot_widget(parsed[0], parsed[1]) if parsed is not None else None
                    sname = sl.display_name if sl is not None else slot_key
                    self._log_activity(sname, f"🎁 Rương Uyên #{ce} lệch tầm mở (3 lần) -> tạm bỏ qua 45s & bật lại Tự đánh!")


    def _pause_uyen_auto_combat(self, slot_key: str, hold_sec: float = 3.8) -> None:
        """TUYỆT ĐỐI KHÔNG tự tắt Auto Đánh Quái của game (theo yêu cầu người dùng v6.72)."""
        return


    def _restore_uyen_paused_auto_combat(self, slot_key: str) -> None:
        """Không còn tự tắt Auto Đánh Quái của game nên chỉ dọn cờ nội bộ nếu còn sót."""
        self._uyen_map_paused_ac.pop(slot_key, None)


    def _record_than_thuc_zone(self, map_id: int, channel: int, x: float, y: float, ttl_sec: float = 210.0) -> None:
        """Ghi nhận 1 vòng tròn đã quét Thần Thức Tảo tại (x, y) trên (map_id, channel), chia sẻ chung mọi acc cùng kênh."""
        if map_id < 0 or (x == 0.0 and y == 0.0):
            return
        now = time.monotonic()
        key = (int(map_id), int(channel or 0))
        zones = [z for z in self._than_thuc_scanned_zones.get(key, []) if now < z[2]]
        exp = now + max(5.0, float(ttl_sec))
        # Gộp nếu rất gần tâm vừa đặt trước (< 45px) để tránh phình danh sách
        updated = False
        for i, (zx, zy, zexp) in enumerate(zones):
            if math.hypot(zx - x, zy - y) <= 45.0:
                zones[i] = (float(x), float(y), max(zexp, exp))
                updated = True
                break
        if not updated:
            zones.append((float(x), float(y), exp))
        if len(zones) > 48:
            zones = zones[-48:]
        self._than_thuc_scanned_zones[key] = zones


    def _is_than_thuc_zone_scanned(
        self,
        map_id: int,
        channel: int,
        x: float,
        y: float,
        spacing_px: float = 420.0,
    ) -> bool:
        """Kiểm tra vị trí (x, y) có nằm trong vùng đã quét Thần Thức Tảo (còn hạn) trên cùng (map_id, channel) không."""
        if map_id < 0 or (x == 0.0 and y == 0.0):
            return False
        now = time.monotonic()
        key = (int(map_id), int(channel or 0))
        zones = self._than_thuc_scanned_zones.get(key)
        if not zones:
            return False
        alive = [z for z in zones if now < z[2]]
        if len(alive) != len(zones):
            if alive:
                self._than_thuc_scanned_zones[key] = alive
            else:
                self._than_thuc_scanned_zones.pop(key, None)
        return any(math.hypot(zx - x, zy - y) <= spacing_px for zx, zy, _ in alive)


    def handle_than_thuc_feedback(
        self,
        group_idx: int,
        slot_idx: int,
        slot_key: str,
        ok: bool = False,
        sent: bool = False,
        cd_sec: Optional[int] = None,
    ) -> None:
        """Đồng bộ chính xác thời gian hồi chiêu Thần Thức Tảo (30s) từ phản hồi server (RECV 0x62 bd 05 01 & 0x51)."""
        now = time.monotonic()
        if cd_sec is not None:
            # Server báo 'Thần Thức Tảo hồi còn X giây.' -> hẹn bắn lại đúng lúc hết CD (+1.5s đệm an toàn)!
            self._than_thuc_last_ts[slot_key] = now + max(1.5, float(cd_sec)) + 1.5
        elif ok:
            # Server xác nhận RECV 0x62 bd 05 01 -> ĐÃ QUÉT THÀNH CÔNG, khóa 31.8s CD & lưu vùng đã quét 210s (3.5 phút)!
            self._than_thuc_last_ts[slot_key] = now + 31.8
            slot = self._get_slot_widget(group_idx, slot_idx)
            ch = self._slot_char.get(slot_key)
            pos = self._slot_pos.get(slot_key)
            if ch is not None and ch.map_id >= 0 and pos is not None:
                px = float(pos[0])
                py = float(pos[1])
                self._record_than_thuc_zone(ch.map_id, ch.channel, px, py, ttl_sec=210.0)
            if slot is not None and bool(self._slot_cfg(slot_key).get("auto_than_thuc", False)):
                m_nm = ch.map_name if ch is not None else ""
                self._log_activity(slot.display_name, f"👁 Đã quét Thần Thức Tảo thành công ({m_nm}) · hồi 30s!")
        elif sent:
            # Người chơi tự bấm tay hoặc tool vừa gửi -> giữ nhịp chờ phản hồi 3.5s tránh bắn đè
            if self._than_thuc_last_ts.get(slot_key, 0.0) < now + 3.5:
                self._than_thuc_last_ts[slot_key] = now + 3.5


    def handle_loi_van_clouds(self, clouds: Dict[int, dict]) -> None:
        """Cập nhật danh sách vòng mây Lôi Vân Tụ Đỉnh đang hoạt động theo map_id từ RECV 0x7b (type=0x09)."""
        now = time.monotonic()
        self._loi_van_clouds = {
            int(mid): (now + 45.0, info)
            for mid, info in clouds.items()
        }


    def handle_nguyen_khi_clouds(self, slot_key: str, clouds: Dict[int, dict]) -> None:
        """Cập nhật vòng mây di chuyển của sự kiện Nguyên Khí Triều theo (slot_key, map_id) từ RECV 0x7b (type=0x0d)."""
        now = time.monotonic()
        active_mids = {int(mid) for mid in (clouds or {}).keys()}
        for k in [k for k in list(self._nk_clouds.keys()) if k[0] == slot_key and k[1] not in active_mids]:
            self._nk_clouds.pop(k, None)
        for mid, info in (clouds or {}).items():
            self._nk_clouds[(slot_key, int(mid))] = (now + 35.0, dict(info))


    def handle_loi_van_bolts(self, slot_key: str, bolts: List[dict]) -> None:
        """Nhận tia sét cảnh báo (mode=4) / đã giáng (mode=5) của Lôi Vân Tụ Đỉnh từ RECV 0x61.01 (độc lập theo ☁ Sự kiện)."""
        if not bool(self._slot_cfg(slot_key).get("auto_event", False)):
            self._loi_van_bolts.pop(slot_key, None)
            return
        ch = self._slot_char.get(slot_key)
        now = time.monotonic()
        # Chỉ nhận & xử lý sét khi nhân vật đang đứng đúng trên map có sự kiện Lôi Vân Tụ Đỉnh
        if ch is None or ch.map_id < 0:
            self._loi_van_bolts.pop(slot_key, None)
            return
        cloud_entry = self._loi_van_clouds.get(ch.map_id)
        if cloud_entry is None or now >= cloud_entry[0]:
            self._loi_van_bolts.pop(slot_key, None)
            return

        lst = [(exp, b) for exp, b in self._loi_van_bolts.get(slot_key, []) if now < exp]
        for b in bolts:
            mode = int(b.get("mode", 0))
            if mode == 4:
                dur = float(b.get("dur", 0.0))
                if dur >= 0.25:
                    lst.append((now + dur + 0.12, b))
            elif mode == 5:
                # Sét vừa đánh xuống -> gỡ ngay cảnh báo cũ tương ứng (cùng target_pid gần nhất) để ngừng né dư
                tpid = int(b.get("target_pid", -1))
                bx, by = float(b.get("x", 0.0)), float(b.get("y", 0.0))
                best_idx = -1
                best_d = 140.0
                for idx_b, (_, old_b) in enumerate(lst):
                    if int(old_b.get("target_pid", -2)) == tpid:
                        d_old = math.hypot(float(old_b["x"]) - bx, float(old_b["y"]) - by)
                        if d_old < best_d:
                            best_d = d_old
                            best_idx = idx_b
                if best_idx >= 0:
                    lst.pop(best_idx)
        if lst:
            self._loi_van_bolts[slot_key] = lst[-24:]
        else:
            self._loi_van_bolts.pop(slot_key, None)


    @staticmethod
    def _bia_history_file_path() -> str:
        return os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            "memory",
            "bia_history.json",
        )


    def _load_bia_history(self) -> None:
        """Nạp lịch sử Bia Truyền Thừa theo ngày từ memory/bia_history.json để không quên lượt sau khi khởi động lại."""
        try:
            import datetime as _dt
            today = _dt.date.today().isoformat()
            p = self._bia_history_file_path()
            if not os.path.exists(p):
                self._bia_history_data = {today: {}}
                return
            with open(p, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if not isinstance(raw, dict):
                raw = {}
            keep_days = sorted(raw.keys())[-7:]
            self._bia_history_data = {d: raw[d] for d in keep_days if isinstance(raw.get(d), dict)}
            day_map = self._bia_history_data.setdefault(today, {})
            for sk, rec in day_map.items():
                if not isinstance(rec, dict):
                    continue
                sset: Set[Tuple[int, int, int]] = set()
                for k_str in rec.get("solved_keys", []):
                    pts = str(k_str).split(":")
                    if len(pts) == 3 and all(x.lstrip("-").isdigit() for x in pts):
                        sset.add((int(pts[0]), int(pts[1]), int(pts[2])))
                if sset:
                    self._bia_solved_eids[sk] = sset
        except Exception:
            self._bia_history_data = {}


    def _save_bia_history(self) -> None:
        try:
            p = self._bia_history_file_path()
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                json.dump(self._bia_history_data, f, ensure_ascii=False, indent=2)
        except Exception as _exc:
            log_suppressed('events._save_bia_history', _exc)


    def _mark_bia_solved(self, slot_key: str, map_id: int, channel: int, eid: int, rem_sec: int = 0) -> None:
        import datetime as _dt
        today = _dt.date.today().isoformat()
        skey = (int(map_id), int(channel), int(eid))
        self._bia_solved_eids.setdefault(slot_key, set()).add(skey)
        if rem_sec > 0:
            self._bia_solved_rem[(slot_key, skey[0], skey[1], skey[2])] = int(rem_sec)
        day_map = self._bia_history_data.setdefault(today, {})
        rec = day_map.setdefault(slot_key, {"solved_keys": [], "daily_ok": 0, "ngoc_gian": 0})
        k_str = f"{skey[0]}:{skey[1]}:{skey[2]}"
        if k_str not in rec.setdefault("solved_keys", []):
            rec["solved_keys"].append(k_str)
            self._save_bia_history()


    def handle_bia_result_msgs(
        self,
        group_idx: int,
        slot_idx: int,
        slot_key: str,
        msgs: List[dict],
        daily_counters: Optional[dict] = None,
    ) -> None:
        """Nhận xác nhận thưởng/thất bại thật từ RECV 0x51 ('Ngộ đạo thành! Truyền thừa: ...') & lưu lượt theo ngày."""
        import datetime as _dt
        from feature_verifier import get_verifier

        sl = self._get_slot_widget(group_idx, slot_idx)
        sname = sl.display_name if sl is not None else slot_key
        today = _dt.date.today().isoformat()
        day_map = self._bia_history_data.setdefault(today, {})
        rec = day_map.setdefault(slot_key, {"solved_keys": [], "daily_ok": 0, "ngoc_gian": 0})
        if daily_counters and isinstance(daily_counters.get("counts"), list):
            rec["server_c"] = daily_counters
            if len(daily_counters["counts"]) > 2:
                srv_bia = int(daily_counters["counts"][2] or 0)
                if srv_bia > int(rec.get("daily_ok", 0) or 0):
                    rec["daily_ok"] = srv_bia
            self._save_bia_history()

        sub_info = self._bia_active_submit.pop(slot_key, None)
        for m in msgs:
            ok = bool(m.get("ok", False))
            txt = str(m.get("text", "")).strip()
            if not txt:
                continue
            if ok:
                srv_cnt = (
                    int(daily_counters["counts"][2])
                    if (daily_counters and isinstance(daily_counters.get("counts"), list) and len(daily_counters["counts"]) > 2)
                    else 0
                )
                rec["daily_ok"] = max(int(rec.get("daily_ok", 0) or 0) + 1, srv_cnt)
                m_ng = re.search(r"\+(\d+)\s+Truyền Thừa Ngọc Giản", txt, re.IGNORECASE)
                if m_ng:
                    rec["ngoc_gian"] = int(rec.get("ngoc_gian", 0) or 0) + int(m_ng.group(1))
                if sub_info is not None:
                    s_mid, s_ch, s_eid, _ = sub_info
                    self._mark_bia_solved(slot_key, s_mid, s_ch, s_eid)
                    get_verifier().finish("TRUYEN_THUA_BIA", f"{slot_key}:{s_eid}", "PASS", txt, slot_name=sname)
                self._save_bia_history()
                self._log_activity(
                    sname,
                    f"🗿 ✅ [Lượt #{rec['daily_ok']} hôm nay · Ngọc Giản +{rec['ngoc_gian']}] {txt}",
                )
            else:
                if sub_info is not None:
                    _, _, s_eid, _ = sub_info
                    get_verifier().finish("TRUYEN_THUA_BIA", f"{slot_key}:{s_eid}", "FAIL", txt, slot_name=sname)
                self._log_activity(sname, f"🗿 ⚠ {txt}")
        self._update_slot_bia_badge(slot_key)


    def _update_slot_bia_badge(self, slot_key: str, s_idx_hint: Optional[int] = None) -> None:
        """Cập nhật nhãn '🗿 Bia: X · Map: Y' trên thẻ nhân vật (lấy chuẩn c[2] từ server + số bia map hiện tại)."""
        import datetime as _dt

        parsed = self._parse_slot_key(slot_key)
        if parsed is None:
            return
        g_idx, s_idx = parsed
        cur_g = self.context._get_current_group_index()
        if g_idx != cur_g:
            return
        idx_use = s_idx_hint if s_idx_hint is not None else s_idx
        if not (0 <= idx_use < len(self._slot_rows)):
            return
        lbl = self._slot_rows[idx_use].get("lbl_bia")
        if lbl is None:
            return

        today = _dt.date.today().isoformat()
        rec = self._bia_history_data.get(today, {}).get(slot_key) or {}
        srv_c = rec.get("server_c") if isinstance(rec, dict) else None
        srv_bia = (
            int(srv_c["counts"][2])
            if (isinstance(srv_c, dict) and isinstance(srv_c.get("counts"), list) and len(srv_c["counts"]) > 2)
            else -1
        )
        local_ok = int(rec.get("daily_ok", 0) or 0) if isinstance(rec, dict) else 0
        daily_cnt = max(srv_bia, local_ok) if srv_bia >= 0 else local_ok

        # Đếm số Bia đang còn sống trên map/kênh hiện tại của nhân vật
        now = time.monotonic()
        ch = self._slot_char.get(slot_key)
        map_total = 0
        map_open = 0
        if ch is not None and ch.map_id >= 0:
            be = self._bia_by_map.get(int(ch.map_id))
            if be is not None and now < be[0]:
                for b in be[1]:
                    b_ch = int(b.get("channel", 0) or 0)
                    if b_ch > 0 and ch.channel > 0 and b_ch != ch.channel:
                        continue
                    map_total += 1
                    if int(b.get("state", 0) or 0) != 4 and int(b.get("done_cnt", 0) or 0) < 5:
                        map_open += 1

        parts: List[str] = []
        if srv_bia >= 0 or daily_cnt > 0:
            parts.append(f"Bia: {daily_cnt}")
        if map_total > 0:
            parts.append(f"Map: {map_open}/{map_total}" if map_open != map_total else f"Map: {map_total}")
        lbl.setText(("🗿 " + " · ".join(parts)) if parts else "")


    def handle_truyen_thua_bia(
        self,
        group_idx: int,
        slot_idx: int,
        slot_key: str,
        bia_by_map: Dict[int, List[dict]],
    ) -> None:
        """Nhận danh sách Bia Truyền Thừa từ RECV 0x7b (etype=0x0e): chia sẻ tọa độ khi lộ v=1 & tự giải Ngộ Đạo đúng luật 6s."""
        from feature_verifier import get_verifier

        now = time.monotonic()
        ch_src = self._slot_char.get(slot_key)
        src_ch_num = int(ch_src.channel) if (ch_src is not None and ch_src.channel > 0) else 0
        active_eids: Set[int] = set()
        for mid, blist in bia_by_map.items():
            hydrated: List[dict] = []
            for b in blist:
                bd = dict(b)
                eid = int(bd.get("eid", 0))
                active_eids.add(eid)
                b_ch_s = int(bd.get("channel", 0) or 0)
                if eid > 0:
                    seen_k = (int(mid), b_ch_s)
                    seen_set = self._bia_seen_eids.setdefault(seen_k, set())
                    if eid not in seen_set:
                        seen_set.add(eid)
                        # Có Bia mới vừa xuất hiện chưa lộ tọa độ -> xóa vùng đã quét trên (map, kênh) này để quét tìm ngay!
                        if not bool(bd.get("visible", False)):
                            self._than_thuc_scanned_zones.pop(seen_k, None)
                tx, ty = int(bd.get("tx", 0)), int(bd.get("ty", 0))
                if tx > 0 or ty > 0:
                    bd["src_slot"] = slot_key
                    if src_ch_num > 0 and ch_src is not None and int(ch_src.map_id) == int(mid):
                        bd["src_ch"] = src_ch_num
                    self._bia_known_pos[eid] = {
                        "map_id": int(mid),
                        "channel": int(bd.get("channel", 0)),
                        "src_slot": slot_key,
                        "src_ch": int(bd.get("src_ch", 0) or 0),
                        "tx": tx,
                        "ty": ty,
                        "ts": now,
                    }
                elif eid in self._bia_known_pos:
                    kp = self._bia_known_pos[eid]
                    if kp["map_id"] == int(mid) and now - kp["ts"] <= 600.0:
                        bd["tx"] = kp["tx"]
                        bd["ty"] = kp["ty"]
                        if int(bd.get("channel", 0)) <= 0 and kp["channel"] > 0:
                            bd["channel"] = kp["channel"]
                        if kp.get("src_slot"):
                            bd["src_slot"] = kp["src_slot"]
                        if int(kp.get("src_ch", 0) or 0) > 0:
                            bd["src_ch"] = int(kp["src_ch"])
                        bd["visible"] = True
                hydrated.append(bd)
            if hydrated:
                self._bia_by_map[int(mid)] = (now + 12.0, hydrated)
        for old_mid in [m for m, (exp, _) in self._bia_by_map.items() if now >= exp]:
            self._bia_by_map.pop(old_mid, None)
        self._update_slot_bia_badge(slot_key)
        for old_eid in [k for k, v in self._bia_known_pos.items() if k not in active_eids and now - v["ts"] > 45.0]:
            self._bia_known_pos.pop(old_eid, None)

        # Kiểm tra timeout xác nhận nộp bài (nếu quá 5.5s chưa thấy thưởng hoặc s=4 -> mở khóa cho thử lại)
        sub_chk = self._bia_active_submit.get(slot_key)
        if sub_chk is not None and (now - sub_chk[3]) > 5.5:
            self._bia_active_submit.pop(slot_key, None)

        # Tự động giải Ngộ Đạo khi '☁ Sự kiện' đang BẬT và server gửi đề bài q=... trong meta (s=1)
        if not self._slot_cfg(slot_key).get("auto_event", False):
            return
        ch = self._slot_char.get(slot_key)
        if ch is None or ch.map_id < 0:
            return
        cur_entry = self._bia_by_map.get(ch.map_id)
        if cur_entry is None:
            return
        for b in cur_entry[1]:
            eid = int(b.get("eid", 0))
            state = int(b.get("state", 0))
            b_ch = int(b.get("channel", 0) or ch.channel or 0)
            rem_s = int(b.get("rem_sec", 0) or 0)
            quiz = b.get("quiz") or []
            skey = (int(ch.map_id), b_ch, eid)
            # Nếu Bia trùng eid nhưng rem_sec nhảy tăng > 300s (Bia mới spawn trong ngày) -> gỡ khỏi danh sách đã giải!
            prev_rem = self._bia_solved_rem.get((slot_key, skey[0], skey[1], skey[2]))
            if state == 0 and prev_rem is not None and rem_s > prev_rem + 300:
                self._bia_solved_eids.get(slot_key, set()).discard(skey)
                self._bia_solved_rem.pop((slot_key, skey[0], skey[1], skey[2]), None)
            if state == 4:
                self._mark_bia_solved(slot_key, ch.map_id, b_ch, eid, rem_s)
                self._bia_quiz_pending.pop((slot_key, eid), None)
                self._bia_interact_tries.pop((slot_key, eid), None)
                self._bia_lock_until[slot_key] = min(self._bia_lock_until.get(slot_key, 0.0), now + 0.5)
                self._nk_chase_until[slot_key] = max(self._nk_chase_until.get(slot_key, 0.0), now + 25.0)
                if sub_chk is not None and sub_chk[2] == eid:
                    self._bia_active_submit.pop(slot_key, None)
                    sl_v = self._get_slot_widget(group_idx, slot_idx)
                    get_verifier().finish(
                        "TRUYEN_THUA_BIA",
                        f"{slot_key}:{eid}",
                        "PASS",
                        "Server xác nhận state=4",
                        slot_name=sl_v.display_name if sl_v else slot_key,
                    )
                continue
            if state == 1 and quiz:
                pkey = (slot_key, eid)
                if pkey in self._bia_quiz_pending and now < self._bia_quiz_pending[pkey]:
                    continue
                # Luật game: "nhớ N ký tự cổ hiện trong 6 giây, rồi chọn đúng thứ tự."
                # Chờ tối thiểu > 6.2s (hết 6s hiện ký tự) + 0.36..0.54s/ký tự cho tự nhiên như người chơi thật!
                quiz_copy = [int(x) for x in quiz]
                t_meta_rem = 35.0
                m_tm = re.search(r"(?:^|;)t=(\d+)", str(b.get("meta", "")))
                if m_tm:
                    t_meta_rem = max(8.0, float(int(m_tm.group(1))))
                read_sec = random.uniform(6.2, 6.7)
                tap_sec = sum(random.uniform(0.36, 0.54) for _ in quiz_copy)
                total_sec = min(read_sec + tap_sec, max(7.2, t_meta_rem - 6.0))
                delay_ms = int(total_sec * 1000.0)
                self._bia_quiz_pending[pkey] = now + total_sec + 3.5
                # Khóa đứng yên cho tới khi nộp xong đáp án (TUYỆT ĐỐI KHÔNG tự tắt Auto Đánh Quái của game!)
                self._bia_lock_until[slot_key] = max(self._bia_lock_until.get(slot_key, 0.0), now + total_sec + 2.0)
                sl_now = self._get_slot_widget(group_idx, slot_idx)
                lbl_now = sl_now.display_name if sl_now else slot_key
                pkt = (
                    b"\x15\xd1\x05"
                    + bytes([1 + len(quiz_copy)])
                    + encode_zigzag_varint(eid)
                    + b"".join(encode_zigzag_varint(q) for q in quiz_copy)
                )
                self._log_activity(
                    lbl_now,
                    f"🗿 Đã đọc đề Ngộ Đạo Bia #{eid} ({len(quiz_copy)} ký tự: {'.'.join(str(x) for x in quiz_copy)}) — chờ hết 6s & trả lời sau {total_sec:.1f}s!",
                )

                def _submit_ngo_dao(
                    g=group_idx,
                    s=slot_idx,
                    k=slot_key,
                    m_id=int(ch.map_id),
                    c_ch=b_ch,
                    e_id=eid,
                    raw_p=pkt,
                    q_seq=quiz_copy,
                ) -> None:
                    sl_t = self._get_slot_widget(g, s)
                    if sl_t is not None and sl_t.is_open:
                        get_verifier().begin(
                            "TRUYEN_THUA_BIA",
                            f"{k}:{e_id}",
                            sl_t.display_name,
                            detail=f"Nộp Ngộ Đạo Bia #{e_id} ({'.'.join(str(x) for x in q_seq)})",
                            timeout_sec=6.0,
                        )
                        sl_t.send_ws_bytes(raw_p)
                        self._bia_active_submit[k] = (m_id, c_ch, e_id, time.monotonic())
                        # Giữ cooldown 4.0s sau khi nộp đáp án để gói dư không đọc lại đề Ngộ Đạo Bia vừa giải!
                        self._bia_quiz_pending[(k, e_id)] = time.monotonic() + 4.0
                        self._bia_interact_tries.pop((k, e_id), None)
                        self._bia_lock_until[k] = time.monotonic() + 1.2
                        self._nk_chase_until[k] = max(self._nk_chase_until.get(k, 0.0), time.monotonic() + 25.0)
                        self._log_activity(
                            sl_t.display_name,
                            f"🗿 📤 Đã nộp đáp án Ngộ Đạo Bia #{e_id} ({'.'.join(str(x) for x in q_seq)}) — chờ server xác nhận thưởng...",
                        )

                QTimer.singleShot(delay_ms, _submit_ngo_dao)


    def handle_uyen_khich(self, slot_key: str, uk_map: Dict[int, dict]) -> None:
        """Nhận trạng thái sự kiện Uyên Khích (RECV 0x7b etype=0x16) RIÊNG theo từng acc (tránh acc Khu 1 rò sang acc Khu khác!)."""
        now = time.monotonic()
        active_mids = {int(mid) for mid in (uk_map or {}).keys()}
        for k in [k for k in list(self._uyen_khich.keys()) if k[0] == slot_key and k[1] not in active_mids]:
            self._uyen_khich.pop(k, None)
        for mid, info in (uk_map or {}).items():
            self._uyen_khich[(slot_key, int(mid))] = (now + 12.0, dict(info))
            if bool((info.get("meta") or "").strip()) and int(info.get("stage_g", 1) or 1) >= 2:
                self._uyen_boss_up[int(mid)] = max(self._uyen_boss_up.get(int(mid), 0.0), now + 30.0)


    def handle_uyen_boss_up(self, slot_key: str, map_name: str) -> None:
        """Nhận RECV 0x5a (uyen_event.boss_up): Khích Nhãn Yêu đã xuất hiện."""
        now = time.monotonic()
        ch = self._slot_char.get(slot_key)
        if ch is not None and ch.map_id >= 0:
            if not map_name or map_name.lower() in (ch.map_name or "").lower():
                self._uyen_boss_up[ch.map_id] = now + 240.0
        for (sk_u, mid), (_exp, info) in list(self._uyen_khich.items()):
            if sk_u == slot_key and map_name and map_name.lower() in str(info.get("map_name", "")).lower():
                self._uyen_boss_up[mid] = now + 240.0


    def handle_uyen_boss_down(self, slot_key: str, map_name: str) -> None:
        """Nhận RECV 0x5a (uyen_event.boss_down): Khích Nhãn Yêu bị hạ -> hẹn chạy tới ĐÚNG tọa độ c=tx.ty của Rương Uyên Khích (TUYỆT ĐỐI tránh Cổng Uyên m=tx.ty!)."""
        now = time.monotonic()
        ch = self._slot_char.get(slot_key)
        if ch is None or ch.map_id < 0:
            return
        if map_name and map_name.lower() not in (ch.map_name or "").lower():
            return
        self._uyen_boss_up.pop(ch.map_id, None)
        pos = self._slot_pos.get(slot_key)
        if pos is None:
            return
        uk_ent = self._uyen_khich.get((slot_key, ch.map_id))
        cxy = uk_ent[1].get("chest_xy") if (uk_ent is not None) else None
        # Nếu gói 0x7b chưa kịp cập nhật c=tx.ty, đặt tạm (0, 0) chờ 0x7b kế tiếp (~0.7s) cung cấp tọa độ Rương thật — KHÔNG đoán bằng tâm Cổng Uyên!
        cx, cy = (float(cxy[0]), float(cxy[1])) if cxy is not None else (0.0, 0.0)
        self._uyen_chest_pos[slot_key] = (now + 1.0, now + 28.0, cx, cy, 0)
        self._uyen_chest_last_enter.pop(slot_key, None)


    def handle_uyen_chest_opened(self, slot_key: str) -> None:
        """Nhận RECV 0x51 ('Rương Uyên Khích: ...') -> xác nhận đã mở xong rương, kết thúc Pha 3 & tự đóng khung chat nếu Enter vừa lỡ bật."""
        self._uyen_chest_pos.pop(slot_key, None)
        self._uyen_chest_last_enter.pop(slot_key, None)
        parsed = self._parse_slot_key(slot_key)
        if parsed is not None:
            sl = self._get_slot_widget(parsed[0], parsed[1])
            if sl is not None and sl.is_open:
                QTimer.singleShot(120, sl.tap_escape_bg)


    def handle_liet_phung(self, slot_key: str, lp_map: Dict[int, dict]) -> None:
        """Nhận trạng thái sự kiện Hư Không Liệt Phùng (RECV 0x7b etype=0x0c) RIÊNG theo từng acc."""
        now = time.monotonic()
        active_mids = {int(mid) for mid in (lp_map or {}).keys()}
        for k in [k for k in list(self._liet_phung.keys()) if k[0] == slot_key and k[1] not in active_mids]:
            self._liet_phung.pop(k, None)
        for mid, info in (lp_map or {}).items():
            self._liet_phung[(slot_key, int(mid))] = (now + 12.0, dict(info))


    def handle_doat_xa_ta_tu(self, slot_key: str, dx_map: Dict[int, dict]) -> None:
        """Cập nhật sự kiện Thượng Giới Đoạt Xá Tà Tu (RECV 0x7b etype=0x10) RIÊNG theo (slot_key, map_id)."""
        now = time.monotonic()
        active_mids = {int(mid) for mid in (dx_map or {}).keys()}
        for k in [k for k in list(self._doat_xa.keys()) if k[0] == slot_key and k[1] not in active_mids]:
            self._doat_xa.pop(k, None)
        for mid, info in (dx_map or {}).items():
            self._doat_xa[(slot_key, int(mid))] = (now + 15.0, dict(info))


    def handle_quy_khu_tide(self, slot_key: str, tide_map: Dict[int, dict]) -> None:
        """Nhận trạng thái sự kiện Quy Khư Triều Tịch (RECV 0x7b etype=0x11) RIÊNG theo từng acc (tránh acc chưa đào xong ghi đè d=0 của acc đã đủ 4/4!)."""
        now = time.monotonic()
        active_mids = set(tide_map.keys())
        for k in [k for k in list(self._quy_khu_tide.keys()) if k[0] == slot_key and k[1] not in active_mids]:
            self._quy_khu_tide.pop(k, None)
        for mid, info in tide_map.items():
            self._quy_khu_tide[(slot_key, int(mid))] = (now + 14.0, dict(info))


    def handle_tan_van_riddle(self, slot_key: str, riddle: dict) -> None:
        """Nhận câu hỏi + đáp án Ngũ Hành từ RECV 0x51 ('Bi văn: ...') và tự gửi tương tác phù văn nếu đã có K=."""
        if not riddle:
            return
        now = time.monotonic()
        cur = self._tan_van_pending.get(slot_key)
        if cur is None or (now - cur.get("ts", 0.0)) > 15.0:
            cur = {"ts": now}
        cur["ts"] = now
        cur["question"] = str(riddle.get("question") or "")
        cur["answer"] = str(riddle.get("answer") or "")
        self._tan_van_pending[slot_key] = cur
        self._try_auto_answer_tan_van(slot_key)


    def handle_tan_van_state(self, slot_key: str, state: dict) -> None:
        """Nhận danh sách 3 phù văn [opt0, opt1, opt2] từ RECV 0x5e (K=...) và kích hoạt tự trả lời Cổ Bi Tàn Văn."""
        if not state:
            return
        now = time.monotonic()
        cur = self._tan_van_pending.get(slot_key)
        if cur is None or (now - cur.get("ts", 0.0)) > 15.0:
            cur = {"ts": now}
        cur["ts"] = now
        cur["state"] = state
        self._tan_van_pending[slot_key] = cur
        self._try_auto_answer_tan_van(slot_key)


    def _try_auto_answer_tan_van(self, slot_key: str) -> None:
        """
        Tự động gửi SEND 0x13 <zz(610 + idx)> chạm đúng phù văn Ngũ Hành của Cổ Bi Tàn Văn:
        - Bảng mã hành từ 2 mẫu CS11: 0=Kim, 1=Hỏa, 2=Thủy, tạm map 3=Mộc, 4=Thổ (ghi diag_log để kiểm chứng).
        - 3 phù văn trên mặt đất luôn mang eid cố định 610 (opt0), 611 (opt1), 612 (opt2).
        """
        cur = self._tan_van_pending.get(slot_key)
        if not cur:
            return
        ans_name = str(cur.get("answer") or "").strip()
        st = cur.get("state")
        if not ans_name or not isinstance(st, dict):
            return
        opts = st.get("opts") or []
        if len(opts) != 3:
            return
        riddle_key = f"{st.get('map_id')}_{st.get('bia_idx')}_{st.get('expire_ts')}"
        if self._tan_van_sent_key.get(slot_key) == riddle_key:
            return

        elem_map = {"kim": 0, "hỏa": 1, "hoả": 1, "thủy": 2, "thuỷ": 2, "mộc": 3, "thổ": 4}
        ans_id = elem_map.get(ans_name.lower())
        if ans_id is None or ans_id not in opts:
            diag_log(
                "TAN_VAN",
                f"[{slot_key}] WARN ans={ans_name} (id={ans_id}) not in opts={opts} raw={st.get('raw_k')}",
            )
            return
        idx = opts.index(ans_id)
        rune_eid = 610 + idx
        self._tan_van_sent_key[slot_key] = riddle_key
        self._tan_van_pending.pop(slot_key, None)

        parsed = self._parse_slot_key(slot_key)
        if parsed is None:
            return
        sl = self._get_slot_widget(parsed[0], parsed[1])
        if sl is None or not sl.is_open:
            return

        now = time.monotonic()
        # Khóa di chuyển 2.8s để Theo ĐT / Auto không cắt ngang pha vận 1.0s của phù văn
        sl.release_all_move_keys()
        self._follower_moving[slot_key] = False
        self._boss_moving[slot_key] = False
        self._follower_channeling_until[slot_key] = max(self._follower_channeling_until.get(slot_key, 0.0), now + 2.8)

        pkt = b"\x13" + encode_zigzag_varint(rune_eid)
        delay_ms = random.randint(700, 1150)
        q_txt = str(cur.get("question") or "")
        from feature_verifier import get_verifier
        get_verifier().begin(
            "TAN_VAN",
            slot_key,
            sl.display_name,
            detail=f"Q='{q_txt}' -> {ans_name} (eid={rune_eid}, opts={opts})",
            timeout_sec=10.0,
        )
        diag_log(
            "TAN_VAN",
            f"[{sl.display_name}] AUTO-ANSWER q={q_txt!r} ans={ans_name} (id={ans_id}) opts={opts} -> eid={rune_eid} delay={delay_ms}ms raw={st.get('raw_k')}",
        )

        def _send_rune(target_sl=sl, raw_p=pkt, a_lbl=ans_name.upper(), eid_v=rune_eid, sk_v=slot_key) -> None:
            if target_sl.is_open and target_sl.send_ws_bytes(raw_p):
                get_verifier().step("TAN_VAN", sk_v, f"SENT_0x13(eid={eid_v})")
                self._log_activity(
                    target_sl.display_name,
                    f"📜 Cổ Bi Tàn Văn: Tự chạm phù văn {a_lbl} (eid={eid_v})!",
                )

        QTimer.singleShot(delay_ms, _send_rune)


    def _tick_events_slot(self, slot_key: str, parsed_chk: Tuple[int, int], slot: Any, fx: float, fy: float, now: float, want_farm: bool, in_boss_zone: bool = False, want_loot: bool = False) -> bool:
        ch_lv = self._slot_char.get(slot_key)

        # --- Ưu tiên 1a-beast: TỰ DÍ THEO & KHẾ ƯỚC LINH THÚ (KHÔNG cắt ngang khi đang có sự kiện map lớn như Liệt Phùng / Nguyên Khí / Đoạt Xá / Quy Khư / Lôi Vân!) ---
        _major_ev_active = False
        if ch_lv is not None and ch_lv.map_id >= 0:
            _mid_chk = int(ch_lv.map_id)
            _ch_chk = int(ch_lv.channel or 0)
            _lp_c = self._liet_phung.get((slot_key, _mid_chk))
            if _lp_c is not None and now < _lp_c[0]:
                _lpc_ch = int(_lp_c[1].get("channel", 0) or 0)
                _lpc_st = _lp_c[1].get("stabilities") or []
                if (_lpc_ch <= 0 or _ch_chk <= 0 or _lpc_ch == _ch_chk) and ((not _lpc_st) or any(int(s) > 0 for s in _lpc_st)):
                    _major_ev_active = True
            if not _major_ev_active:
                _dx_c = self._doat_xa.get((slot_key, _mid_chk))
                if _dx_c is not None and now < _dx_c[0] and int(_dx_c[1].get("phase", 0)) == 2:
                    _dxc_ch = int(_dx_c[1].get("channel", 0) or 0)
                    if _dxc_ch <= 0 or _ch_chk <= 0 or _dxc_ch == _ch_chk:
                        _major_ev_active = True
            if not _major_ev_active:
                _nk_c = self._nk_clouds.get((slot_key, _mid_chk))
                if _nk_c is not None and now < _nk_c[0]:
                    _nkc_ch = int(_nk_c[1].get("channel", 0) or 0)
                    if _nkc_ch <= 0 or (_ch_chk > 0 and _nkc_ch == _ch_chk):
                        _major_ev_active = True
            if not _major_ev_active:
                _lv_c = self._loi_van_clouds.get(_mid_chk)
                if _lv_c is not None and now < _lv_c[0]:
                    _major_ev_active = True
            if not _major_ev_active:
                _qk_c = self._quy_khu_tide.get((slot_key, _mid_chk))
                if _qk_c is not None and now < _qk_c[0] and int(_qk_c[1].get("dug", 0)) < 4:
                    _major_ev_active = True

        paused_b = self._beast_paused_until.get(slot_key)
        if paused_b is not None and now >= paused_b[0]:
            self._beast_paused_until.pop(slot_key, None)
            paused_b = None
        if paused_b is None and not _major_ev_active:
            wb_map = self._wild_beasts.get(slot_key)
            if wb_map:
                bl_b = self._beast_blacklist.get(slot_key) or {}
                min_btier = int(self.cfg.get("beast_min_tier", 0) or 0)
                best_beast = None
                best_b_dist = 1800.0
                for beid, brec in list(wb_map.items()):
                    if now - float(brec.get("ts", 0.0)) > 6.5 or now < bl_b.get(beid, 0.0):
                        wb_map.pop(beid, None)
                        continue
                    btier = int(brec.get("tier", -1) if brec.get("tier") is not None else -1)
                    if min_btier > 0 and btier < min_btier:
                        continue
                    bx_w, by_w = float(brec.get("x", 0.0)), float(brec.get("y", 0.0))
                    if bx_w == 0.0 and by_w == 0.0:
                        continue
                    d_w = math.hypot(bx_w - fx, by_w - fy)
                    if d_w < best_b_dist:
                        best_b_dist = d_w
                        best_beast = brec
                if best_beast is not None:
                    self._event_active_slots.add(slot_key)
                    beid = int(best_beast["eid"])
                    b_tnm = str(best_beast.get("tier_name") or "")
                    bname_raw = str(best_beast.get("name") or f"Linh Thú #{beid}")
                    bname = f"[{b_tnm}] {bname_raw}" if b_tnm else bname_raw
                    bx_w, by_w = float(best_beast["x"]), float(best_beast["y"])
                    # Patch 26/12/2026: Linh Thú hoang chỉ khế ước được khi HP <= 25%!
                    b_hp = int(best_beast.get("hp", 0) or 0)
                    b_mhp = int(best_beast.get("max_hp", 0) or 0)
                    if b_mhp > 0:
                        b_hp_pct = b_hp * 100.0 / float(b_mhp)
                    else:
                        lt_ev_chk = self._linh_thu_events.get(ch_lv.map_id) if ch_lv is not None else None
                        if lt_ev_chk is not None and now < lt_ev_chk[0]:
                            b_hp_pct = float(lt_ev_chk[1].get("hp_pct", 100.0))
                        else:
                            b_hp_pct = 0.0
                    can_throw_hp = b_hp_pct <= 25.5
                    self._yield_farm_to_activity(slot_key, slot, now, stop_gc=(best_b_dist <= 220.0 and can_throw_hp))
                    if best_b_dist <= 220.0:
                        if self._boss_moving.get(slot_key, False):
                            self._boss_moving[slot_key] = False
                            slot.release_all_move_keys()
                        if can_throw_hp and (now - self._beast_last_throw_ts.get(slot_key, 0.0)) >= 2.0:
                            b_tier_cur = int(best_beast.get("tier", -1) if best_beast.get("tier") is not None else -1)
                            tal_pick = self._pick_beast_talisman_id(slot_key, now, beast_tier=b_tier_cur)
                            if tal_pick is None:
                                self._beast_paused_until[slot_key] = (now + 300.0, "Đã hết cả 3 loại Phù Khế Ước (Thượng/Trung/Hạ)")
                                return True
                            tal_id, tal_name = tal_pick
                            self._beast_last_throw_ts[slot_key] = now
                            self._beast_active_eid[slot_key] = beid
                            self._beast_last_talisman[slot_key] = tal_id
                            pkt_cap = b"\x15\x82\x06\x02" + encode_zigzag_varint(tal_id) + encode_zigzag_varint(beid)
                            from feature_verifier import get_verifier
                            ver_b = get_verifier()
                            ver_b.begin(
                                "BEAST_CAPTURE",
                                f"{slot_key}:{beid}",
                                slot.display_name,
                                detail=f"{bname} (eid={beid}, HP={b_hp_pct:.0f}%, phù={tal_name} #{tal_id}, dist={best_b_dist:.0f}px)",
                                timeout_sec=10.0,
                            )
                            if slot.send_ws_bytes(pkt_cap):
                                ver_b.step("BEAST_CAPTURE", f"{slot_key}:{beid}", f"SENT_15_82_06_{tal_id}")
                                self._log_activity(
                                    slot.display_name,
                                    f"🐾 {bname} còn {b_hp_pct:.0f}% HP ({best_b_dist:.0f}px) -> Tự ném Phù Khế Ước {tal_name}!",
                                )
                        return True
                    else:
                        b_mid = ch_lv.map_id if ch_lv is not None else -1
                        b_wp = self._nav_grid.find_next_waypoint(
                            b_mid, fx, fy, bx_w, by_w, portals=self._known_portals.get(b_mid)
                        ) if b_mid > 0 else None
                        tx_b, ty_b = b_wp if b_wp is not None else (bx_w, by_w)
                        bvx, bvy = self._steer_avoid_portals(slot_key, fx, fy, tx_b - fx, ty_b - fy)
                        blen = max(1.0, math.hypot(bvx, bvy))
                        bux, buy = bvx / blen, bvy / blen
                        slot.set_move_keys_bg(
                            up=(buy < -0.25),
                            down=(buy > 0.25),
                            left=(bux < -0.25),
                            right=(bux > 0.25),
                        )
                        if (
                            best_b_dist > 340.0
                            and self._desync_dash_ready(slot_key, int(ch_lv.map_id) if ch_lv is not None else -1, 1.35)
                            and not self._is_point_near_portal(slot_key, fx + bux * 192.0, fy + buy * 192.0, 165.0)
                        ):
                            self._desync_mark_dashed(slot_key, int(ch_lv.map_id) if ch_lv is not None else -1, 1.35)
                            self._boss_last_dash_ts[slot_key] = now
                            slot.tap_dash_bg()
                        self._boss_moving[slot_key] = True
                        return True
            # --- Ưu tiên 1a-beast-event: SỰ KIỆN LINH THÚ XUẤT THẾ (RECV 0x7b etype=0x0f) ---
            # Nếu chưa thấy thực thể thú ở gần, tự dẫn đường bằng A* + Lệch Pha tới đúng bãi Linh Thú Xuất Thế!
            if ch_lv is not None and ch_lv.map_id > 0:
                lt_entry = self._linh_thu_events.get(ch_lv.map_id)
                if lt_entry is not None and now < lt_entry[0]:
                    lt_ev = lt_entry[1]
                    lt_ch = int(lt_ev.get("channel", 0) or 0)
                    lt_tier = int(lt_ev.get("tier", -1) if lt_ev.get("tier") is not None else -1)
                    min_btier_ev = int(self.cfg.get("beast_min_tier", 0) or 0)
                    if (
                        (lt_ch <= 0 or (ch_lv.channel > 0 and lt_ch == ch_lv.channel))
                        and (min_btier_ev == 0 or lt_tier >= min_btier_ev)
                    ):
                        ox_lt, oy_lt = self._desync_offset(slot_key, int(ch_lv.map_id), "linh_thu", max_r=48.0)
                        ltx = float(lt_ev.get("cx", 0.0)) + ox_lt
                        lty = float(lt_ev.get("cy", 0.0)) + oy_lt
                        d_lt = math.hypot(ltx - fx, lty - fy)
                        self._event_active_slots.add(slot_key)
                        self._yield_farm_to_activity(slot_key, slot, now, stop_gc=(d_lt <= 130.0))
                        if d_lt > 130.0:
                            lt_wp = self._nav_grid.find_next_waypoint(
                                ch_lv.map_id, fx, fy, ltx, lty, portals=self._known_portals.get(ch_lv.map_id)
                            )
                            tx_l, ty_l = lt_wp if lt_wp is not None else (ltx, lty)
                            lvx, lvy = self._steer_avoid_portals(slot_key, fx, fy, tx_l - fx, ty_l - fy)
                            llen = max(1.0, math.hypot(lvx, lvy))
                            lux, luy = lvx / llen, lvy / llen
                            slot.set_move_keys_bg(
                                up=(luy < -0.25),
                                down=(luy > 0.25),
                                left=(lux < -0.25),
                                right=(lux > 0.25),
                            )
                            if (
                                d_lt > 320.0
                                and self._desync_dash_ready(slot_key, int(ch_lv.map_id), 1.35)
                                and not self._is_point_near_portal(slot_key, fx + lux * 192.0, fy + luy * 192.0, 165.0)
                            ):
                                self._desync_mark_dashed(slot_key, int(ch_lv.map_id), 1.35)
                                self._boss_last_dash_ts[slot_key] = now
                                slot.tap_dash_bg()
                            self._boss_moving[slot_key] = True
                            return True
                        else:
                            if self._boss_moving.get(slot_key, False):
                                self._boss_moving[slot_key] = False
                                slot.release_all_move_keys()
                            return True

        # --- Ưu tiên 1a-ruong: TỰ TIẾN LẠI & MỞ RƯƠNG UYÊN TRONG MAP BÍCH DIỄM UYÊN (CHỈ map_id=80, có 0xc4 thật, và KHÔNG chạy vào mặt Boss sống!) ---
        if ch_lv is not None and ch_lv.map_id == 80 and (not in_boss_zone):
            mid_ru = 80
            # Đang trong lúc vận 2.0s mở rương -> KHÓA CỨNG WASD & CHẶN 100% Farm quái không được kéo đi!
            if now < self._follower_channeling_until.get(slot_key, 0.0):
                self._event_active_slots.add(slot_key)
                self._yield_farm_to_activity(slot_key, slot, now, stop_gc=True)
                if self._boss_moving.get(slot_key, False):
                    self._boss_moving[slot_key] = False
                    slot.release_all_move_keys()
                return True
            mask_entry = self._uyen_map_chest_mask.get((slot_key, mid_ru))
            if mask_entry is not None and (now - mask_entry[2]) < 600.0:
                avail_m, opened_m, _ = mask_entry
                cand_eids = [
                    800 + bi for bi in range(8)
                    if ((avail_m >> bi) & 1) and not ((opened_m >> bi) & 1)
                ]
            else:
                cand_eids = []
            cand_eids = [
                ce for ce in cand_eids
                if (now - self._uyen_map_chest_opened_ts.get((slot_key, ce), 0.0)) >= 120.0
                and now >= self._uyen_map_chest_skip_until.get((slot_key, ce), 0.0)
            ]
            if cand_eids:
                coords_m = self._uyen_map_chest_coords.get(mid_ru) or {}
                best_eid = 0
                best_xy = (0.0, 0.0)
                best_d = 1600.0
                unknown_eids: List[int] = []
                for ce in cand_eids:
                    cxy = coords_m.get(ce)
                    if cxy is not None:
                        dc = math.hypot(cxy[0] - fx, cxy[1] - fy)
                        if dc <= best_d:
                            best_d = dc
                            best_eid = ce
                            best_xy = cxy
                    else:
                        unknown_eids.append(ce)
                if best_eid > 0:
                    self._event_active_slots.add(slot_key)
                    self._yield_farm_to_activity(slot_key, slot, now, stop_gc=(best_d <= 65.0))
                    if best_d <= 65.0:
                        # Đã áp sát đúng tọa độ rương (<= 65px) -> dừng WASD và mở ngay (KHÔNG tắt Tự đánh!)
                        self._uyen_map_chest_walk_start.pop((slot_key, best_eid), None)
                        if self._boss_moving.get(slot_key, False):
                            self._boss_moving[slot_key] = False
                            slot.release_all_move_keys()
                        if (now - self._uyen_map_chest_last_try.get(slot_key, 0.0)) >= 2.2:
                            self._uyen_map_chest_last_try[slot_key] = now
                            pkt_ru = b"\x13" + encode_zigzag_varint(best_eid)
                            if slot.send_ws_bytes(pkt_ru):
                                self._uyen_map_chest_opening[slot_key] = (best_eid, now)
                        return True
                    else:
                        # Tự tiến sát vào Rương Uyên đã biết tọa độ (65px..1600px), giữ nguyên trạng thái Tự đánh!
                        ws_t = self._uyen_map_chest_walk_start.get((slot_key, best_eid))
                        if ws_t is None:
                            self._uyen_map_chest_walk_start[(slot_key, best_eid)] = now
                            self._log_activity(
                                slot.display_name,
                                f"🎁 Phát hiện Rương Uyên #{best_eid} cách {best_d:.0f}px -> tự tiến lại mở!",
                            )
                        elif (now - ws_t) >= 14.0:
                            # Kẹt tường quá 14s chưa tới được -> tạm bỏ qua rương này 45s
                            self._uyen_map_chest_walk_start.pop((slot_key, best_eid), None)
                            self._uyen_map_chest_skip_until[(slot_key, best_eid)] = now + 45.0
                            if self._boss_moving.get(slot_key, False):
                                self._boss_moving[slot_key] = False
                                slot.release_all_move_keys()
                            return True
                        rvx, rvy = self._steer_avoid_portals(slot_key, fx, fy, best_xy[0] - fx, best_xy[1] - fy)
                        rlen = max(1.0, math.hypot(rvx, rvy))
                        rux, ruy = rvx / rlen, rvy / rlen
                        slot.set_move_keys_bg(
                            up=(ruy < -0.25),
                            down=(ruy > 0.25),
                            left=(rux < -0.25),
                            right=(rux > 0.25),
                        )
                        if (
                            best_d > 340.0
                            and (now - self._boss_last_dash_ts.get(slot_key, 0.0)) >= 1.35
                            and not self._is_point_near_portal(slot_key, fx + rux * 192.0, fy + ruy * 192.0, 165.0)
                        ):
                            self._boss_last_dash_ts[slot_key] = now
                            slot.tap_dash_bg()
                        self._boss_moving[slot_key] = True
                        return True
                elif unknown_eids and (now - self._uyen_map_chest_last_try.get(slot_key, 0.0)) >= 1.4:
                    # Rương chưa học tọa độ -> dò nhẹ 1 gói 0x13 mỗi khi di chuyển >= 90px (hoặc mỗi 4s), gặp tầm tự mở & lưu vĩnh viễn!
                    pp = self._uyen_map_chest_probe_pos.get(slot_key)
                    moved_far = (pp is None) or (math.hypot(fx - pp[0], fy - pp[1]) >= 90.0)
                    stale_p = (pp is None) or ((now - pp[3]) >= 4.0)
                    if moved_far or stale_p:
                        p_idx = (pp[2] if pp is not None else 0) % len(unknown_eids)
                        probe_eid = unknown_eids[p_idx]
                        self._uyen_map_chest_probe_pos[slot_key] = (fx, fy, p_idx + 1, now)
                        self._uyen_map_chest_last_try[slot_key] = now
                        if slot.send_ws_bytes(b"\x13" + encode_zigzag_varint(probe_eid)):
                            self._uyen_map_chest_opening[slot_key] = (probe_eid, now)

        # --- Ưu tiên 1b-bia: TỰ CHẠY TỚI, TƯƠNG TÁC (0x13 508) & GIẢI NGỘ ĐẠO BIA TRUYỀN THỪA ---
        if ch_lv is not None and ch_lv.map_id >= 0:
            bia_entry = self._bia_by_map.get(ch_lv.map_id)
            if bia_entry is not None and now < bia_entry[0]:
                solved_set = self._bia_solved_eids.get(slot_key, set())
                target_bia = None
                # Ưu tiên toàn map (8000px > Chạy bãi) khi Bia đã lộ tọa độ trên map hiện tại!
                best_biadist = 8000.0
                for b in bia_entry[1]:
                    eid_b = int(b.get("eid", 0))
                    b_ch = int(b.get("channel", 0))
                    skey_b = (int(ch_lv.map_id), b_ch or int(ch_lv.channel or 0), eid_b)
                    already_solved = (
                        skey_b in solved_set
                        or any(sk_m == int(ch_lv.map_id) and sk_e == eid_b for sk_m, _, sk_e in solved_set)
                    )
                    if already_solved or int(b.get("state", 0)) == 4 or int(b.get("done_cnt", 0)) >= 5:
                        continue
                    # Trong 0x7b (etype=0x0e), b_ch không phải lúc nào cũng khớp 1:1 với ch_lv.channel (vd Megumi Khu 1 nhưng 0x7b gửi ch=3).
                    # Nếu chính slot này nhận được v=1 từ server -> CHẮC CHẮN là Bia trên kênh hiện tại! Chỉ lọc theo src_ch khi chia sẻ từ acc khác.
                    b_src_slot = str(b.get("src_slot") or "")
                    b_src_ch = int(b.get("src_ch", 0) or 0)
                    if b_src_slot and b_src_slot != slot_key and b_src_ch > 0 and ch_lv.channel > 0 and b_src_ch != ch_lv.channel:
                        continue
                    btx, bty = int(b.get("tx", 0)), int(b.get("ty", 0))
                    if btx <= 0 and bty <= 0:
                        continue
                    bx_p, by_p = float(btx) * 64.0 + 32.0, float(bty) * 64.0 + 32.0
                    bd_p = math.hypot(bx_p - fx, by_p - fy)
                    # Nếu đang giải Ngộ Đạo (s=1 hoặc đang hẹn gửi đáp án) -> giữ ưu tiên tuyệt đối
                    if int(b.get("state", 0)) == 1 or (slot_key, eid_b) in self._bia_quiz_pending:
                        target_bia = (b, bx_p, by_p, bd_p)
                        break
                    if bd_p <= best_biadist:
                        best_biadist = bd_p
                        target_bia = (b, bx_p, by_p, bd_p)
                if target_bia is not None:
                    tb, bx_p, by_p, bd_p = target_bia
                    eid_b = int(tb.get("eid", 0))
                    self._event_active_slots.add(slot_key)
                    self._yield_farm_to_activity(
                        slot_key,
                        slot,
                        now,
                        stop_gc=(bd_p <= 90.0 or int(tb.get("state", 0)) == 1 or (slot_key, eid_b) in self._bia_quiz_pending),
                    )
                    # Đang trong phiên giải Ngộ Đạo -> đứng yên chờ gửi đáp án (tránh bị đẩy xa quá 2 ô làm mất bảng Ngộ Đạo)
                    if int(tb.get("state", 0)) == 1 or (slot_key, eid_b) in self._bia_quiz_pending:
                        if self._boss_moving.get(slot_key, False):
                            self._boss_moving[slot_key] = False
                            slot.release_all_move_keys()
                        return True
                    # Chưa áp sát Bia (<= 90px) -> tạm dừng Nguyên Khí Triều / mọi hoạt động khác, chạy thẳng tới Bia!
                    if bd_p > 90.0:
                        bvx, bvy = self._steer_avoid_portals(slot_key, fx, fy, bx_p - fx, by_p - fy)
                        blen = max(1.0, math.hypot(bvx, bvy))
                        bux, buy = bvx / blen, bvy / blen
                        slot.set_move_keys_bg(
                            up=(buy < -0.25),
                            down=(buy > 0.25),
                            left=(bux < -0.25),
                            right=(bux > 0.25),
                        )
                        self._boss_moving[slot_key] = True
                        return True
                    else:
                        # Đã sát Bia -> thả phím, tạm tắt Auto-Combat & gửi trực tiếp SEND 0x13 f8 07 (ID Bia 508, fallback Enter)
                        if self._boss_moving.get(slot_key, False):
                            self._boss_moving[slot_key] = False
                            slot.release_all_move_keys()
                        ikey = (slot_key, eid_b)
                        tries, last_try = self._bia_interact_tries.get(ikey, (0, 0.0))
                        if tries < 3 and (now - last_try) >= 2.6:
                            self._bia_interact_tries[ikey] = (tries + 1, now)
                            self._bia_lock_until[slot_key] = max(self._bia_lock_until.get(slot_key, 0.0), now + 3.2)
                            if tries < 2:
                                slot.send_ws_bytes(b"\x13\xf8\x07")
                            else:
                                slot.tap_enter_bg()
                            if tries == 0:
                                self._log_activity(slot.display_name, f"🗿 Đã tới Bia Truyền Thừa #{eid_b} -> gửi lệnh tương tác trực tiếp!")
                        return True

        # --- Ưu tiên 1c: TỰ NÉ SÉT LÔI VÂN TỤ ĐỈNH v5.1 (toàn map khi đúng kênh + cấm Dash văng ra ngoài!) ---
        cloud_entry = self._loi_van_clouds.get(ch_lv.map_id) if (ch_lv is not None and ch_lv.map_id >= 0) else None
        if cloud_entry is not None and now < cloud_entry[0]:
            cloud = cloud_entry[1]
            lv_ch = int(cloud.get("channel", 0) or 0)
            lv_ch_ok = (lv_ch <= 0) or (ch_lv.channel > 0 and lv_ch == ch_lv.channel)
            cx, cy = float(cloud["cx"]), float(cloud["cy"])
            cloud_r = max(200.0, float(cloud["radius"]))
            dist_cloud = math.hypot(fx - cx, fy - cy)
            if lv_ch_ok:
                self._event_active_slots.add(slot_key)
                self._yield_farm_to_activity(slot_key, slot, now, stop_gc=(dist_cloud <= cloud_r - 95.0))
                active_bolts = [(exp, b) for exp, b in self._loi_van_bolts.get(slot_key, []) if now < exp]
                if active_bolts:
                    self._loi_van_bolts[slot_key] = active_bolts
                else:
                    self._loi_van_bolts.pop(slot_key, None)

                my_pid = self._slot_pids.get(slot_key, -1)
                safe_cloud_r = max(140.0, cloud_r - 85.0)

                # Quy đổi bán kính hitbox thực tế đã đo trực tiếp từ capture 18 đợt Lôi Vân:
                # r=40 -> hitbox ~150px; r=90 (tia #9) -> hitbox ~250px; r=110 (tia #18) -> hitbox ~300px
                def _lv_real_radius(raw_r: float) -> float:
                    if raw_r <= 50.0:
                        return 165.0
                    if raw_r <= 95.0:
                        return 265.0
                    return 315.0

                threat_bolts = []
                for exp, b in active_bolts:
                    tpid = int(b.get("target_pid", -1))
                    real_r = _lv_real_radius(float(b["r"]))
                    pad = 15.0 if (my_pid <= 0 or tpid == my_pid) else 0.0
                    if math.hypot(fx - float(b["x"]), fy - float(b["y"])) <= real_r + pad:
                        threat_bolts.append((exp, b, real_r))

                if threat_bolts:
                    if now >= self._loi_van_logged_until.get(slot_key, 0.0):
                        self._loi_van_logged_until[slot_key] = now + 45.0
                        self._log_activity(
                            slot.display_name,
                            f"⚡ Lôi Vân Tụ Đỉnh ({cloud.get('map_name', '')}) -> Tự né sét trong vòng mây!",
                        )
                    max_raw_r = max(float(b["r"]) for _, b, _ in threat_bolts)
                    max_real_r = max(rr for _, _, rr in threat_bolts)
                    min_rem = min(max(0.05, exp - now) for exp, _, _ in threat_bolts)
                    step_d = max(175.0, max_real_r + 30.0)

                    # Thử 12 hướng quanh người + hướng thẳng về tâm vòng mây, ưu tiên tuyệt đối điểm NẰM TRONG vòng mây
                    candidates: List[Tuple[float, float]] = []
                    for k_ang in range(12):
                        ang = k_ang * (math.pi / 6.0)
                        candidates.append((fx + math.cos(ang) * step_d, fy + math.sin(ang) * step_d))
                    if dist_cloud > 20.0:
                        ux_c = (cx - fx) / dist_cloud
                        uy_c = (cy - fy) / dist_cloud
                        candidates.append((fx + ux_c * step_d, fy + uy_c * step_d))

                    best_cand = None
                    best_score = 1e18
                    for cand_x, cand_y in candidates:
                        score = 0.0
                        dc = math.hypot(cand_x - cx, cand_y - cy)
                        if dc > safe_cloud_r:
                            score += 15000.0 + (dc - safe_cloud_r) * 35.0
                        else:
                            score += dc * 0.25
                        for _, b in active_bolts:
                            db = math.hypot(cand_x - float(b["x"]), cand_y - float(b["y"]))
                            need_r = _lv_real_radius(float(b["r"])) + 12.0
                            if db < need_r:
                                score += 10000.0 + (need_r - db) * 20.0
                        if score < best_score:
                            best_score = score
                            best_cand = (cand_x, cand_y)

                    if best_cand is not None:
                        evx, evy = best_cand[0] - fx, best_cand[1] - fy
                        evx, evy = self._steer_avoid_portals(slot_key, fx, fy, evx, evy)
                        elen = max(1.0, math.hypot(evx, evy))
                        evx /= elen
                        evy /= elen
                        slot.set_move_keys_bg(
                            up=(evy < -0.25),
                            down=(evy > 0.25),
                            left=(evx < -0.25),
                            right=(evx > 0.25),
                        )
                        # CHỈ Shift Dash khi điểm đáp nằm TRONG vòng mây (không bao giờ văng ra ngoài vòng!)
                        dash_land_dc = math.hypot((fx + evx * 192.0) - cx, (fy + evy * 192.0) - cy)
                        if (
                            max_raw_r >= 85.0
                            and min_rem <= 1.25
                            and dash_land_dc <= safe_cloud_r
                            and (now - self._boss_last_dash_ts.get(slot_key, 0.0)) >= 0.85
                        ):
                            self._boss_last_dash_ts[slot_key] = now
                            slot.tap_dash_bg()
                        self._boss_moving[slot_key] = True
                        return True
                elif dist_cloud > cloud_r - 95.0:
                    # Bị đẩy ra sát mép hoặc ra ngoài vòng mây (kể cả khi đã hết tia sét) -> TỰ CHẠY NGƯỢC VÀO TÂM (dùng KPM2 A*)!
                    lv_ax, lv_ay = self._nav_step_target(
                        int(ch_lv.map_id), fx, fy, cx, cy, portals=self._known_portals.get(int(ch_lv.map_id)), min_dist=220.0
                    )
                    evx, evy = self._steer_avoid_portals(slot_key, fx, fy, lv_ax - fx, lv_ay - fy)
                    elen = max(1.0, math.hypot(evx, evy))
                    evx /= elen
                    evy /= elen
                    slot.set_move_keys_bg(
                        up=(evy < -0.25),
                        down=(evy > 0.25),
                        left=(evx < -0.25),
                        right=(evx > 0.25),
                    )
                    if (
                        dist_cloud > cloud_r + 30.0
                        and (now - self._boss_last_dash_ts.get(slot_key, 0.0)) >= 1.1
                        and not self._is_point_near_portal(slot_key, fx + evx * 192.0, fy + evy * 192.0, 165.0)
                    ):
                        self._boss_last_dash_ts[slot_key] = now
                        slot.tap_dash_bg()
                    self._boss_moving[slot_key] = True
                    return True

        # --- Ưu tiên 1d: TỰ BÁM VÒNG MÂY NGUYÊN KHÍ TRIỀU v5.2 (toàn map khi đúng kênh, ưu tiên Sự kiện > Farm!) ---
        nk_entry = self._nk_clouds.get((slot_key, ch_lv.map_id)) if (ch_lv is not None and ch_lv.map_id >= 0) else None
        if nk_entry is not None and now < nk_entry[0]:
            nkc = nk_entry[1]
            nk_ch = int(nkc.get("channel", 0) or 0)
            nk_ch_ok = (nk_ch <= 0) or (ch_lv.channel > 0 and nk_ch == ch_lv.channel)
            nk_ox, nk_oy = self._desync_offset(slot_key, ch_lv.map_id, "nk", max_r=90.0)
            nk_cx, nk_cy = float(nkc["cx"]) + nk_ox, float(nkc["cy"]) + nk_oy
            dist_nk = math.hypot(fx - nk_cx, fy - nk_cy)
            if nk_ch_ok:
                self._event_active_slots.add(slot_key)
                self._yield_farm_to_activity(slot_key, slot, now, stop_gc=(dist_nk <= 125.0))
                pts_nk = int(nkc.get("points", 0) or 0)
                if 0 < pts_nk <= 120:
                    prev_ms = self._nk_milestone_logged.get(slot_key, 0)
                    if pts_nk < prev_ms:
                        prev_ms = 0
                        self._nk_milestone_logged[slot_key] = 0
                    for ms in (30, 70, 110, 120):
                        if pts_nk >= ms > prev_ms:
                            self._nk_milestone_logged[slot_key] = ms
                            tier_lbl = {30: "Mức 1", 70: "Mức 2", 110: "Mức 3", 120: "TỐI ĐA 120/120"}[ms]
                            self._log_activity(
                                slot.display_name,
                                f"☁ Nguyên Khí Triều ({nkc.get('map_name', '')}): đạt {pts_nk}/120 điểm ({tier_lbl})!",
                            )
                nk_chasing_set = getattr(self, "_nk_chasing_slots", None)
                if nk_chasing_set is None:
                    nk_chasing_set = set()
                    self._nk_chasing_slots = nk_chasing_set
                # Hysteresis chuẩn: khi ra > 210px thì BẬT bám mây và giữ bám LIÊN TỤC tới tận <= 125px rồi mới dừng hẳn!
                # Loại bỏ hoàn toàn vùng chết 140..220px vốn gây giật tới lui liên tục khi không có vật cản.
                if dist_nk > 210.0:
                    nk_chasing_set.add(slot_key)
                elif dist_nk <= 125.0:
                    nk_chasing_set.discard(slot_key)

                if slot_key in nk_chasing_set:
                    if not self._desync_reaction_ready(
                        slot_key, ch_lv.map_id, ("nk", int(nkc["cx"] // 180), int(nkc["cy"] // 180))
                    ):
                        return True
                    if now >= self._nk_logged_until.get(slot_key, 0.0):
                        self._nk_logged_until[slot_key] = now + 60.0
                        self._log_activity(
                            slot.display_name,
                            f"☁ Nguyên Khí Triều ({nkc.get('map_name', '')}) -> Đang tự bám theo vòng mây ({pts_nk}/120 điểm)!",
                        )
                    # Chỉ kiểm tra kẹt tường/đá khi KHÔNG đang giữa nhịp lách vòng (tránh đảo ±75° liên tục mỗi 0.6s!)
                    ss_nk = self._nk_sidestep_until.get(slot_key)
                    if ss_nk is not None and now >= ss_nk[0]:
                        self._nk_sidestep_until.pop(slot_key, None)
                        ss_nk = None
                    if ss_nk is None:
                        nk_st = self._nk_stuck_pos.get(slot_key)
                        if nk_st is None or math.hypot(fx - nk_st[0], fy - nk_st[1]) > 22.0:
                            self._nk_stuck_pos[slot_key] = (fx, fy, now)
                        elif now - nk_st[2] >= 0.95:
                            sdir_nk = -self._nk_sidestep_dir.get(slot_key, 1)
                            self._nk_sidestep_dir[slot_key] = sdir_nk
                            ang_to = math.atan2(nk_cy - fy, nk_cx - fx) + sdir_nk * (math.pi * 70.0 / 180.0)
                            ss_nk = (now + 1.25, math.cos(ang_to) * 160.0, math.sin(ang_to) * 160.0)
                            self._nk_sidestep_until[slot_key] = ss_nk
                            self._nk_stuck_pos[slot_key] = (fx, fy, now)

                    if ss_nk is not None:
                        raw_vx, raw_vy = ss_nk[1], ss_nk[2]
                    else:
                        nk_ax, nk_ay = self._nav_step_target(
                            int(ch_lv.map_id), fx, fy, nk_cx, nk_cy, portals=self._known_portals.get(int(ch_lv.map_id)), min_dist=230.0
                        )
                        raw_vx, raw_vy = nk_ax - fx, nk_ay - fy
                    evx, evy = self._steer_avoid_portals(slot_key, fx, fy, raw_vx, raw_vy)
                    elen = max(1.0, math.hypot(evx, evy))
                    eux, euy = evx / elen, evy / elen
                    slot.set_move_keys_bg(
                        up=(euy < -0.25),
                        down=(euy > 0.25),
                        left=(eux < -0.25),
                        right=(eux > 0.25),
                    )
                    if (
                        dist_nk > 380.0
                        and ss_nk is None
                        and self._desync_dash_ready(slot_key, ch_lv.map_id, 1.5)
                        and not self._is_point_near_portal(slot_key, fx + eux * 192.0, fy + euy * 192.0, 165.0)
                    ):
                        self._desync_mark_dashed(slot_key, ch_lv.map_id, 1.5)
                        slot.tap_dash_bg()
                    self._boss_moving[slot_key] = True
                    return True
                else:
                    # Đã nằm gọn trong vòng mây (<= 125px) -> thả phím đứng ổn định và dừng tại đây (không rơi xuống nhánh khác kéo ngược ra!)
                    self._nk_stuck_pos.pop(slot_key, None)
                    self._nk_sidestep_until.pop(slot_key, None)
                    if self._boss_moving.get(slot_key, False):
                        slot.release_all_move_keys()
                        self._boss_moving[slot_key] = False
                    return True

        # --- Ưu tiên 1e: SỰ KIỆN UYÊN KHÍCH (Pha 3 Mở Rương -> Pha 2 Boss Khích Nhãn Yêu -> Pha 1 Xoay 3 Khe Nứt) ---
        # Nếu trên map+khu hiện tại đang có Boss thật (KHÔNG phải Khích Nhãn Yêu) -> DỪNG toàn bộ tự chơi Uyên Khích cho đến khi hạ xong Boss!
        has_other_map_boss = (
            ch_lv is not None
            and self._has_non_uyen_boss_on_map(slot_key, int(ch_lv.map_id), int(ch_lv.channel), now)
        )
        # Nếu ĐANG treo máy Farm quái / Chạy bãi (want_farm) ở kênh khác kênh 1 -> bỏ qua Uyên Khích; tắt Farm thì vẫn làm bình thường!
        skip_uyen_khich = has_other_map_boss or bool(want_farm and ch_lv is not None and int(ch_lv.channel) > 1)
        # Pha 3: Mở Rương Uyên Khích theo ĐÚNG tọa độ c=tx.ty từ 0x7b & né vòng Cổng Uyên m=tx.ty (bán kính 135px)!
        uk_chest = None if skip_uyen_khich else self._uyen_chest_pos.get(slot_key)
        if uk_chest is not None:
            c_ready, c_exp, ccx, ccy, c_tries = uk_chest
            # Đồng bộ tọa độ Rương thật c=tx.ty và Cổng Uyên m=tx.ty từ gói 0x7b mới nhất!
            uk_ent_c = self._uyen_khich.get((slot_key, ch_lv.map_id)) if (ch_lv is not None and ch_lv.map_id >= 0) else None
            gate_xy_c = None
            if uk_ent_c is not None and now < uk_ent_c[0]:
                cxy_live = uk_ent_c[1].get("chest_xy")
                gate_xy_c = uk_ent_c[1].get("gate_xy")
                if cxy_live is not None:
                    ccx, ccy = float(cxy_live[0]), float(cxy_live[1])
                    self._uyen_chest_pos[slot_key] = (c_ready, c_exp, ccx, ccy, c_tries)
            if now >= c_exp or c_tries >= 3:
                self._uyen_chest_pos.pop(slot_key, None)
                self._uyen_chest_last_enter.pop(slot_key, None)
            elif ccx <= 0.0 and ccy <= 0.0:
                # Đang chờ 0x7b gửi tọa độ c=tx.ty thật (~0.7s) -> KHÔNG chạy mù vào Cổng Uyên!
                pass
            else:
                self._event_active_slots.add(slot_key)
                d_chest = math.hypot(ccx - fx, ccy - fy)
                self._yield_farm_to_activity(slot_key, slot, now, stop_gc=(d_chest <= 56.0))
                d_gate = math.hypot(gate_xy_c[0] - fx, gate_xy_c[1] - fy) if gate_xy_c is not None else 9999.0
                if d_chest > 56.0:
                    c_ax, c_ay = self._nav_step_target(
                        int(ch_lv.map_id), fx, fy, ccx, ccy, portals=self._known_portals.get(int(ch_lv.map_id)), min_dist=220.0
                    )
                    raw_cx, raw_cy = c_ax - fx, c_ay - fy
                    # Lái vòng tránh Cổng Uyên Môn (m=tx.ty, bán kính 135px) để tuyệt đối không bước qua miệng cổng!
                    if gate_xy_c is not None:
                        gdx, gdy = fx - gate_xy_c[0], fy - gate_xy_c[1]
                        gdist = max(1.0, math.hypot(gdx, gdy))
                        if gdist < 145.0:
                            push = (145.0 - gdist) * 2.5
                            raw_cx += (gdx / gdist) * push
                            raw_cy += (gdy / gdist) * push
                    cvx, cvy = self._steer_avoid_portals(slot_key, fx, fy, raw_cx, raw_cy)
                    clen = max(1.0, math.hypot(cvx, cvy))
                    cux, cuy = cvx / clen, cvy / clen
                    slot.set_move_keys_bg(
                        up=(cuy < -0.25),
                        down=(cuy > 0.25),
                        left=(cux < -0.25),
                        right=(cux > 0.25),
                    )
                    if (
                        d_chest > 320.0
                        and (gate_xy_c is None or math.hypot((fx + cux * 192.0) - gate_xy_c[0], (fy + cuy * 192.0) - gate_xy_c[1]) >= 160.0)
                        and (now - self._boss_last_dash_ts.get(slot_key, 0.0)) >= 1.5
                        and not self._is_point_near_portal(slot_key, fx + cux * 192.0, fy + cuy * 192.0, 165.0)
                    ):
                        self._boss_last_dash_ts[slot_key] = now
                        slot.tap_dash_bg()
                    self._boss_moving[slot_key] = True
                    return True
                else:
                    if self._boss_moving.get(slot_key, False):
                        slot.release_all_move_keys()
                        self._boss_moving[slot_key] = False
                    # CHỈ bấm Enter khi đã đứng sát Rương (<= 56px) VÀ chắc chắn gần Rương hơn Cổng Uyên (d_chest + 35 < d_gate)!
                    if (
                        d_gate > d_chest + 35.0
                        and now >= c_ready
                        and (now - self._uyen_chest_last_enter.get(slot_key, 0.0)) >= 2.8
                    ):
                        self._uyen_chest_last_enter[slot_key] = now
                        self._uyen_chest_pos[slot_key] = (c_ready, c_exp, ccx, ccy, c_tries + 1)
                        slot.tap_enter_bg()
                        QTimer.singleShot(220, slot.tap_escape_bg)
                        if c_tries == 0:
                            self._log_activity(
                                slot.display_name,
                                f"🎁 Uyên Khích: Đã tới đúng Rương c=({int(ccx//64)},{int(ccy//64)}) (cách Cổng {d_gate:.0f}px) -> mở rương!",
                            )
                    return True

        # --- Ưu tiên 1e-tide: SỰ KIỆN QUY KHƯ TRIỀU TỊCH (ưu tiên CAO HƠN Uyên Khích Pha 1 khi còn Khư Bảo d>0 hoặc đang cảnh báo rời bãi!) ---
        qk_entry = self._quy_khu_tide.get((slot_key, ch_lv.map_id)) if (ch_lv is not None and ch_lv.map_id >= 0) else None
        if qk_entry is not None and now < qk_entry[0]:
            qk = qk_entry[1]
            qk_ch = int(qk.get("channel", 0) or 0)
            qk_ch_ok = (qk_ch <= 0) or (ch_lv.channel > 0 and qk_ch == ch_lv.channel)
            if qk_ch_ok:
                t_phase = str(qk.get("tide_phase") or "dig")
                qk_cx, qk_cy = float(qk["cx"]), float(qk["cy"])
                qk_rad = max(832.0, float(qk.get("radius", 832.0)))
                qk_tx, qk_ty = int(qk.get("tx", 65)), int(qk.get("ty", 64))
                dig_mask = int(qk.get("dig_mask", 0) or 0)

                if t_phase == "dig" and dig_mask > 0:
                    # Pha 1: Triều rút -> Đào Khư Bảo (lưới 4x3 quanh tx,ty theo bitmask d=0..4095, tối đa 4/4 -> d tự về 0!)
                    # (Bỏ hoàn toàn pha né sóng rời bãi vì sát thương sóng rất thấp & chạy ra ngoài bãi trông giống bot!)
                    self._event_active_slots.add(slot_key)
                    self._yield_farm_to_activity(slot_key, slot, now, stop_gc=True)
                    qk_cands = []
                    for bit_k in range(12):
                        if not ((dig_mask >> bit_k) & 1):
                            continue
                        col_k = bit_k % 4
                        row_k = bit_k // 4
                        px_k = float(qk_tx - 7 + col_k * 5) * 64.0 + 32.0
                        py_k = float(qk_ty - 4 + row_k * 4) * 64.0 + 32.0
                        dk = math.hypot(px_k - fx, py_k - fy)
                        qk_cands.append((dk, bit_k, px_k, py_k))
                    qk_cands.sort(key=lambda x: x[0])
                    chosen_qk = self._desync_claim_target(
                        slot_key, ch_lv.map_id, "qk_dig", qk_cands, lambda x: x[1], ttl_sec=14.0
                    )
                    best_pt = (chosen_qk[1], chosen_qk[2], chosen_qk[3]) if chosen_qk is not None else None
                    best_pd = chosen_qk[0] if chosen_qk is not None else 1e9
                    if best_pt is not None:
                        bit_k, tx_k, ty_k = best_pt
                        if not self._desync_reaction_ready(slot_key, ch_lv.map_id, ("qk_dig", bit_k)):
                            return True
                        if now >= self._qk_logged_until.get(slot_key, 0.0):
                            self._qk_logged_until[slot_key] = now + 35.0
                            rem_spots = bin(dig_mask).count("1")
                            self._log_activity(
                                slot.display_name,
                                f"🐚 Quy Khư Triều Tịch: Triều rút -> tự đào Khư Bảo (còn {rem_spots} điểm trên bãi)!",
                            )
                        if best_pd > 65.0:
                            q_st = self._qk_stuck_pos.get(slot_key)
                            if q_st is None or math.hypot(fx - q_st[0], fy - q_st[1]) > 20.0:
                                self._qk_stuck_pos[slot_key] = (fx, fy, now)
                            elif now - q_st[2] >= 0.65:
                                sdir_q = -self._qk_sidestep_dir.get(slot_key, 1)
                                self._qk_sidestep_dir[slot_key] = sdir_q
                                ang_q = math.atan2(ty_k - fy, tx_k - fx) + sdir_q * (math.pi * 75.0 / 180.0)
                                self._qk_sidestep_until[slot_key] = (now + 0.95, math.cos(ang_q) * 140.0, math.sin(ang_q) * 140.0)
                                self._qk_stuck_pos[slot_key] = (fx, fy, now)
                            ss_q = self._qk_sidestep_until.get(slot_key)
                            if ss_q is not None and now < ss_q[0]:
                                rqx, rqy = ss_q[1], ss_q[2]
                            else:
                                self._qk_sidestep_until.pop(slot_key, None)
                                qk_ax, qk_ay = self._nav_step_target(
                                    int(ch_lv.map_id), fx, fy, tx_k, ty_k, portals=self._known_portals.get(int(ch_lv.map_id)), min_dist=200.0
                                )
                                rqx, rqy = qk_ax - fx, qk_ay - fy
                            qvx, qvy = self._steer_avoid_portals(slot_key, fx, fy, rqx, rqy)
                            qlen = max(1.0, math.hypot(qvx, qvy))
                            qux, quy = qvx / qlen, qvy / qlen
                            slot.set_move_keys_bg(
                                up=(quy < -0.25),
                                down=(quy > 0.25),
                                left=(qux < -0.25),
                                right=(qux > 0.25),
                            )
                            if (
                                best_pd > 340.0
                                and ss_q is None
                                and self._desync_dash_ready(slot_key, ch_lv.map_id, 1.5)
                                and not self._is_point_near_portal(slot_key, fx + qux * 192.0, fy + quy * 192.0, 165.0)
                            ):
                                self._desync_mark_dashed(slot_key, ch_lv.map_id, 1.5)
                                slot.tap_dash_bg()
                            self._boss_moving[slot_key] = True
                            return True
                        else:
                            # Đã đứng ngay điểm Khư Bảo (<= 65px) -> dừng WASD & bấm Enter đào (+ Escape sau 220ms chống mở khung chat!)
                            self._qk_stuck_pos.pop(slot_key, None)
                            self._qk_sidestep_until.pop(slot_key, None)
                            if self._boss_moving.get(slot_key, False):
                                slot.release_all_move_keys()
                                self._boss_moving[slot_key] = False
                            if (now - self._qk_last_enter_ts.get(slot_key, 0.0)) >= 2.2:
                                self._qk_last_enter_ts[slot_key] = now
                                slot.tap_enter_bg()
                                QTimer.singleShot(220, slot.tap_escape_bg)
                            return True

                elif t_phase == "monsters":
                    # Pha 3: Triều lên — Hải Thú tràn bờ (kể cả Quy Khư Triều Thú Vương) -> tự quay lại vùng bãi & bật đánh!
                    self._event_active_slots.add(slot_key)
                    self._yield_farm_to_activity(slot_key, slot, now, stop_gc=False)
                    dist_m = math.hypot(qk_cx - fx, qk_cy - fy)
                    if now >= self._qk_logged_until.get(slot_key, 0.0):
                        self._qk_logged_until[slot_key] = now + 45.0
                        self._log_activity(
                            slot.display_name,
                            "🌊 Quy Khư Triều Tịch: Triều lên (Hải Thú tràn bờ) -> tự vào bãi đánh Hải Thú!",
                        )
                    if dist_m > 380.0:
                        mvx_t, mvy_t = self._steer_avoid_portals(slot_key, fx, fy, qk_cx - fx, qk_cy - fy)
                        mlen_t = max(1.0, math.hypot(mvx_t, mvy_t))
                        mux_t, muy_t = mvx_t / mlen_t, mvy_t / mlen_t
                        slot.set_move_keys_bg(
                            up=(muy_t < -0.25),
                            down=(muy_t > 0.25),
                            left=(mux_t < -0.25),
                            right=(mux_t > 0.25),
                        )
                        self._boss_moving[slot_key] = True
                        return True
                    elif self._boss_moving.get(slot_key, False):
                        slot.release_all_move_keys()
                        self._boss_moving[slot_key] = False

        uk_entry = (
            None
            if skip_uyen_khich
            else (self._uyen_khich.get((slot_key, ch_lv.map_id)) if (ch_lv is not None and ch_lv.map_id >= 0) else None)
        )
        if uk_entry is not None and now < uk_entry[0]:
            uk = uk_entry[1]
            uk_ch = int(uk.get("channel", 0) or 0)
            # CHỈ chạy Uyên Khích khi gói 0x7b của CHÍNH acc này có chuỗi meta thực (r=... / c=...) -> 100% chống nhầm kênh (kể cả khi đứng Khu 1 mà Uyên Khích ở Khu khác)!
            uk_has_live_meta = bool((uk.get("meta") or "").strip())
            ch_ok = uk_has_live_meta and ((uk_ch <= 0) or (ch_lv.channel > 0 and uk_ch == ch_lv.channel))
            uk_cx, uk_cy = float(uk["cx"]), float(uk["cy"])
            if ch_ok:
                self._event_active_slots.add(slot_key)
                self._yield_farm_to_activity(slot_key, slot, now, stop_gc=False)
                stage_g = int(uk.get("stage_g", 1) or 1)
                boss_up = (stage_g == 2) or (now < self._uyen_boss_up.get(ch_lv.map_id, 0.0))
                if boss_up:
                    # Pha 2: Tụ toàn bộ các acc bằng KPM2 A* + Dash áp sát Boss Khích Nhãn Yêu (<= 180px)!
                    bx_uk, by_uk = uk_cx, uk_cy
                    rb_u = self._recent_boss_pos.get(slot_key)
                    if rb_u is not None and now < rb_u[0] and math.hypot(rb_u[1] - uk_cx, rb_u[2] - uk_cy) <= 1000.0:
                        bx_uk, by_uk = float(rb_u[1]), float(rb_u[2])
                    uk_ox, uk_oy = self._desync_offset(slot_key, int(ch_lv.map_id), "uk_boss", max_r=80.0)
                    bx_uk += uk_ox
                    by_uk += uk_oy
                    d_ub = math.hypot(bx_uk - fx, by_uk - fy)
                    if now >= self._uyen_logged_until.get(slot_key, 0.0):
                        self._uyen_logged_until[slot_key] = now + 45.0
                        self._log_activity(
                            slot.display_name,
                            f"🌀 Uyên Khích ({uk.get('map_name', '')}): Pha 2 — tụ đánh Boss Khích Nhãn Yêu!",
                        )
                    if d_ub > 180.0:
                        ub_ax, ub_ay = self._nav_step_target(
                            int(ch_lv.map_id), fx, fy, bx_uk, by_uk, portals=self._known_portals.get(int(ch_lv.map_id)), min_dist=220.0
                        )
                        uvx, uvy = self._steer_avoid_portals(slot_key, fx, fy, ub_ax - fx, ub_ay - fy)
                        ulen = max(1.0, math.hypot(uvx, uvy))
                        uux, uuy = uvx / ulen, uvy / ulen
                        slot.set_move_keys_bg(
                            up=(uuy < -0.25),
                            down=(uuy > 0.25),
                            left=(uux < -0.25),
                            right=(uux > 0.25),
                        )
                        if (
                            d_ub > 320.0
                            and self._desync_dash_ready(slot_key, int(ch_lv.map_id), 1.3)
                            and not self._is_point_near_portal(slot_key, fx + uux * 192.0, fy + uuy * 192.0, 165.0)
                        ):
                            self._desync_mark_dashed(slot_key, int(ch_lv.map_id), 1.3)
                            slot.tap_dash_bg()
                        self._boss_moving[slot_key] = True
                        return True
                elif stage_g == 1:
                    # Pha 1: Chia đều mỗi acc đứng cố định 1 khe nứt KHẢ DỤNG;
                    # NHƯNG luôn kiểm tra chiều dài đường đi KPM2 thực tế (estimate_path_cost):
                    # nếu khe được chia bị tường kín chặn HOẶC phải vòng tường quá xa (> 2200px & > 2× khe gần nhất)
                    # -> tự động đổi ngay sang khe gần nhất có đường thông thoáng, không bao giờ cố chấp đâm tường!
                    uk_mid = int(ch_lv.map_id)
                    uk_portals = self._known_portals.get(uk_mid)
                    raw_rifts = [
                        (float(rtx) * 64.0 + 32.0, float(rty) * 64.0 + 32.0)
                        for (rtx, rty, ract) in (uk.get("rifts") or [])
                        if ract == 1
                    ]
                    if not raw_rifts:
                        raw_rifts = [(uk_cx, uk_cy)]
                    scored_rifts: List[Tuple[float, int, float, float]] = []
                    for idx_rf, (rrx, rry) in enumerate(raw_rifts):
                        pcost = self._nav_grid.estimate_path_cost(
                            uk_mid, fx, fy, rrx, rry, portals=uk_portals, max_nodes=4500
                        )
                        if pcost is not None:
                            scored_rifts.append((float(pcost), idx_rf, rrx, rry))
                    if scored_rifts:
                        best_by_path = min(scored_rifts, key=lambda x: x[0])
                        pref_idx = int(parsed_chk[1]) % len(raw_rifts)
                        pref_match = next((x for x in scored_rifts if x[1] == pref_idx), None)
                        if (
                            pref_match is not None
                            and (pref_match[0] <= 2200.0 or pref_match[0] <= best_by_path[0] * 2.0)
                        ):
                            chosen_rf = pref_match
                        else:
                            chosen_rf = best_by_path
                        ridx, rx_home, ry_home = chosen_rf[1], chosen_rf[2], chosen_rf[3]
                    else:
                        ridx = int(parsed_chk[1]) % len(raw_rifts)
                        rx_home, ry_home = raw_rifts[ridx]

                    r_ox, r_oy = self._desync_offset(slot_key, uk_mid, f"uk_r{ridx}", max_r=95.0)
                    tx_r, ty_r = rx_home + r_ox, ry_home + r_oy
                    if uk_mid > 0 and self._nav_grid.is_tile_blocked(uk_mid, int(tx_r) // 64, int(ty_r) // 64, uk_portals):
                        tx_r, ty_r = rx_home, ry_home
                    stop_uk_r = 210.0

                    # Khi đã đứng tại bãi khe của mình (<= 380px): áp sát nhẹ quái sống quanh khe (<= 440px) để tích đủ 15 yêu thú!
                    if math.hypot(rx_home - fx, ry_home - fy) <= 380.0:
                        mobs_rec = self._slot_nearby_mobs.get(slot_key)
                        live_mobs = (
                            [m for m in mobs_rec[1] if int(m.get("hp", 0)) > 0]
                            if (mobs_rec is not None and (now - mobs_rec[0]) <= 3.0)
                            else []
                        )
                        near_r_mobs = [
                            m for m in live_mobs
                            if math.hypot(float(m["x"]) - rx_home, float(m["y"]) - ry_home) <= 440.0
                        ]
                        if near_r_mobs:
                            m_best = min(near_r_mobs, key=lambda m: math.hypot(float(m["x"]) - fx, float(m["y"]) - fy))
                            if math.hypot(float(m_best["x"]) - fx, float(m_best["y"]) - fy) > 180.0:
                                tx_r, ty_r = float(m_best["x"]), float(m_best["y"])
                                stop_uk_r = 155.0

                    d_tr = math.hypot(tx_r - fx, ty_r - fy)
                    if now >= self._uyen_logged_until.get(slot_key, 0.0):
                        self._uyen_logged_until[slot_key] = now + 60.0
                        prog_s = str(uk.get("progress_str") or uk.get("status") or "")
                        self._log_activity(
                            slot.display_name,
                            f"🌀 Uyên Khích ({uk.get('map_name', '')}): Pha 1 — giữ khe #{ridx + 1}/{len(raw_rifts)} ({prog_s})",
                        )
                    if d_tr > stop_uk_r:
                        ur_ax, ur_ay = self._nav_step_target(
                            uk_mid, fx, fy, tx_r, ty_r, portals=uk_portals, min_dist=48.0
                        )
                        if math.hypot(ur_ax - fx, ur_ay - fy) < 8.0:
                            if self._boss_moving.get(slot_key, False):
                                slot.release_all_move_keys()
                                self._boss_moving[slot_key] = False
                            return True
                        rvx, rvy = self._steer_avoid_portals(slot_key, fx, fy, ur_ax - fx, ur_ay - fy)
                        rlen = max(1.0, math.hypot(rvx, rvy))
                        rux, ruy = rvx / rlen, rvy / rlen
                        slot.set_move_keys_bg(
                            up=(ruy < -0.25),
                            down=(ruy > 0.25),
                            left=(rux < -0.25),
                            right=(rux > 0.25),
                        )
                        if (
                            d_tr > 340.0
                            and self._desync_dash_ready(slot_key, int(ch_lv.map_id), 1.45)
                            and not self._is_point_near_portal(slot_key, fx + rux * 192.0, fy + ruy * 192.0, 165.0)
                        ):
                            self._desync_mark_dashed(slot_key, int(ch_lv.map_id), 1.45)
                            slot.tap_dash_bg()
                        self._boss_moving[slot_key] = True
                        return True
                    elif self._boss_moving.get(slot_key, False):
                        slot.release_all_move_keys()
                        self._boss_moving[slot_key] = False

        # --- Ưu tiên 1f: SỰ KIỆN HƯ KHÔNG LIỆT PHÙNG (tự chạy vào vòng <= 200px quanh khe đang mở & tự chuyển khe tiếp theo khi đóng!) ---
        lp_entry = self._liet_phung.get((slot_key, ch_lv.map_id)) if (ch_lv is not None and ch_lv.map_id >= 0) else None
        if lp_entry is not None and now < lp_entry[0]:
            lp = lp_entry[1]
            lp_ch = int(lp.get("channel", 0) or 0)
            lp_ch_ok = (lp_ch <= 0) or (ch_lv.channel > 0 and lp_ch == ch_lv.channel)
            stabs_lp = lp.get("stabilities") or []
            has_open_rift = (not stabs_lp) or any(int(s) > 0 for s in stabs_lp)
            if lp_ch_ok and has_open_rift:
                lp_ox, lp_oy = self._desync_offset(slot_key, ch_lv.map_id, "lp", max_r=110.0)
                lp_cx, lp_cy = float(lp["cx"]) + lp_ox, float(lp["cy"]) + lp_oy
                dist_lp = math.hypot(lp_cx - fx, lp_cy - fy)
                self._event_active_slots.add(slot_key)
                self._yield_farm_to_activity(slot_key, slot, now, stop_gc=(dist_lp <= 200.0))
                if dist_lp > 200.0:
                    if not self._desync_reaction_ready(slot_key, ch_lv.map_id, ("lp", lp.get("tx"), lp.get("ty"))):
                        return True
                    if now >= self._lp_logged_until.get(slot_key, 0.0):
                        self._lp_logged_until[slot_key] = now + 45.0
                        self._log_activity(
                            slot.display_name,
                            f"🌀 Hư Không Liệt Phùng ({lp.get('map_name', '')}): đang chạy tới khe ({lp.get('tx')},{lp.get('ty')}) · {lp.get('status', '')}",
                        )
                    # Dùng sơ đồ KPM2 (NavGrid A*) vạch đường mượt qua đảo nổi / tường tĩnh & chỉ né lõi cổng 145px
                    aim_lp_x, aim_lp_y = lp_cx, lp_cy
                    if dist_lp > 240.0:
                        wp_lp = self._nav_grid.find_next_waypoint(
                            ch_lv.map_id,
                            fx,
                            fy,
                            lp_cx,
                            lp_cy,
                            portals=self._known_portals.get(ch_lv.map_id),
                            max_nodes=1400,
                        )
                        if wp_lp is not None:
                            aim_lp_x, aim_lp_y = float(wp_lp[0]), float(wp_lp[1])
                    # Chống kẹt vật cản: di chuyển < 20px sau 0.6s -> tự lách vòng ±75° trong 1.0s
                    lp_st = self._lp_stuck_pos.get(slot_key)
                    if lp_st is None or math.hypot(fx - lp_st[0], fy - lp_st[1]) > 20.0:
                        self._lp_stuck_pos[slot_key] = (fx, fy, now)
                    elif now - lp_st[2] >= 0.60:
                        sdir_lp = -self._lp_sidestep_dir.get(slot_key, 1)
                        self._lp_sidestep_dir[slot_key] = sdir_lp
                        ang_lp = math.atan2(aim_lp_y - fy, aim_lp_x - fx) + sdir_lp * (math.pi * 75.0 / 180.0)
                        self._lp_sidestep_until[slot_key] = (
                            now + 1.0,
                            math.cos(ang_lp) * 140.0,
                            math.sin(ang_lp) * 140.0,
                        )
                        self._lp_stuck_pos[slot_key] = (fx, fy, now)

                    ss_lp = self._lp_sidestep_until.get(slot_key)
                    if ss_lp is not None and now < ss_lp[0]:
                        raw_vx, raw_vy = ss_lp[1], ss_lp[2]
                    else:
                        self._lp_sidestep_until.pop(slot_key, None)
                        raw_vx, raw_vy = aim_lp_x - fx, aim_lp_y - fy
                    lvx, lvy = self._steer_avoid_portals(slot_key, fx, fy, raw_vx, raw_vy)
                    llen = max(1.0, math.hypot(lvx, lvy))
                    lux, luy = lvx / llen, lvy / llen
                    slot.set_move_keys_bg(
                        up=(luy < -0.25),
                        down=(luy > 0.25),
                        left=(lux < -0.25),
                        right=(lux > 0.25),
                    )
                    if (
                        dist_lp > 320.0
                        and ss_lp is None
                        and self._desync_dash_ready(slot_key, ch_lv.map_id, 1.35)
                        and not self._is_point_near_portal(slot_key, fx + lux * 192.0, fy + luy * 192.0, 165.0)
                    ):
                        self._desync_mark_dashed(slot_key, ch_lv.map_id, 1.35)
                        slot.tap_dash_bg()
                    self._boss_moving[slot_key] = True
                    return True
                else:
                    # Đã đứng gọn trong vòng 4 ô (<= 200px) -> giữ vị trí quanh khe để trừ -1%/s & đánh Liệt Ma, tránh Farm Quái kéo đi xa!
                    self._lp_stuck_pos.pop(slot_key, None)
                    self._lp_sidestep_until.pop(slot_key, None)
                    if self._boss_moving.get(slot_key, False):
                        slot.release_all_move_keys()
                        self._boss_moving[slot_key] = False
                    if not want_loot:
                        return True

        # --- Ưu tiên 1g: SỰ KIỆN ĐOẠT XÁ TÀ TU (etype=0x10: tự tới doanh trại, dọn 3 đợt Tà Tu Nguyên Anh & bám sát hạ Tà Tu Thủ Lĩnh!) ---
        dx_entry = self._doat_xa.get((slot_key, ch_lv.map_id)) if (ch_lv is not None and ch_lv.map_id >= 0) else None
        if dx_entry is not None and now < dx_entry[0]:
            dx_ev = dx_entry[1]
            dx_ch = int(dx_ev.get("channel", 0) or 0)
            dx_ch_ok = (dx_ch <= 0) or (ch_lv.channel > 0 and dx_ch == ch_lv.channel)
            dx_phase = int(dx_ev.get("phase", 0))
            dx_rem = int(dx_ev.get("rem_sec", 0))
            if dx_ch_ok and (dx_phase == 2 or (dx_phase == 1 and dx_rem <= 35)):
                dx_is_leader = bool(dx_ev.get("is_leader", False))
                dx_ox, dx_oy = self._desync_offset(
                    slot_key,
                    ch_lv.map_id,
                    "dx_boss" if dx_is_leader else "dx_camp",
                    max_r=90.0 if dx_is_leader else 125.0,
                )
                dx_tx = float(dx_ev["cx"]) + dx_ox
                dx_ty = float(dx_ev["cy"]) + dx_oy
                stop_r_dx = 165.0 if dx_is_leader else 210.0

                if dx_phase == 2 and not dx_is_leader and math.hypot(dx_tx - fx, dx_ty - fy) <= 360.0:
                    mobs_dx = self._slot_nearby_mobs.get(slot_key)
                    if mobs_dx is not None and (now - mobs_dx[0]) < 5.0 and mobs_dx[1]:
                        best_m_dx = None
                        best_md_dx = 1e9
                        for m_d in mobs_dx[1]:
                            mx_d, my_d = float(m_d.get("x", 0.0)), float(m_d.get("y", 0.0))
                            if math.hypot(mx_d - float(dx_ev["cx"]), my_d - float(dx_ev["cy"])) <= 520.0:
                                dm_d = math.hypot(mx_d - fx, my_d - fy)
                                if dm_d < best_md_dx:
                                    best_md_dx = dm_d
                                    best_m_dx = (mx_d, my_d)
                        if best_m_dx is not None and best_md_dx > 180.0:
                            dx_tx, dx_ty = best_m_dx
                            stop_r_dx = 155.0

                dist_dx = math.hypot(dx_tx - fx, dx_ty - fy)
                self._event_active_slots.add(slot_key)
                self._yield_farm_to_activity(slot_key, slot, now, stop_gc=(dist_dx <= stop_r_dx))
                if now >= self._dx_logged_until.get(slot_key, 0.0):
                    self._dx_logged_until[slot_key] = now + 40.0
                    st_lbl = str(dx_ev.get("status") or (f"sắp mở còn {dx_rem}s" if dx_phase == 1 else "đang diễn ra"))
                    self._log_activity(
                        slot.display_name,
                        f"👹 Đoạt Xá Tà Tu ({dx_ev.get('map_name', '')}): {st_lbl} -> tự tham chiến!",
                    )
                if dist_dx > stop_r_dx:
                    if not self._desync_reaction_ready(slot_key, ch_lv.map_id, ("dx", dx_ev.get("tx"), dx_ev.get("ty"), dx_is_leader)):
                        return True
                    aim_dx, aim_dy = dx_tx, dx_ty
                    if dist_dx > 260.0:
                        wp_dx = self._nav_grid.find_next_waypoint(
                            ch_lv.map_id,
                            fx,
                            fy,
                            dx_tx,
                            dx_ty,
                            portals=self._known_portals.get(ch_lv.map_id),
                            max_nodes=1200,
                        )
                        if wp_dx is not None:
                            aim_dx, aim_dy = float(wp_dx[0]), float(wp_dx[1])
                    dx_st = self._dx_stuck_pos.get(slot_key)
                    if dx_st is None or math.hypot(fx - dx_st[0], fy - dx_st[1]) > 20.0:
                        self._dx_stuck_pos[slot_key] = (fx, fy, now)
                    elif now - dx_st[2] >= 0.65:
                        sdir_dx = -self._dx_sidestep_dir.get(slot_key, 1)
                        self._dx_sidestep_dir[slot_key] = sdir_dx
                        ang_dx = math.atan2(aim_dy - fy, aim_dx - fx) + sdir_dx * (math.pi * 78.0 / 180.0)
                        self._dx_sidestep_until[slot_key] = (
                            now + 1.0,
                            math.cos(ang_dx) * 140.0,
                            math.sin(ang_dx) * 140.0,
                        )
                        self._dx_stuck_pos[slot_key] = (fx, fy, now)

                    ss_dx = self._dx_sidestep_until.get(slot_key)
                    if ss_dx is not None and now < ss_dx[0]:
                        raw_vx, raw_vy = ss_dx[1], ss_dx[2]
                    else:
                        self._dx_sidestep_until.pop(slot_key, None)
                        raw_vx, raw_vy = aim_dx - fx, aim_dy - fy
                    dvx, dvy = self._steer_avoid_portals(slot_key, fx, fy, raw_vx, raw_vy)
                    dlen = max(1.0, math.hypot(dvx, dvy))
                    dux, duy = dvx / dlen, dvy / dlen
                    slot.set_move_keys_bg(
                        up=(duy < -0.25),
                        down=(duy > 0.25),
                        left=(dux < -0.25),
                        right=(dux > 0.25),
                    )
                    if (
                        dist_dx > 360.0
                        and ss_dx is None
                        and self._desync_dash_ready(slot_key, ch_lv.map_id, 1.4)
                        and not self._is_point_near_portal(slot_key, fx + dux * 192.0, fy + duy * 192.0, 165.0)
                    ):
                        self._desync_mark_dashed(slot_key, ch_lv.map_id, 1.4)
                        slot.tap_dash_bg()
                    self._boss_moving[slot_key] = True
                    return True
                else:
                    self._dx_stuck_pos.pop(slot_key, None)
                    self._dx_sidestep_until.pop(slot_key, None)
                    if self._boss_moving.get(slot_key, False):
                        slot.release_all_move_keys()
                        self._boss_moving[slot_key] = False
                    if not want_loot:
                        return True
        return False
