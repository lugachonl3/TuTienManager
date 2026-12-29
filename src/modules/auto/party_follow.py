"""Tổ Đội, Theo Đội Trưởng, Hồi Sinh, Dịch Chuyển & Watchdog mixin for AutoHelperModule (Giai Đoạn 3C)."""
from __future__ import annotations
from diag_logger import log_suppressed

import json
import math
import random
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QInputDialog

from boss_catalog import MAP_ID_TO_NAME
from packet_decoder import CharacterState, encode_zigzag_varint


class PartyFollowMixin:
    def handle_self_death(self, group_idx: int, slot_idx: int, slot_key: str, is_dead: bool) -> None:
        self._slot_dead[slot_key] = bool(is_dead)
        if slot_key == self.get_leader_slot_key():
            self._leader_dead = is_dead
        if not is_dead:
            self._revive_pending.discard(slot_key)
            self._farm_revive_gen[slot_key] = self._farm_revive_gen.get(slot_key, 0) + 1
            rev_ts_map = getattr(self, "_just_revived_ts", None)
            if rev_ts_map is None:
                rev_ts_map = {}
                self._just_revived_ts = rev_ts_map
            rev_ts_map[slot_key] = time.monotonic()
            in_boss_now = slot_key in self._boss_auto_engaged
            if in_boss_now:
                repost_map = getattr(self, "_ranged_repost_mode", None)
                if repost_map is not None:
                    repost_map[slot_key] = "back"
            if self._farm_revive_attempts.pop(slot_key, 0) > 0:
                self._farm_revive_last_ts.pop(slot_key, None)
                sl_ok = self._get_slot_widget(group_idx, slot_idx)
                lbl_ok = sl_ok.display_name if sl_ok else slot_key
                if in_boss_now:
                    self._log_activity(lbl_ok, "♻ Đã tự hồi sinh — lùi tầm an toàn & tiếp tục ⚔ Đánh Boss!")
                else:
                    self._log_activity(lbl_ok, "♻ Đã tự hồi sinh — tiếp tục 🌀 Farm quái!")
            return

        sc = self._slot_cfg(slot_key)
        want_revive = bool(sc.get("revive", False))
        want_farm = bool(sc.get("farm_mob", False))
        if not want_revive and not want_farm:
            return

        # Dừng phím di chuyển ngay khi nhân vật tử vong
        slot = self._get_slot_widget(group_idx, slot_idx)
        if slot is not None and slot.is_open:
            slot.release_all_move_keys()
            self._boss_moving[slot_key] = False

        now = time.monotonic()
        # Chống hồi sinh kép khi server gửi 2 gói self_dead=True sát nhau (mở khóa ngay khi self_dead=False hoặc sau 3.5s)
        if slot_key in self._revive_pending and (now - self._last_revive_ts.get(slot_key, 0.0)) < 3.5:
            return
        if now - self._last_revive_ts.get(slot_key, 0.0) < 2.2:
            return
        self._last_revive_ts[slot_key] = now
        self._revive_pending.add(slot_key)

        delay_ms = int(self.cfg.get("revive_delay_ms", 200))
        if want_farm:
            self._farm_revive_attempts[slot_key] = self._farm_revive_attempts.get(slot_key, 0) + 1
            self._farm_revive_last_ts[slot_key] = now
            attempt_no = self._farm_revive_attempts[slot_key]
            gen_no = self._farm_revive_gen.get(slot_key, 0) + 1
            self._farm_revive_gen[slot_key] = gen_no
        else:
            attempt_no = 0
            gen_no = 0

        def _do_revive() -> None:
            sl = self._get_slot_widget(group_idx, slot_idx)
            if sl is not None and sl.is_open:
                sl.send_ws_bytes(b"\x0e\x02")
                if want_farm and attempt_no > 0:
                    QTimer.singleShot(
                        4000,
                        lambda g=group_idx, s=slot_idx, k=slot_key, a=attempt_no, gn=gen_no: self._check_farm_revive_result(
                            g, s, k, a, gn
                        ),
                    )

        QTimer.singleShot(delay_ms, _do_revive)


    def _check_farm_revive_result(
        self, group_idx: int, slot_idx: int, slot_key: str, attempt_no: int, gen_no: int = 0
    ) -> None:
        """Kiểm tra sau 4.0s gửi lệnh hồi sinh cho Farm quái: bỏ qua timer cũ (khác gen); chỉ tắt sau 3 lần thất bại liên tiếp."""
        if gen_no > 0 and gen_no != self._farm_revive_gen.get(slot_key, 0):
            return
        if not self._slot_dead.get(slot_key, False):
            return
        sc_chk = self._slot_cfg(slot_key)
        if not sc_chk.get("farm_mob", False):
            return
        if attempt_no < 3:
            # Thử lại thêm lần nữa đề phòng hồi chiêu hồi sinh / lag mạng
            self._revive_pending.discard(slot_key)
            self._last_revive_ts[slot_key] = 0.0
            self.handle_self_death(group_idx, slot_idx, slot_key, True)
        else:
            self._disable_farm_mob_no_stones(
                group_idx,
                slot_idx,
                slot_key,
                reason="Không thể hồi sinh sau 3 lần thử (hết linh thạch / Hoàn Hồn Phù)",
            )


    def handle_revive_no_stones(self, group_idx: int, slot_idx: int, slot_key: str) -> None:
        """Nhận RECV 0x51 báo không đủ / hết linh thạch khi đang chết hoặc vừa nhấn hồi sinh -> tắt Farm quái ngay."""
        sc_chk = self._slot_cfg(slot_key)
        if not sc_chk.get("farm_mob", False):
            return
        now = time.monotonic()
        recently_tried = (now - self._farm_revive_last_ts.get(slot_key, 0.0)) <= 6.0
        if self._slot_dead.get(slot_key, False) or recently_tried:
            self._disable_farm_mob_no_stones(
                group_idx,
                slot_idx,
                slot_key,
                reason="Hết linh thạch để hồi sinh",
            )


    def _disable_farm_mob_no_stones(self, group_idx: int, slot_idx: int, slot_key: str, reason: str) -> None:
        """Tắt riêng chức năng 🌀 Farm quái khi hết linh thạch hồi sinh (giữ nguyên auto của game)."""
        sc = self._slot_cfg(slot_key)
        if not sc.get("farm_mob", False):
            return
        sc["farm_mob"] = False
        self._farm_revive_attempts.pop(slot_key, None)
        self._farm_revive_last_ts.pop(slot_key, None)
        self._farm_target_eid.pop(slot_key, None)
        self._farm_visited.pop(slot_key, None)
        self._farm_engaged_until.pop(slot_key, None)
        self._farm_anchor.pop(slot_key, None)

        # Đồng bộ lại ô checkbox trên giao diện Auto (không chạm vào auto chiến đấu H của game)
        self._updating_ui = True
        try:
            if group_idx == self.context._get_current_group_index() and 0 <= slot_idx < len(self._slot_rows):
                r = self._slot_rows[slot_idx]
                if "farm_mob" in r:
                    r["farm_mob"].setChecked(False)
        finally:
            self._updating_ui = False
        self.context.save_module_config(self.module_id, self.cfg)

        slot = self._get_slot_widget(group_idx, slot_idx)
        label = slot.display_name if slot else slot_key
        if slot is not None and slot.is_open:
            slot.release_all_move_keys()
            self._boss_moving[slot_key] = False

        self._log_activity(label, f"⚠ {reason} → Đã tự TẮT Farm quái (giữ nguyên auto của game).")
        self.context.show_toast(
            f"⚠ Tắt Farm: {label}",
            f"{reason}. Đã tự tắt Farm quái, auto của game vẫn giữ nguyên.",
            accent_color="#d29922",
            timeout_ms=9000,
        )


    def handle_ws_activity(self, slot_key: str) -> None:
        self._slot_last_ws_ts[slot_key] = time.monotonic()


    def handle_ws_disconnected(self, group_idx: int, slot_idx: int, slot_key: str) -> None:
        """Phát hiện mất kết nối WebSocket (rớt mạng / cập nhật / bảo trì) -> tự tải lại & đăng nhập lại."""
        slot = self._get_slot_widget(group_idx, slot_idx)
        if slot is None or not slot.is_open or slot_key not in self._slot_was_in_world:
            return
        ch = self._slot_char.get(slot_key)
        sc_dc = self._slot_cfg(slot_key)
        want_farm_dc = bool(sc_dc.get("farm_mob", False))
        if (ch and ch.auto_combat) or want_farm_dc:
            self._auto_combat_before_dc.add(slot_key)
        # Dọn sạch trạng thái tạm trước lúc rớt mạng để sau khi tải lại '🌀 Farm quái' tiếp tục chạy ngay không bị kẹt chết/mục tiêu cũ
        self._slot_dead.pop(slot_key, None)
        self._revive_pending.discard(slot_key)
        self._farm_revive_attempts.pop(slot_key, None)
        self._farm_revive_last_ts.pop(slot_key, None)
        self._slot_nearby_mobs.pop(slot_key, None)
        self._farm_target_eid.pop(slot_key, None)
        self._farm_visited.pop(slot_key, None)
        self._slot_was_in_world.discard(slot_key)
        label = slot.display_name
        extra = " — đang hẹn tự tải lại & đăng nhập..." if slot.auto_login else ""
        self._log_activity(label, f"🔌 Mất kết nối máy chủ{extra}")
        self.context.show_toast(
            f"🔌 Mất kết nối: {label}",
            f"WebSocket đã ngắt (rớt mạng / bảo trì){extra}",
            accent_color="#f85149",
            timeout_ms=8000,
        )
        if slot.auto_login:
            slot.schedule_auto_reconnect("Mất kết nối máy chủ / Bảo trì")


    def get_party_member_slot_keys(self) -> Set[str]:
        """Trả về tập slot_key của các nhân vật THỰC SỰ đang trong tổ đội của Đội trưởng (theo 0x68)."""
        leader_key = self.get_leader_slot_key()
        pstate = self._last_party_state.get(leader_key)
        if not pstate:
            # Fallback: lấy từ bất kỳ slot nào có chung leader
            for ps in self._last_party_state.values():
                if ps and ps.get("members"):
                    pstate = ps
                    break
        if not pstate:
            return set()
        member_names = {m["name"].strip().lower() for m in pstate.get("members", []) if m.get("name")}
        result: Set[str] = set()
        for g_i, gw in enumerate(self.context.get_groups()):
            for s_i, sl in enumerate(gw.slots):
                if not sl.is_open:
                    continue
                sk = f"G{g_i + 1}S{s_i + 1}"
                ch = self._slot_char.get(sk)
                ch_name = ch.name.strip().lower() if ch and ch.name else ""
                if sl.display_name.strip().lower() in member_names or (ch_name and ch_name in member_names):
                    result.add(sk)
        return result


    def check_ws_heartbeats(self, timeout_sec: float = 50.0) -> None:
        """Kiểm tra gói tim WebSocket: nếu acc đang trong game mà im lặng > timeout_sec -> coi như rớt mạng."""
        now = time.monotonic()
        for sk in list(self._slot_was_in_world):
            last_ts = self._slot_last_ws_ts.get(sk, 0.0)
            if last_ts > 0.0 and (now - last_ts) >= timeout_sec:
                parsed = self._parse_slot_key(sk)
                if parsed is not None:
                    self.handle_ws_disconnected(parsed[0], parsed[1], sk)


    def handle_watchdog_potion(self, group_idx: int, slot_idx: int, slot_key: str, msg: str) -> None:
        """Watchdog thụ động: báo Toast vàng khi 1 acc hết đan hồi máu/linh lực (cooldown 60s)."""
        now = time.monotonic()
        if now - self._watchdog_potion_alert_ts.get(slot_key, 0.0) < 60.0:
            return
        self._watchdog_potion_alert_ts[slot_key] = now
        slot = self._get_slot_widget(group_idx, slot_idx)
        label = slot.display_name if slot else slot_key
        self._log_activity(label, f"🧪 Watchdog: {msg}")
        self.personal_notice_ready.emit(slot_key, f"🧪 Hết đan · {label}", msg, "warn")
        self.context.show_toast(
            f"🧪 Cạn thuốc · {label}",
            msg,
            accent_color="#f85149",
            timeout_ms=8000,
        )


    def handle_watchdog_login_stage(self, group_idx: int, slot_idx: int, slot_key: str, stage: str) -> None:
        """Watchdog thụ động: phát hiện acc đang chơi bị văng về màn hình đăng nhập (0x40)."""
        if stage == "in_world":
            self._slot_was_in_world.add(slot_key)
        elif stage == "login_ready" and slot_key in self._slot_was_in_world:
            self._slot_was_in_world.discard(slot_key)
            slot = self._get_slot_widget(group_idx, slot_idx)
            label = slot.display_name if slot else slot_key
            extra = " (đang tự đăng nhập lại...)" if (slot and slot.auto_login) else ""
            self._log_activity(label, f"⚠ Watchdog: vừa văng về màn hình đăng nhập{extra}")
            self.context.show_toast(
                f"⚠ Văng phiên: {label}",
                f"Tài khoản vừa rớt về màn hình đăng nhập{extra}",
                accent_color="#f85149",
                timeout_ms=9000,
            )


    def handle_party_state(
        self,
        group_idx: int,
        slot_idx: int,
        slot_key: str,
        party_state: dict,
        my_pid: int,
    ) -> None:
        if my_pid > 0:
            self._slot_pids[slot_key] = my_pid
        prev_pstate = self._last_party_state.get(slot_key)
        prev_ldr = int(prev_pstate.get("leader_id", -1)) if prev_pstate else -1
        prev_cnt = len(prev_pstate.get("members", [])) if prev_pstate else -1
        self._last_party_state[slot_key] = party_state
        members = party_state.get("members", [])
        leader_id = party_state.get("leader_id", -1)
        if leader_id != prev_ldr or len(members) != prev_cnt:
            self._update_party_form_button_label()
            if leader_id != prev_ldr:
                self.refresh_slots()
            self._emit_transfer_candidates()

        # Đồng bộ map_id & channel realtime từ 0x68 cho cả Đội trưởng và các thành viên đang mở trong tool
        groups = self.context.get_groups()
        name_to_slot_key: Dict[str, str] = {}
        for g_i, gw in enumerate(groups):
            for s_i, sl in enumerate(gw.slots):
                if sl.is_open and sl.display_name:
                    name_to_slot_key[sl.display_name.strip().lower()] = f"G{g_i + 1}S{s_i + 1}"

        for m in members:
            if m["pid"] == leader_id:
                self._leader_dead = bool(m["is_dead"] or m["hp"] <= 0)
            if my_pid > 0 and m["pid"] == my_pid:
                if m["is_dead"]:
                    self.handle_self_death(group_idx, slot_idx, slot_key, True)
                elif m["hp"] > 0 and self._slot_dead.get(slot_key, False):
                    self.handle_self_death(group_idx, slot_idx, slot_key, False)
                ch_self = self._slot_char.get(slot_key)
                if ch_self is None:
                    ch_self = CharacterState(name=m["name"])
                    self._slot_char[slot_key] = ch_self
                if m["map_id"] >= 0:
                    ch_self.map_id = m["map_id"]
                    ch_self.map_name = MAP_ID_TO_NAME.get(m["map_id"], f"Map #{m['map_id']}")
                if 1 <= m["channel"] <= 65:
                    ch_self.channel = m["channel"]
            # Cập nhật map_id / channel vào _slot_char theo tên nhân vật đang mở khớp
            matched_key = name_to_slot_key.get(m["name"].strip().lower())
            if matched_key:
                ch_obj = self._slot_char.get(matched_key)
                if ch_obj is None:
                    ch_obj = CharacterState(name=m["name"])
                    self._slot_char[matched_key] = ch_obj
                if m["map_id"] >= 0:
                    ch_obj.map_id = m["map_id"]
                    ch_obj.map_name = MAP_ID_TO_NAME.get(m["map_id"], f"Map #{m['map_id']}")
                if 1 <= m["channel"] <= 65:
                    ch_obj.channel = m["channel"]

        pending = self._pending_summons.get(slot_key)
        if pending is not None:
            leader_pid = pending["leader_pid"]
            for m in members:
                if m["pid"] == leader_pid and (not m["is_dead"]) and m["hp"] > 0:
                    self._cancel_pending_summon(slot_key)
                    self._execute_summon_accept(
                        group_idx,
                        slot_idx,
                        slot_key,
                        leader_pid,
                        pending["leader_name"],
                        reason="Đội trưởng vừa hồi sinh",
                    )
                    break


    def handle_party_invite(
        self,
        group_idx: int,
        slot_idx: int,
        slot_key: str,
        inviter_pid: int,
        inviter_name: str,
    ) -> None:
        now = time.monotonic()
        # Nếu đang chạy phiên Tạo/Bù đội và đúng Đội trưởng mời thành viên đã chọn -> tự đồng ý ngay!
        is_squad_auto = (
            inviter_pid > 0
            and inviter_pid == self._party_active_leader_pid
            and now <= self._party_active_until
            and bool(self._slot_cfg(slot_key).get("squad", False))
        )
        if not is_squad_auto and not self._slot_cfg(slot_key).get("party", False):
            return

        trusted = [x.strip().lower() for x in self.cfg.get("trusted_inviters", []) if x.strip()]
        slot = self._get_slot_widget(group_idx, slot_idx)
        label = slot.display_name if slot else slot_key

        if not is_squad_auto and inviter_name.strip().lower() not in trusted:
            self._log_activity(label, f"Bỏ qua lời mời tổ đội từ '{inviter_name}' (không có trong danh sách).")
            return

        pkt = b"\x16\x0c" + encode_zigzag_varint(inviter_pid) + b"\x02\x00"

        def _do_accept() -> None:
            sl = self._get_slot_widget(group_idx, slot_idx)
            if sl is not None and sl.send_ws_bytes(pkt):
                self._log_activity(label, f"🤝 Đã tự động vào Tổ đội của '{inviter_name}'!")

        QTimer.singleShot(random.randint(220, 420), _do_accept)


    def handle_trade_request(
        self,
        group_idx: int,
        slot_idx: int,
        slot_key: str,
        sender_pid: int,
        sender_name: str,
    ) -> None:
        """
        Tự chấp nhận MỞ BẢNG GIAO DỊCH (SEND 16 11 <pid> 02 00) khi nhận RECV 0x66 0x04.
        BẢO MẬT TUYỆT ĐỐI:
        - So khớp tên CHÍNH XÁC 100% từng ký tự (phân biệt chữ hoa/thường, không substring) với danh sách đã tick 🤝 GD.
        - Chỉ gửi lệnh mở bảng giao dịch; tuyệt đối KHÔNG tự khóa (16 15) hay tự xác nhận (16 16).
        """
        if not bool(self.cfg.get("auto_trade_enabled", True)):
            return
        slot = self._get_slot_widget(group_idx, slot_idx)
        label = slot.display_name if slot else slot_key
        exact_sender = str(sender_name or "")
        allowed_traders = [str(x) for x in self.cfg.get("trusted_traders", []) if str(x)]
        if not exact_sender or sender_pid <= 0 or exact_sender not in allowed_traders:
            self._log_activity(
                label,
                f"⛔ Bỏ qua yêu cầu giao dịch từ '{exact_sender}' (không khớp 100% danh sách 🤝 GD).",
            )
            return

        pkt = b"\x16\x11" + encode_zigzag_varint(int(sender_pid)) + b"\x02\x00"
        delay_ms = random.randint(350, 650)

        def _accept_trade(g=group_idx, s=slot_idx, lb=label, nm=exact_sender, payload=pkt) -> None:
            sl = self._get_slot_widget(g, s)
            if sl is not None and sl.is_open and sl.send_ws_bytes(payload):
                self._log_activity(lb, f"🤝 Đã tự mở bảng giao dịch với '{nm}'!")

        QTimer.singleShot(delay_ms, _accept_trade)


    def set_slot_pid(self, slot_key: str, pid: int) -> None:
        if pid > 0:
            self._slot_pids[slot_key] = pid


    def get_real_leader_slot_keys(self) -> Set[str]:
        """Trả về tập slot_key của các nhân vật THỰC SỰ đang giữ quyền Đội trưởng theo gói 0x68."""
        leaders: Set[str] = set()
        for sk, pstate in self._last_party_state.items():
            ldr_id = int(pstate.get("leader_id", 0) or 0)
            my_pid = self._slot_pids.get(sk, 0)
            if ldr_id > 0 and my_pid > 0 and ldr_id == my_pid:
                leaders.add(sk)
        return leaders


    def _get_selected_squad_slots(self, leader_key: str) -> List[str]:
        g_prefix = leader_key.split("S", 1)[0] + "S" if "S" in leader_key else "G1S"
        out: List[str] = []
        for s_idx in range(4):
            sk = f"{g_prefix}{s_idx + 1}"
            if sk != leader_key and self._slot_cfg(sk).get("squad", False):
                out.append(sk)
        return out[:9]


    def _update_party_form_button_label(self) -> None:
        if not hasattr(self, "btn_party_form"):
            return
        leader_key = self.get_leader_slot_key()
        squad = self._get_selected_squad_slots(leader_key)
        pstate = self._last_party_state.get(leader_key)
        in_party_pids = {int(m.get("pid", 0)) for m in (pstate.get("members", []) if pstate else [])}
        joined = 1  # tính cả Đội trưởng
        for sk in squad:
            pid = self._slot_pids.get(sk, 0)
            if pid > 0 and pid in in_party_pids:
                joined += 1
        total = 1 + len(squad)
        self.btn_party_form.setText(f"🤝 Tạo/Bù ({joined}/{total})")


    def _on_party_auto_toggled(self, checked: bool) -> None:
        self.cfg["party_auto_maintain"] = bool(checked)
        self._save_cfg()
        if checked:
            self._party_maintain_timer.start()
            self._log_activity("Tổ đội", "🔄 Đã BẬT tự mời bù thành viên thiếu (kiểm tra mỗi 15s).")
        else:
            self._party_maintain_timer.stop()
            self._log_activity("Tổ đội", "⏹ Đã TẮT tự mời bù tổ đội.")


    def _tick_party_maintain(self) -> None:
        if not bool(self.cfg.get("party_auto_maintain", False)):
            return
        if self._party_invite_queue or self._party_invite_timer.isActive():
            return
        self.start_party_formation(auto_retry=False, silent_if_full=True)


    def start_party_formation(self, auto_retry: bool = True, silent_if_full: bool = False) -> None:
        """Tạo/Bù tổ đội: mời các thành viên đã tick '👥 Đội' (đang online) chưa vào đội của Đội trưởng."""
        leader_key = self.get_leader_slot_key()
        parsed_ldr = self._parse_slot_key(leader_key)
        if parsed_ldr is None:
            return
        ldr_slot = self._get_slot_widget(parsed_ldr[0], parsed_ldr[1])
        if ldr_slot is None or not ldr_slot.is_open:
            if not silent_if_full:
                self._log_activity("Tổ đội", f"⚠ Ô Đội trưởng ({leader_key}) chưa mở game!")
            return
        ldr_pid = self._slot_pids.get(leader_key, 0)
        if ldr_pid <= 0:
            if not silent_if_full:
                self._log_activity(ldr_slot.display_name, "⚠ Đội trưởng chưa vào thế giới (chưa có PID)!")
            return

        # Nếu Đội trưởng đang làm thành viên trong đội người khác -> không mời được
        pstate = self._last_party_state.get(leader_key)
        if pstate:
            real_ldr = int(pstate.get("leader_id", 0) or 0)
            if real_ldr > 0 and real_ldr != ldr_pid:
                if not silent_if_full:
                    self._log_activity(ldr_slot.display_name, "⚠ Nhân vật Đội trưởng đang là thành viên ở đội khác — không thể mời!")
                return

        squad_keys = self._get_selected_squad_slots(leader_key)
        if not squad_keys:
            if not silent_if_full:
                self._log_activity(ldr_slot.display_name, "⚠ Chưa tick chọn thành viên '👥 Đội' nào trong 🤖 Auto!")
            return

        in_party_pids = {int(m.get("pid", 0)) for m in (pstate.get("members", []) if pstate else [])}
        now = time.monotonic()
        self._party_invite_queue.clear()
        self._party_busy_pids.clear()
        skipped_offline: List[str] = []

        for sk in squad_keys:
            p = self._parse_slot_key(sk)
            if p is None:
                continue
            sl = self._get_slot_widget(p[0], p[1])
            if sl is None or not sl.is_open:
                skipped_offline.append(sk)
                continue
            pid = self._slot_pids.get(sk, 0)
            if pid <= 0:
                skipped_offline.append(sl.display_name)
                continue
            if pid in in_party_pids:
                continue
            # Chống spam ở chế độ Tự bù: tối đa 3 lần mời / acc / 5 phút
            if silent_if_full:
                hist = [t for t in self._party_invite_history.get(sk, []) if now - t < 300.0]
                self._party_invite_history[sk] = hist
                if len(hist) >= 3:
                    continue
            self._party_invite_queue.append((sk, pid, sl.display_name))

        self._update_party_form_button_label()
        if not self._party_invite_queue:
            if not silent_if_full:
                extra = f" (bỏ qua chưa online: {', '.join(skipped_offline)})" if skipped_offline else ""
                self._log_activity(ldr_slot.display_name, f"✅ Tổ đội đã đủ các thành viên online!{extra}")
            return

        self._party_active_leader_pid = ldr_pid
        self._party_active_until = now + 25.0 + len(self._party_invite_queue) * 4.5
        self._party_retry_left = 1 if auto_retry else 0
        names = ", ".join(x[2] for x in self._party_invite_queue)
        self._log_activity(ldr_slot.display_name, f"🤝 Bắt đầu mời {len(self._party_invite_queue)} thành viên: {names}...")
        self._pump_party_invites()


    def _pump_party_invites(self) -> None:
        leader_key = self.get_leader_slot_key()
        parsed_ldr = self._parse_slot_key(leader_key)
        if parsed_ldr is None:
            self._party_invite_queue.clear()
            return
        ldr_slot = self._get_slot_widget(parsed_ldr[0], parsed_ldr[1])
        if ldr_slot is None or not ldr_slot.is_open:
            self._party_invite_queue.clear()
            return

        pstate = self._last_party_state.get(leader_key)
        in_party_pids = {int(m.get("pid", 0)) for m in (pstate.get("members", []) if pstate else [])}
        now = time.monotonic()

        while self._party_invite_queue:
            sk, pid, name = self._party_invite_queue.popleft()
            if pid in in_party_pids or pid in self._party_busy_pids:
                continue
            pkt = b"\x16\x0b" + encode_zigzag_varint(pid) + b"\x00\x00"
            if ldr_slot.send_ws_bytes(pkt):
                self._party_last_invited_pid = pid
                self._party_active_until = max(self._party_active_until, now + 15.0)
                hist = [t for t in self._party_invite_history.get(sk, []) if now - t < 300.0]
                hist.append(now)
                self._party_invite_history[sk] = hist
                self._log_activity(ldr_slot.display_name, f"📨 Đã gửi lời mời tổ đội tới {name} (PID {pid})")
                # Giãn nhịp 3.5 - 4.2s (trên ngưỡng cooldown 3.0s của server)
                self._party_invite_timer.start(random.randint(3500, 4200))
                return

        # Hết hàng đợi vòng này -> kiểm tra mời bù thêm 1 vòng nếu vẫn thiếu
        if self._party_retry_left > 0:
            self._party_retry_left -= 1
            QTimer.singleShot(2500, lambda: self.start_party_formation(auto_retry=False, silent_if_full=True))
        self._update_party_form_button_label()


    def handle_party_invite_feedback(self, slot_key: str, is_cooldown: bool, is_busy: bool) -> None:
        if slot_key != self.get_leader_slot_key():
            return
        if is_cooldown and self._party_invite_timer.isActive():
            # Server báo 'Gửi lời mời chậm thôi' -> lùi thêm 2.5s cho lần kế tiếp
            rem = max(2500, self._party_invite_timer.remainingTime() + 2500)
            self._party_invite_timer.start(rem)
        if is_busy and self._party_last_invited_pid > 0:
            self._party_busy_pids.add(self._party_last_invited_pid)


    def _emit_transfer_candidates(self, override_leader_pid: int = 0) -> None:
        """Gửi danh sách thành viên có thể nhận Đội trưởng lên ComboBox Sidebar (ưu tiên người vừa nhường ĐT + hiện CD 60s triệu tập)."""
        real_leaders = self.get_real_leader_slot_keys()
        leader_key = self.get_leader_slot_key()
        sender_key = leader_key if leader_key in real_leaders else (next(iter(real_leaders), leader_key))
        pstate = self._last_party_state.get(sender_key)
        if not pstate:
            for ps in self._last_party_state.values():
                if ps and ps.get("members"):
                    pstate = ps
                    break
        if not pstate or not pstate.get("members"):
            self.transfer_candidates_changed.emit([], 0)
            return

        cur_ldr_pid = int(override_leader_pid or pstate.get("leader_id", 0) or 0)
        now = time.monotonic()
        for pid_k in list(self._summon_cd_until.keys()):
            if now >= self._summon_cd_until[pid_k]:
                self._summon_cd_until.pop(pid_k, None)

        raw_cands = [
            m for m in pstate.get("members", [])
            if int(m.get("pid", 0) or 0) > 0 and int(m.get("pid", 0) or 0) != cur_ldr_pid and m.get("name")
        ]
        # Ưu tiên đưa người vừa nhường Đội trưởng lên vị trí đầu tiên
        pref_pid = self._last_prev_leader_pid if any(int(m["pid"]) == self._last_prev_leader_pid for m in raw_cands) else 0
        raw_cands.sort(key=lambda m: (0 if int(m["pid"]) == pref_pid else 1, str(m["name"]).lower()))

        out: List[Tuple[int, str]] = []
        for m in raw_cands:
            pid = int(m["pid"])
            nm = str(m["name"])
            cd_left = int(math.ceil(self._summon_cd_until.get(pid, 0.0) - now))
            if cd_left > 0:
                out.append((pid, f"{nm} (CD {cd_left}s)"))
            else:
                out.append((pid, nm))
        self.transfer_candidates_changed.emit(out, pref_pid)


    def transfer_party_leader(self, target_pid: int = 0) -> None:
        """Chuyển quyền Đội trưởng hiện tại (SEND 16 0f <pid> 00 00) 1-click sang thành viên đã chọn sẵn."""
        real_leaders = self.get_real_leader_slot_keys()
        leader_key = self.get_leader_slot_key()
        sender_key = leader_key if leader_key in real_leaders else (next(iter(real_leaders), leader_key))
        parsed = self._parse_slot_key(sender_key)
        if parsed is None:
            return
        sender_slot = self._get_slot_widget(parsed[0], parsed[1])
        if sender_slot is None or not sender_slot.is_open:
            self._log_activity("Tổ đội", "⚠ Không tìm thấy ô Đội trưởng đang mở để chuyển quyền!")
            return
        pstate = self._last_party_state.get(sender_key)
        my_pid = self._slot_pids.get(sender_key, 0)
        if not pstate or int(pstate.get("leader_id", 0) or 0) != my_pid:
            self._log_activity(sender_slot.display_name, "⚠ Nhân vật này hiện không phải Đội trưởng trong game!")
            return

        candidates = [m for m in pstate.get("members", []) if int(m.get("pid", 0)) != my_pid and m.get("name")]
        if not candidates:
            self._log_activity(sender_slot.display_name, "⚠ Tổ đội chưa có thành viên khác để chuyển quyền!")
            return

        target = None
        if target_pid > 0:
            for m in candidates:
                if int(m["pid"]) == int(target_pid):
                    target = m
                    break
        if target is None:
            labels = [f"{m['name']} (PID {m['pid']})" for m in candidates]
            choice, ok = QInputDialog.getItem(
                self,
                "Chuyển quyền Đội trưởng",
                f"Chọn thành viên nhận quyền Đội trưởng từ {sender_slot.display_name}:",
                labels,
                0,
                False,
            )
            if not ok or choice not in labels:
                return
            target = candidates[labels.index(choice)]

        t_pid = int(target["pid"])
        pkt = b"\x16\x0f" + encode_zigzag_varint(t_pid) + b"\x00\x00"
        if sender_slot.send_ws_bytes(pkt):
            # Ghi nhớ người vừa nhường ĐT để ComboBox tự chọn sẵn ngay cho lần đảo kế tiếp!
            self._last_prev_leader_pid = int(my_pid)
            self._log_activity(sender_slot.display_name, f"👑 Đã chuyển quyền Đội trưởng sang {target['name']}!")
            self._emit_transfer_candidates(override_leader_pid=t_pid)


    def handle_leader_summon(
        self,
        group_idx: int,
        slot_idx: int,
        slot_key: str,
        leader_pid: int,
        leader_name: str,
    ) -> None:
        # Ghi nhận CD 60s triệu tập cho đúng PID người gọi (CD vẫn tiếp tục đếm dù đã nhường quyền Đội trưởng)
        if leader_pid > 0:
            now_s = time.monotonic()
            if self._summon_cd_until.get(int(leader_pid), 0.0) < now_s + 55.0:
                self._summon_cd_until[int(leader_pid)] = now_s + 60.0
                self._emit_transfer_candidates()
        if not self.is_summon_master_enabled() or not self._slot_cfg(slot_key).get("summon", False):
            return

        leader_dead = self._is_leader_currently_dead(slot_key, leader_pid)
        slot = self._get_slot_widget(group_idx, slot_idx)
        label = slot.display_name if slot else slot_key

        if not leader_dead:
            self._cancel_pending_summon(slot_key)
            self._execute_summon_accept(group_idx, slot_idx, slot_key, leader_pid, leader_name)
            return

        wait_sec = int(self.cfg.get("wait_leader_sec", 6))
        self._cancel_pending_summon(slot_key)
        self._pending_summons[slot_key] = {
            "leader_pid": leader_pid,
            "leader_name": leader_name,
            "group_idx": group_idx,
            "slot_idx": slot_idx,
        }
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(
            lambda k=slot_key, lb=label, ln=leader_name, ws=wait_sec: self._on_summon_wait_timeout(k, lb, ln, ws)
        )
        self._summon_timers[slot_key] = timer
        timer.start(wait_sec * 1000)
        self._log_activity(
            label,
            f"⏳ Đội trưởng '{leader_name}' đang tử vong — chờ tối đa {wait_sec}s để hồi sinh...",
        )


    def _is_leader_currently_dead(self, slot_key: str, leader_pid: int) -> bool:
        pstate = self._last_party_state.get(slot_key)
        if not pstate:
            return False
        for m in pstate.get("members", []):
            if m["pid"] == leader_pid:
                return bool(m["is_dead"] or m["hp"] <= 0)
        return False


    def _cancel_pending_summon(self, slot_key: str) -> None:
        self._pending_summons.pop(slot_key, None)
        timer = self._summon_timers.pop(slot_key, None)
        if timer is not None:
            timer.stop()
            timer.deleteLater()


    def _on_summon_wait_timeout(self, slot_key: str, label: str, leader_name: str, wait_sec: int) -> None:
        if slot_key in self._pending_summons:
            self._cancel_pending_summon(slot_key)
            self._log_activity(
                label,
                f"✖ Quá {wait_sec}s Đội trưởng '{leader_name}' chưa hồi sinh — bỏ qua dịch chuyển.",
            )


    def _execute_summon_accept(
        self,
        group_idx: int,
        slot_idx: int,
        slot_key: str,
        leader_pid: int,
        leader_name: str,
        reason: str = "",
    ) -> None:
        pkt = b"\x15\xe6\x06\x03\x02" + encode_zigzag_varint(leader_pid) + b"\x02"
        slot = self._get_slot_widget(group_idx, slot_idx)
        label = slot.display_name if slot else slot_key
        suffix = f" ({reason})" if reason else ""
        self._pending_auto_combat.add(slot_key)

        def _do_summon() -> None:
            sl = self._get_slot_widget(group_idx, slot_idx)
            if sl is not None and sl.send_ws_bytes(pkt):
                self._log_activity(label, f"🌀 Đã dịch chuyển tới Đội trưởng '{leader_name}'{suffix}!")

        # Rải nhịp nhẹ theo từng tab để tránh nhiều tab nền nạp lại map WebGL cùng 1 mili-giây
        QTimer.singleShot(250 + (slot_idx % 8) * 220, _do_summon)


    def notify_team_home_sent(self, sec: float = 4.5) -> None:
        """Tạm khóa gửi đè 0x11 (tele theo Đội trưởng) trong vài giây khi cả đội vừa bấm Về làng (0x1e)."""
        self._team_home_until = max(self._team_home_until, time.monotonic() + float(sec))
        self._leader_trail.clear()
        self._follower_trail_idx.clear()


    def handle_char_state(self, group_idx: int, slot_idx: int, slot_key: str, ch: CharacterState, map_loaded: bool) -> None:
        self._slot_char[slot_key] = ch
        # Nhắc nhẹ 1 lần/phiên nếu acc Kim Đan+ (tier >= 9) đăng nhập vào với ♻ Hồi sinh đang bật sẵn (tránh tốn Linh Thạch oan)
        if ch.tier >= 9 and self._slot_cfg(slot_key).get("revive", False):
            warned = getattr(self, "_revive_warned_slots", None)
            if warned is None:
                warned = set()
                self._revive_warned_slots = warned
            if slot_key not in warned:
                warned.add(slot_key)
                realm_txt = ch.realm or "Kim Đan+"
                name_txt = ch.name or slot_key
                self._log_activity(name_txt, f"⚠ Đang bật ♻ Hồi sinh trên acc {realm_txt} (tốn Linh Thạch khi tử vong)!")
                self.context.show_toast(
                    f"⚠ Lưu ý Hồi sinh: {name_txt}",
                    f"Nhân vật cấp {realm_txt} đang bật sẵn ♻ Tự hồi sinh (sẽ tốn Linh Thạch khi chết).",
                    accent_color="#d29922",
                    timeout_ms=8000,
                )
        if ch.tu_vi > 0:
            prev_tv = self._slot_last_tu_vi.get(slot_key, 0)
            if prev_tv > 0 and ch.tu_vi > prev_tv:
                delta_tv = ch.tu_vi - prev_tv
                rb = self._boss_reward_buf.get(slot_key)
                if rb is not None:
                    rb["exp"] = int(rb.get("exp", 0)) + delta_tv
            self._slot_last_tu_vi[slot_key] = ch.tu_vi
        if not map_loaded:
            return

        # Đổi map -> xóa sạch danh sách đồ rơi & trạng thái bám Boss / aggro / tuyến Chạy bãi của map cũ
        self._active_drops.pop(slot_key, None)
        self._boss_auto_engaged.discard(slot_key)
        self._boss_aggro_until.pop(slot_key, None)
        self._boss_orbit_stuck.pop(slot_key, None)
        self._route_state.pop(slot_key, None)
        self._route_no_map_log_ts.pop(slot_key, None)
        if hasattr(self, "cmb_route_char") and str(self.cmb_route_char.currentData() or "") == slot_key:
            self._refresh_route_map_combo()

        slot = self._get_slot_widget(group_idx, slot_idx)
        label = slot.display_name if slot else slot_key

        # 3a. Ngay sau khi dịch chuyển tới chỗ Đội trưởng thành công HOẶC vừa kết nối lại sau rớt mạng -> bật H
        if slot_key in self._pending_auto_combat or slot_key in self._auto_combat_before_dc:
            from_dc = slot_key in self._auto_combat_before_dc
            self._pending_auto_combat.discard(slot_key)
            self._auto_combat_before_dc.discard(slot_key)
            if not ch.auto_combat:
                reason = "Đã kết nối lại sau rớt mạng" if from_dc else "Đã tới chỗ Đội trưởng"
                def _enable_h(g=group_idx, s=slot_idx, lb=label, rs=reason) -> None:
                    sl = self._get_slot_widget(g, s)
                    if sl is not None and sl.send_ws_bytes(b"\x15\x81\x02\x01\x02"):
                        self._log_activity(lb, f"⚔ {rs} -> tự bật Tự đánh (H)!")
                QTimer.singleShot(500, _enable_h)

        # 3b. Nếu vừa dùng Giải kẹt về làng (0x1e) để thoát giao chiến 5s -> tele ngay lại Map & Khu của Đội trưởng
        retele = self._follower_unstuck_retele.get(slot_key)
        if retele is not None and ch.map_id == 0:  # Thanh Khê Thôn / làng an toàn
            target_map, target_ch = retele
            self._follower_unstuck_retele.pop(slot_key, None)

            def _retele_now(g=group_idx, s=slot_idx, tm=target_map, tc=target_ch, lb=label) -> None:
                sl = self._get_slot_widget(g, s)
                if sl is not None:
                    sl.send_ws_bytes(b"\x11" + encode_zigzag_varint(tm) + b"\x00\x00")
                    if tc > 0:
                        QTimer.singleShot(
                            1100,
                            lambda: sl.send_ws_bytes(b"\x15\xc0\x02\x02\x02" + encode_zigzag_varint(tc - 1)),
                        )
                    self._log_activity(lb, f"🌀 Đã về làng thoát chiến -> bay lại Map #{tm} Khu {tc} theo Đội trưởng!")

            QTimer.singleShot(450, _retele_now)


    def handle_self_pos(self, slot_key: str, x: int, y: int, moving: bool) -> None:
        prev_pos = self._slot_pos.get(slot_key)
        self._slot_pos[slot_key] = (x, y, moving)
        ch_sp = self._slot_char.get(slot_key)
        if ch_sp is not None and ch_sp.map_id > 0:
            self._nav_grid.record_walk(ch_sp.map_id, float(x), float(y))
            # Nếu đang bật 🔴 Ghi tuyến cho nhân vật này -> tự lấy mẫu điểm mỗi >= 320px (tránh cổng chuyển map!)
            rec = self._route_recording
            if rec is not None and rec.get("slot_key") == slot_key and int(rec.get("map_id", -1)) == int(ch_sp.map_id):
                pts_r = rec["points"]
                # Khi đã đi được >= 5 điểm và quay về sát Điểm A (<= 300px) -> TỰ ĐỘNG KHÉP VÒNG & LƯU NGAY (không chạy lố!)
                if len(pts_r) >= 5 and math.hypot(float(x) - float(pts_r[0]["x"]), float(y) - float(pts_r[0]["y"])) <= 300.0:
                    self._on_route_toggle_record()
                elif math.hypot(float(x) - float(rec["last_x"]), float(y) - float(rec["last_y"])) >= 320.0:
                    near_p = self._is_point_near_portal(slot_key, float(x), float(y), 260.0)
                    if (not near_p) and len(pts_r) < 48:
                        pts_r.append({"x": int(x), "y": int(y)})
                        rec["last_x"] = float(x)
                        rec["last_y"] = float(y)
                        if hasattr(self, "btn_route_rec"):
                            self.btn_route_rec.setText(f"⏹ Dừng ({len(pts_r)})")
            if moving and prev_pos is not None:
                hux, huy = self._farm_heading.get(slot_key, (0.0, 0.0))
                if hux or huy:
                    self._nav_grid.record_wall_contact(
                        ch_sp.map_id,
                        float(prev_pos[0]),
                        float(prev_pos[1]),
                        float(x),
                        float(y),
                        True,
                        hux,
                        huy,
                    )
        # Nhân vật đang di chuyển (SEND 0x09) chắc chắn đang sống -> tự giải kẹt cờ _slot_dead nếu bị lệch gói 0x5e/0x68
        if moving and self._slot_dead.get(slot_key, False):
            self._slot_dead[slot_key] = False
            self._revive_pending.discard(slot_key)
            self._farm_revive_attempts.pop(slot_key, None)
            self._farm_revive_last_ts.pop(slot_key, None)
            self._farm_revive_gen[slot_key] = self._farm_revive_gen.get(slot_key, 0) + 1


    def _load_known_portals(self) -> Dict[int, List[Tuple[int, int]]]:
        """Nạp 100% tọa độ cổng chuyển map CHÍNH CHỦ ('doors') từ wiki_official.json / wiki__data__world.json.
        (Không nạp memory/known_portals.json cũ vì bị ô nhiễm 'cổng ma' từ khe nứt/bí cảnh giữa map gây cà giật!)"""
        portals: Dict[int, List[Tuple[int, int]]] = {
            45: [(960, 6375), (2931, 6345)],  # Vạn Yêu Linh Sơn -> Huyền Quy Thành & Quy Khư Hải Nhãn
        }
        wp = Path(__file__).resolve().parent.parent.parent / "memory" / "encyclopedia" / "data" / "wiki__data__world.json"
        try:
            if wp.is_file():
                wdata = json.loads(wp.read_text(encoding="utf-8"))
                for m in wdata.get("maps", []) if isinstance(wdata, dict) else []:
                    if not isinstance(m, dict):
                        continue
                    mid = int(m.get("id", -1))
                    if mid < 0:
                        continue
                    doors = m.get("doors") or []
                    if not doors:
                        continue
                    bucket = portals.setdefault(mid, [])
                    for dr in doors:
                        if isinstance(dr, dict) and "x" in dr and "y" in dr:
                            ix, iy = int(dr["x"]) * 64 + 32, int(dr["y"]) * 64 + 32
                            if all(math.hypot(ix - ox, iy - oy) > 140.0 for ox, oy in bucket):
                                bucket.append((ix, iy))
        except Exception as _exc:
            log_suppressed('party_follow._load_known_portals', _exc)
        try:
            from knowledge_engine import load_official_wiki_data

            wod = load_official_wiki_data()
            for mid_s, mp in (wod.get("maps") or {}).items():
                if not isinstance(mp, dict):
                    continue
                mid = int(mid_s)
                bucket = portals.setdefault(mid, [])
                for dr in mp.get("doors") or []:
                    ix, iy = int(dr.get("x", 0)), int(dr.get("y", 0))
                    if (ix > 0 or iy > 0) and all(math.hypot(ix - ox, iy - oy) > 140.0 for ox, oy in bucket):
                        bucket.append((ix, iy))
        except Exception as _exc:
            log_suppressed('party_follow._load_known_portals', _exc)
        return portals


    @staticmethod
    def _load_map_tele_pads() -> Dict[int, Tuple[float, float]]:
        """Nạp toàn bộ tọa độ Truyền Tống Trận (tele) của từng map từ memory/encyclopedia/data/wiki__data__world.json."""
        pads: Dict[int, Tuple[float, float]] = {}
        p = Path(__file__).resolve().parent.parent.parent / "memory" / "encyclopedia" / "data" / "wiki__data__world.json"
        try:
            if p.is_file():
                raw = json.loads(p.read_text(encoding="utf-8"))
                for m in raw.get("maps", []) if isinstance(raw, dict) else []:
                    if not isinstance(m, dict):
                        continue
                    mid = int(m.get("id", -1))
                    tele = m.get("tele")
                    if mid >= 0 and isinstance(tele, dict) and "x" in tele and "y" in tele:
                        pads[mid] = (float(tele["x"]) * 64.0 + 32.0, float(tele["y"]) * 64.0 + 32.0)
        except Exception as _exc:
            log_suppressed('party_follow._load_map_tele_pads', _exc)
        return pads


    def _is_ground_click_near_tele_pad(self, map_id: int, fx: float, fy: float, ux: float, uy: float) -> bool:
        """Trả về True nếu nhân vật ở sát Truyền Tống Trận (<= 300px) hoặc tia Ground Click có nguy cơ bấm trúng (<= 220px)."""
        tele = self._map_tele_pads.get(map_id)
        if tele is None:
            return False
        tx, ty = tele
        if math.hypot(fx - tx, fy - ty) <= 300.0:
            return True
        for reach in (120.0, 210.0, 300.0):
            if math.hypot((fx + ux * reach) - tx, (fy + uy * reach) - ty) <= 220.0:
                return True
        return False


    def _save_known_portals(self) -> None:
        p = Path(__file__).resolve().parent.parent.parent / "memory" / "known_portals.json"
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            data = {str(k): [[x, y] for x, y in v] for k, v in self._known_portals.items() if v}
            p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as _exc:
            log_suppressed('party_follow._save_known_portals', _exc)


    def _steer_avoid_portals(self, slot_key: str, fx: float, fy: float, vx: float, vy: float) -> Tuple[float, float]:
        """Né cổng dịch chuyển gọn thông minh (đã có sơ đồ KPM2):
        - Lõi cấm 135px (~2 ô): triệt tiêu thành phần lao thẳng vào cổng & trượt tiếp tuyến lượn vòng qua mép.
        - Vùng đệm 195px: chỉ bẻ nhẹ nếu đang lao thẳng vào lõi cổng (inward > 0.25), đi ngang song song KHÔNG cản!"""
        ch = self._slot_char.get(slot_key)
        if ch is None or ch.map_id < 0:
            return vx, vy
        pts = self._known_portals.get(ch.map_id)
        if not pts:
            return vx, vy
        vlen = math.hypot(vx, vy)
        if vlen < 1e-3:
            return vx, vy
        ux, uy = vx / vlen, vy / vlen
        rep_x, rep_y = 0.0, 0.0
        for px, py in pts:
            rx, ry = fx - px, fy - py
            dist = math.hypot(rx, ry)
            fut_dist = math.hypot((fx + ux * 85.0) - px, (fy + uy * 85.0) - py)
            if dist <= 135.0:
                if dist < 1.0:
                    rep_x += 2.2
                else:
                    nx, ny = rx / dist, ry / dist
                    inward = -(ux * nx + uy * ny)
                    if inward > 0.0:
                        ux += nx * inward
                        uy += ny * inward
                    weight = 2.4 if dist <= 95.0 else 1.25
                    rep_x += nx * weight
                    rep_y += ny * weight
                    if inward > 0.35:
                        cross_p = ux * ny - uy * nx
                        t_sign = 1.0 if cross_p >= 0.0 else -1.0
                        rep_x += (-ny * t_sign) * 1.45
                        rep_y += (nx * t_sign) * 1.45
            elif dist <= 195.0 or fut_dist <= 135.0:
                nx, ny = rx / max(1.0, dist), ry / max(1.0, dist)
                inward = -(ux * nx + uy * ny)
                # Chỉ né khi đang thực sự lao về phía lõi cổng (đi ngang lướt qua lối hẹp KHÔNG cản!)
                if inward > 0.25 or fut_dist <= 135.0:
                    if inward > 0.0:
                        ux += nx * inward * 0.85
                        uy += ny * inward * 0.85
                    rep_x += nx * 0.75
                    rep_y += ny * 0.75
                    cross_p = ux * ny - uy * nx
                    t_sign = 1.0 if cross_p >= 0.0 else -1.0
                    rep_x += (-ny * t_sign) * 1.15
                    rep_y += (nx * t_sign) * 1.15
        out_x, out_y = ux + rep_x, uy + rep_y
        if math.hypot(out_x, out_y) > 0.05:
            return out_x * vlen, out_y * vlen
        return vx, vy


    def _nav_step_target(
        self,
        map_id: int,
        fx: float,
        fy: float,
        tx: float,
        ty: float,
        portals: Optional[List[Tuple[int, int]]] = None,
        min_dist: float = 48.0,
        max_nodes: int = 4500,
    ) -> Tuple[float, float]:
        """Dẫn đường hợp nhất dùng KPM2 Weighted A*:
        - Luôn kiểm tra tường ngay cả ở cự ly gần (> 48px) thay vì bỏ qua dưới 220px.
        - Nếu đích bị tường kín chặn hoàn toàn (A* trả None trên map đã có KPM2) -> trả (fx, fy) đứng yên chứ KHÔNG trả thẳng (tx, ty) gây đâm đầu vào tường!"""
        eff_min = min(float(min_dist), 64.0)
        if map_id >= 0 and math.hypot(tx - fx, ty - fy) > eff_min:
            wp = self._nav_grid.find_next_waypoint(
                map_id, fx, fy, tx, ty, portals=portals, max_nodes=max_nodes
            )
            if wp is not None:
                return float(wp[0]), float(wp[1])
            if map_id in self._nav_grid._static_maps:
                return fx, fy
        return tx, ty


    def _is_point_near_portal(self, slot_key: str, x: float, y: float, min_dist: float = 150.0) -> bool:
        ch = self._slot_char.get(slot_key)
        if ch is None or ch.map_id < 0:
            return False
        pts = self._known_portals.get(ch.map_id)
        if not pts:
            return False
        return any(math.hypot(x - px, y - py) < min_dist for px, py in pts)


    def handle_leader_action(self, slot_key: str, portal_walk: bool, map_teleport: Optional[int]) -> None:
        # Không tự lưu điểm đổi map ngẫu nhiên vào _known_portals nữa (tránh ô nhiễm 'cổng ma' giữa map khi vào Khe Nứt/Bí Cảnh;
        # toàn bộ tọa độ cổng thật đã được nạp 100% chính xác từ wiki_official.json -> doors!).
        _ = (slot_key, portal_walk, map_teleport)


    def handle_block_flags(
        self,
        group_idx: int,
        slot_idx: int,
        slot_key: str,
        combat_ch_blocked: bool,
        pk_blocked: bool,
        unstuck_cd: bool,
    ) -> None:
        now = time.monotonic()
        slot = self._get_slot_widget(group_idx, slot_idx)
        label = slot.display_name if slot else slot_key

        if pk_blocked:
            self._follower_pk_until[slot_key] = now + 10.5
            self._log_activity(label, "⚠ Đang vướng 10 giây PK — tạm hoãn tele/đổi khu 10.5s.")
        if unstuck_cd:
            self._follower_unstuck_cd_until[slot_key] = now + 15.0
        if combat_ch_blocked and self.is_following(slot_key):
            # Bị quái đánh chặn đổi khu 5s -> dùng Giải kẹt về làng (0x1e) rồi tele lại map & khu Đội trưởng!
            if now >= self._follower_unstuck_cd_until.get(slot_key, 0.0) and now >= self._follower_pk_until.get(slot_key, 0.0):
                leader_ch = self._slot_char.get(self.get_leader_slot_key())
                if leader_ch and leader_ch.map_id >= 0:
                    self._follower_unstuck_retele[slot_key] = (leader_ch.map_id, leader_ch.channel)
                    self._follower_unstuck_cd_until[slot_key] = now + 60.0
                    if slot is not None and slot.send_ws_bytes(b"\x1e"):
                        self._log_activity(label, "🏠 Bị quái đánh chặn đổi khu -> dùng Giải kẹt (0x1e) về làng để chuyển khu!")


    def _is_manual_override(self, slot_key: str, now: float) -> bool:
        """True nếu người chơi đang giữ chuột (Click & Hold) hoặc vừa thao tác chuột / WASD / 1-6 / F2."""
        return bool(self._manual_mouse_held.get(slot_key, False)) or (now < self._manual_override_until.get(slot_key, 0.0))


    def notify_mouse_hold(self, group_idx: int, slot_idx: int, slot_key: str, held: bool) -> None:
        """Cập nhật trạng thái giữ chuột trái (Click & Hold): giữ là khóa cứng Auto, thả mới nhả sau 1.2s."""
        now = time.monotonic()
        self._manual_mouse_held[slot_key] = bool(held)
        if held:
            self._manual_override_until[slot_key] = now + 2.0
            self._boss_return_state.pop(slot_key, None)
            self._boss_strafe_until.pop(slot_key, None)
            if self._boss_moving.get(slot_key, False) or self._follower_moving.get(slot_key, False):
                self._boss_moving[slot_key] = False
                self._follower_moving[slot_key] = False
                sl = self._get_slot_widget(group_idx, slot_idx)
                if sl is not None and sl.is_open:
                    sl.set_move_keys(False, False, False, False)
                    sl.set_move_keys_bg(False, False, False, False)
        else:
            self._manual_override_until[slot_key] = max(self._manual_override_until.get(slot_key, 0.0), now + 1.2)


    def notify_manual_input(self, group_idx: int, slot_idx: int, slot_key: str) -> None:
        """Khi người chơi bấm chuột / WASD / phím skill 1-6, F2 -> nhường quyền điều khiển 2.0s và thả ngay phím nền của tool."""
        now = time.monotonic()
        self._manual_override_until[slot_key] = now + 2.0
        self._boss_strafe_until.pop(slot_key, None)
        self._boss_strafe_next[slot_key] = now + 2.5
        if self._boss_moving.get(slot_key, False) or self._follower_moving.get(slot_key, False):
            self._boss_moving[slot_key] = False
            self._follower_moving[slot_key] = False
            sl = self._get_slot_widget(group_idx, slot_idx)
            if sl is not None and sl.is_open:
                sl.set_move_keys(False, False, False, False)
                sl.set_move_keys_bg(False, False, False, False)


    def handle_combat_action(self, slot_key: str, atk_info: Optional[dict]) -> None:
        """Ghi nhận gói đánh quái SEND 0x0a để chế độ '🌀 Farm quái' biết tâm & hướng con quái đang đánh."""
        now = time.monotonic()
        # Nhân vật đang xuất chiêu (SEND 0x0a) chắc chắn đang sống -> giải kẹt cờ _slot_dead ngay lập tức
        if self._slot_dead.get(slot_key, False):
            self._slot_dead[slot_key] = False
            self._revive_pending.discard(slot_key)
            self._farm_revive_attempts.pop(slot_key, None)
            self._farm_revive_last_ts.pop(slot_key, None)
            self._farm_revive_gen[slot_key] = self._farm_revive_gen.get(slot_key, 0) + 1
        if isinstance(atk_info, dict):
            ax = float(atk_info.get("x", 0.0))
            ay = float(atk_info.get("y", 0.0))
            dx = float(atk_info.get("dx", 0.0))
            dy = float(atk_info.get("dy", 0.0))
            # Đồng bộ tọa độ nhân vật từ SEND 0x0a nếu chưa từng có SEND 0x09 (vừa vào game/chuyển map/hồi sinh)
            # hoặc tọa độ cũ đã lệch xa (> 40px) khi đứng yên -> tránh Farm Quái / Né Boss bị kẹt vì _slot_pos is None!
            if ax > 0.0 and ay > 0.0:
                cur_pos = self._slot_pos.get(slot_key)
                if cur_pos is None or (not cur_pos[2] and math.hypot(cur_pos[0] - ax, cur_pos[1] - ay) > 40.0):
                    self._slot_pos[slot_key] = (int(round(ax)), int(round(ay)), False)
        else:
            pos = self._slot_pos.get(slot_key)
            ax, ay = (float(pos[0]), float(pos[1])) if pos else (0.0, 0.0)
            dx, dy = 0.0, 0.0
        self._farm_last_atk[slot_key] = (now, ax, ay, dx, dy)
        dlen = math.hypot(dx, dy)
        if ax > 0.0 and dlen > 0.15:
            est_x = ax + (dx / dlen) * 95.0
            est_y = ay + (dy / dlen) * 95.0
            old = self._farm_anchor.get(slot_key)
            if old is None or math.hypot(est_x - old[0], est_y - old[1]) > 220.0:
                self._farm_anchor[slot_key] = (est_x, est_y)
            else:
                self._farm_anchor[slot_key] = (old[0] * 0.65 + est_x * 0.35, old[1] * 0.65 + est_y * 0.35)


    def handle_gather_state(self, slot_key: str, state: int, duration: float = 0.0, node_id: int = 0) -> None:
        """Theo dõi trạng thái vận (RECV 0x5c): state=0 khóa WASD đúng thời gian vận; state=1/2 mở khóa ngay.
        Đồng thời xử lý tự học tọa độ, tạm dừng/khôi phục Auto-Combat & đối chiếu kết quả cho Rương Uyên (eid 800..815)."""
        now = time.monotonic()
        is_ruong_uyen = (800 <= int(node_id) <= 815)
        parsed = self._parse_slot_key(slot_key)
        sl = self._get_slot_widget(parsed[0], parsed[1]) if parsed is not None else None
        ch = self._slot_char.get(slot_key)
        pos = self._slot_pos.get(slot_key)

        if state == 0:
            hold = (duration + 0.6) if duration > 0.5 else 12.0
            self._follower_channeling_until[slot_key] = now + hold
            self._boss_moving[slot_key] = False
            if sl is not None and sl.is_open:
                sl.release_all_move_keys()
            # Tạm tắt thật Tự đánh (Săn quái) trong Unity cho các thao tác vận khác (thu hoạch, đào Khư Bảo, đọc Bia...),
            # KHÔNG tự tắt Tự đánh khi mở Rương Uyên (người chơi tự để chế độ Đứng yên khi treo map Uyên)!
            if (not is_ruong_uyen) and ch is not None and ch.auto_combat and sl is not None and sl.is_open:
                self._pause_uyen_auto_combat(slot_key, max(3.0, hold + 0.5))
            if is_ruong_uyen:
                self._uyen_map_chest_opening[slot_key] = (int(node_id), now)
                if ch is not None and ch.map_id >= 0 and pos is not None:
                    self._uyen_map_chest_coords.setdefault(int(ch.map_id), {})[int(node_id)] = (float(pos[0]), float(pos[1]))
                    self._save_uyen_map_chests()
                from feature_verifier import get_verifier
                sname = sl.display_name if sl is not None else slot_key
                get_verifier().begin(
                    "RUONG_UYEN",
                    f"{slot_key}:{int(node_id)}",
                    sname,
                    detail=f"Mở Rương Uyên #{int(node_id)} ({duration:.1f}s)",
                    timeout_sec=6.0,
                )
        else:
            self._follower_channeling_until.pop(slot_key, None)
            if is_ruong_uyen:
                self._uyen_map_chest_opening.pop(slot_key, None)
                from feature_verifier import get_verifier
                sname = sl.display_name if sl is not None else slot_key
                if state == 2:
                    self._uyen_map_chest_opened_ts[(slot_key, int(node_id))] = now
                    self._uyen_map_chest_too_far.pop((slot_key, int(node_id)), None)
                    if ch is not None and ch.map_id >= 0 and pos is not None:
                        self._uyen_map_chest_coords.setdefault(int(ch.map_id), {})[int(node_id)] = (float(pos[0]), float(pos[1]))
                        self._save_uyen_map_chests()
                    get_verifier().finish("RUONG_UYEN", f"{slot_key}:{int(node_id)}", "PASS", f"Đã mở Rương Uyên #{int(node_id)}", slot_name=sname)
                    self._log_activity(sname, f"🎁 Đã tự mở Rương Uyên #{int(node_id)} trong Bích Diễm Uyên!")
                else:
                    intr = self._uyen_map_chest_last_interrupt.get(slot_key)
                    why = intr[0] if (intr is not None and (now - intr[1]) < 1.5) else "cancelled"
                    get_verifier().finish("RUONG_UYEN", f"{slot_key}:{int(node_id)}", "FAIL", f"Gián đoạn ({why})", slot_name=sname)
            # Khôi phục Tự đánh (Săn quái) ngay khi kết thúc bất kỳ thao tác vận nào nếu tool đã tạm tắt
            if slot_key in self._uyen_map_paused_ac:
                QTimer.singleShot(180, lambda sk=slot_key: self._restore_uyen_paused_auto_combat(sk))


    def handle_leader_interact(self, slot_key: str, raw_pkt: bytes, desc: str, max_dist: float = 340.0) -> None:
        """
        Khi Đội trưởng tương tác vật thể (SEND 0x13 <node_id> Vẫn Thạch/Kệ Sách/Linh Dược hoặc cửa 15 df 01 00):
        các đồng đội đang bật '🏃 Theo ĐT' ở cùng Map & Khu (trong tầm max_dist) tự dừng WASD và tương tác theo!
        """
        leader_key = self.get_leader_slot_key()
        if slot_key != leader_key or not self.is_follow_master_enabled() or not raw_pkt:
            return
        leader_ch = self._slot_char.get(leader_key)
        leader_pos = self._slot_pos.get(leader_key)
        now = time.monotonic()
        delay_acc = 0

        for sk, sc in list(self.cfg.get("slots", {}).items()):
            if sk == leader_key or not sc.get("follow", False):
                continue
            parsed = self._parse_slot_key(sk)
            if parsed is None:
                continue
            sl = self._get_slot_widget(parsed[0], parsed[1])
            if sl is None or not sl.is_open:
                continue
            f_ch = self._slot_char.get(sk)
            if leader_ch is not None and f_ch is not None and leader_ch.map_id >= 0 and f_ch.map_id >= 0:
                if f_ch.map_id != leader_ch.map_id:
                    continue
                if leader_ch.channel > 0 and f_ch.channel > 0 and f_ch.channel != leader_ch.channel:
                    continue
            f_pos = self._slot_pos.get(sk)
            if leader_pos is not None and f_pos is not None:
                if math.hypot(leader_pos[0] - f_pos[0], leader_pos[1] - f_pos[1]) > max_dist:
                    continue

            # Dừng WASD ngay để tránh bị hủy vận ('Đi lại nên thất bại')
            sl.release_all_move_keys()
            self._follower_moving[sk] = False
            self._follower_channeling_until[sk] = max(self._follower_channeling_until.get(sk, 0.0), now + 1.8)
            delay_acc += random.randint(250, 580)
            pkt_copy = bytes(raw_pkt)

            def _do_interact(target_sl=sl, pkt=pkt_copy, d_txt=desc) -> None:
                if target_sl.is_open and target_sl.send_ws_bytes(pkt):
                    self._log_activity(target_sl.display_name, f"✋ Tự tương tác theo Đội trưởng: {d_txt}")

            QTimer.singleShot(delay_acc, _do_interact)


    def handle_leader_rift_enter(self, slot_key: str, raw_pkt: bytes, eid: int = 0) -> None:
        """
        Khi Đội trưởng bước vào Khe Nứt 'Khích' / Linh Vực (SEND 0x12 <eid>):
        - Lưu cổng Khe Nứt + tọa độ trong 18s để thành viên đứng xa tự chạy tới cổng rồi chui vào.
        - Thành viên đang đứng gần cổng (<= 240px, cùng Map & Khu) lập tức gửi theo 0x12!
        """
        leader_key = self.get_leader_slot_key()
        if slot_key != leader_key or not self.is_follow_master_enabled() or not raw_pkt:
            return
        leader_ch = self._slot_char.get(leader_key)
        leader_pos = self._slot_pos.get(leader_key)
        if leader_ch is None or leader_ch.map_id < 0 or leader_pos is None:
            return
        now = time.monotonic()
        lx, ly = float(leader_pos[0]), float(leader_pos[1])
        pkt_copy = bytes(raw_pkt)
        self._pending_rift_enter = (
            now + 18.0,
            int(leader_ch.map_id),
            int(leader_ch.channel),
            lx,
            ly,
            pkt_copy,
            int(eid),
        )
        delay_acc = 0
        for sk, sc in list(self.cfg.get("slots", {}).items()):
            if sk == leader_key or not sc.get("follow", False):
                continue
            parsed = self._parse_slot_key(sk)
            if parsed is None:
                continue
            sl = self._get_slot_widget(parsed[0], parsed[1])
            if sl is None or not sl.is_open:
                continue
            f_ch = self._slot_char.get(sk)
            if f_ch is None or f_ch.map_id != leader_ch.map_id:
                continue
            if leader_ch.channel > 0 and f_ch.channel > 0 and f_ch.channel != leader_ch.channel:
                continue
            f_pos = self._slot_pos.get(sk)
            if f_pos is None or math.hypot(lx - float(f_pos[0]), ly - float(f_pos[1])) > 240.0:
                continue
            sl.release_all_move_keys()
            self._follower_moving[sk] = False
            self._rift_enter_sent_ts[sk] = now
            delay_acc += random.randint(260, 560)

            def _do_enter(target_sl=sl, pkt=pkt_copy) -> None:
                if target_sl.is_open and target_sl.send_ws_bytes(pkt):
                    self._log_activity(target_sl.display_name, "🌀 Tự bước vào Khe Nứt (Khích) theo Đội trưởng!")

            QTimer.singleShot(delay_acc, _do_enter)


    def _tick_skill_spammer(self, slots_cfg: Dict[str, dict], now: float) -> None:
        """Tự động xả liên tục toàn bộ kỹ năng đang sẵn sàng trên cả 2 bảng skill (1–6 + F2)."""
        seq_dual = ("1", "2", "3", "4", "5", "6", "F2", "1", "2", "3", "4", "5", "6", "F2")
        seq_single = ("1", "2", "3", "4", "5", "6")
        for slot_key, sc in list(slots_cfg.items()):
            stand_still_boss = (
                self.is_boss_dodge_master_enabled()
                and bool(sc.get("dodge_boss", False))
                and str(sc.get("boss_style", "ranged") or "ranged") == "stand_still"
                and slot_key in self._boss_active_slots
            )
            if not (sc.get("spam_skill", False) or stand_still_boss):
                continue
            if now < self._skill_spam_next_ts.get(slot_key, 0.0):
                continue
            if now < self._follower_channeling_until.get(slot_key, 0.0) or now < self._boss_freeze_until.get(slot_key, 0.0):
                continue
            parsed = self._parse_slot_key(slot_key)
            if parsed is None:
                continue
            slot = self._get_slot_widget(parsed[0], parsed[1])
            if slot is None or not slot.is_open or getattr(slot, "is_fishing_active", False):
                continue
            ch = self._slot_char.get(slot_key)
            if ch is not None and ch.tier > 0 and ch.hp <= 0:
                continue
            # Tiên Khư (map 218) chỉ có 1 Bộ Khư 6 chiêu & F2 mở Hành trang Khư -> không bấm F2
            in_tk = ch is not None and ch.map_id == 218
            seq = seq_single if in_tk else seq_dual
            idx = self._skill_spam_idx.get(slot_key, 0) % len(seq)
            key_name = seq[idx]
            self._skill_spam_idx[slot_key] = (idx + 1) % len(seq)
            slot.tap_skill_key_bg(key_name)
            # Sau F2 nghỉ 135ms cho Unity đổi xong bảng chiêu; mỗi phím 1..6 cách 105ms (~1.5s quét trọn cả 12 chiêu!)
            self._skill_spam_next_ts[slot_key] = now + (0.135 if key_name == "F2" else 0.105)


    def _tick_follow_leader(self) -> None:
        # 1. Quét tự nhặt đồ nằm trong tầm cho các ô đang bật 'Nhặt đồ' HOẶC đang trong 12s spam mặc định sau khi hạ Boss
        now_l = time.monotonic()
        # 0. Hoàn tất tele sang Boss cho thành viên vừa tử vong & đã gửi Về thành (0x0e 00)
        for p_sk, (p_mid, p_ch, p_bnm, p_ts) in list(self._pending_boss_tele.items()):
            if now_l < p_ts:
                continue
            ch_p = self._slot_char.get(p_sk)
            if self._slot_dead.get(p_sk, False) or (ch_p is not None and ch_p.hp <= 0):
                if now_l > p_ts + 8.0:
                    self._pending_boss_tele.pop(p_sk, None)
                continue
            self._pending_boss_tele.pop(p_sk, None)
            parsed_p = self._parse_slot_key(p_sk)
            sl_p = self._get_slot_widget(parsed_p[0], parsed_p[1]) if parsed_p else None
            if sl_p is not None and sl_p.is_open:
                ch_v = max(0, int(p_ch) - 1) if int(p_ch) > 0 else 0
                pkt_t = b"\x11" + encode_zigzag_varint(int(p_mid)) + (encode_zigzag_varint(ch_v) + b"\x02" if int(p_ch) > 0 else b"\x00\x00")
                sl_p.send_ws_bytes(pkt_t)
                self._log_activity(sl_p.display_name, f"🌀 Đã hồi sinh về thành -> Tele thẳng tới {p_bnm or f'Map #{p_mid}'} (Khu {max(1, p_ch)})!")
        slots_cfg = self.cfg.get("slots", {})
        for sk, sc in list(slots_cfg.items()):
            in_b_loot = now_l < self._boss_kill_loot_until.get(sk, 0.0)
            if in_b_loot and self._active_drops.get(sk):
                p = self._parse_slot_key(sk)
                if p is not None:
                    self._try_pickup_nearby_drops(p[0], p[1], sk, force_boss_burst=in_b_loot)

        now = time.monotonic()
        # Cập nhật đếm ngược CD 60s triệu tập trên ComboBox Chuyển Đội Trưởng mỗi 1s (chỉ khi đang có CD)
        if self._summon_cd_until:
            cur_sec = int(now)
            if cur_sec != self._last_cd_emit_sec:
                self._last_cd_emit_sec = cur_sec
                self._emit_transfer_candidates()
        # 2. Điều phối Né Tuyệt Sát / Chạy nhặt đồ Boss / Theo Boss / Farm quái cho các ô KHÔNG bật 'Theo ĐT'
        self._tick_boss_and_loot_movement(slots_cfg, now)
        # 2b. Chế độ ⚡ Xả Skill liên tục 2 bảng kỹ năng (1–6 + F2) — chạy độc lập kể cả khi đang lái tay PK / Võ Đài
        self._tick_skill_spammer(slots_cfg, now)

        if not self.is_follow_master_enabled():
            return

        leader_key = self.get_leader_slot_key()
        leader_ch = self._slot_char.get(leader_key)
        if leader_ch is None or leader_ch.map_id < 0:
            return

        now = time.monotonic()
        leader_pos = self._slot_pos.get(leader_key)

        # Ghi nhận dấu chân Đội trưởng (Breadcrumb Trail) mỗi 110px trên cùng map (chỉ làm phương án dự phòng khi kẹt tường!).
        # v6.25: tự cắt tỉa vòng lặp (loop-pruning) khi Đội trưởng quay đầu lại gần điểm cũ (<= 180px), chấm dứt chạy ngược theo vòng cũ!
        if leader_pos is not None:
            l_mid = int(leader_ch.map_id)
            lx_t, ly_t = float(leader_pos[0]), float(leader_pos[1])
            if self._leader_trail:
                last_m, last_lx, last_ly = self._leader_trail[-1]
                if last_m != l_mid or math.hypot(lx_t - last_lx, ly_t - last_ly) > 650.0:
                    self._leader_trail.clear()
                    self._follower_trail_idx.clear()
            if (not self._leader_trail) or math.hypot(lx_t - self._leader_trail[-1][1], ly_t - self._leader_trail[-1][2]) >= 110.0:
                # Cắt tỉa nhánh vòng lặp cũ nếu Đội trưởng quay lại gần một điểm trước đó trên trail
                if len(self._leader_trail) >= 3:
                    for prune_i in range(len(self._leader_trail) - 2, -1, -1):
                        if math.hypot(lx_t - self._leader_trail[prune_i][1], ly_t - self._leader_trail[prune_i][2]) <= 180.0:
                            self._leader_trail = self._leader_trail[: prune_i + 1]
                            for fk in list(self._follower_trail_idx.keys()):
                                if self._follower_trail_idx[fk] >= len(self._leader_trail):
                                    self._follower_trail_idx[fk] = max(0, len(self._leader_trail) - 1)
                            break
                self._leader_trail.append((l_mid, lx_t, ly_t))
                if len(self._leader_trail) > 35:
                    drop_n = len(self._leader_trail) - 35
                    self._leader_trail = self._leader_trail[drop_n:]
                    for fk in list(self._follower_trail_idx.keys()):
                        self._follower_trail_idx[fk] = max(0, self._follower_trail_idx[fk] - drop_n)

        for slot_key, sc in list(slots_cfg.items()):
            if slot_key == leader_key or not sc.get("follow", False):
                continue
            # Đang làm sự kiện HOẶC đang được Né Tuyệt Sát / AoE / Freeze Boss điều khiển -> NHƯỜNG QUYỀN 100%, không overlap!
            if slot_key in self._event_active_slots or slot_key in self._boss_active_slots:
                self._follower_dash_hold.pop(slot_key, None)
                continue
            parsed = self._parse_slot_key(slot_key)
            if parsed is None:
                continue
            g_idx, s_idx = parsed
            slot = self._get_slot_widget(g_idx, s_idx)
            if slot is None or not slot.is_open:
                continue
            if self._is_manual_override(slot_key, now):
                continue
            # Đang vận hái/đọc kệ sách/đập vẫn thạch (0x5c state=0) -> đứng yên tuyệt đối tránh bị hủy!
            if now < self._follower_channeling_until.get(slot_key, 0.0):
                slot.release_all_move_keys()
                continue

            # Đội trưởng tử vong -> thành viên đứng yên chờ hồi sinh
            if self._leader_dead:
                slot.release_all_move_keys()
                continue

            f_ch = self._slot_char.get(slot_key)
            if f_ch is None or f_ch.map_id < 0:
                continue

            # Trường hợp A: Khác Map với Đội trưởng
            if f_ch.map_id != leader_ch.map_id:
                # A1) Nếu Đội trưởng vừa bước vào Khe Nứt 'Khích' / Linh Vực (SEND 0x12) từ đúng map của thành viên:
                #     chạy tới đúng tọa độ cổng Khe Nứt rồi tự gửi 0x12 chui vào (KHÔNG tele 0x11 vào map phụ bản!)
                pend_r = self._pending_rift_enter
                if pend_r is not None and now < pend_r[0] and f_ch.map_id == pend_r[1]:
                    r_ch = pend_r[2]
                    if r_ch <= 0 or f_ch.channel <= 0 or f_ch.channel == r_ch:
                        f_pos_r = self._slot_pos.get(slot_key)
                        if f_pos_r is not None:
                            fx_r, fy_r = float(f_pos_r[0]), float(f_pos_r[1])
                            rx_r, ry_r = pend_r[3], pend_r[4]
                            d_r = math.hypot(rx_r - fx_r, ry_r - fy_r)
                            if d_r <= 220.0:
                                slot.release_all_move_keys()
                                self._follower_moving[slot_key] = False
                                if now - self._rift_enter_sent_ts.get(slot_key, 0.0) >= 3.5:
                                    self._rift_enter_sent_ts[slot_key] = now
                                    if slot.send_ws_bytes(pend_r[5]):
                                        self._log_activity(slot.display_name, "🌀 Đã tới cổng -> tự vào Khe Nứt (Khích) theo Đội trưởng!")
                                continue
                            else:
                                rvx, rvy = self._steer_avoid_portals(slot_key, fx_r, fy_r, rx_r - fx_r, ry_r - fy_r)
                                rlen = max(1.0, math.hypot(rvx, rvy))
                                rux, ruy = rvx / rlen, rvy / rlen
                                slot.set_move_keys_bg(
                                    up=(ruy < -0.25),
                                    down=(ruy > 0.25),
                                    left=(rux < -0.25),
                                    right=(rux > 0.25),
                                )
                                if (
                                    d_r > 360.0
                                    and (now - self._follower_last_dash_ts.get(slot_key, 0.0)) >= 1.6
                                    and not self._is_point_near_portal(slot_key, fx_r + rux * 192.0, fy_r + ruy * 192.0, 165.0)
                                ):
                                    self._follower_last_dash_ts[slot_key] = now
                                    slot.tap_dash_bg()
                                self._follower_moving[slot_key] = True
                                continue
                # A2) Map phụ bản / Linh Vực (map_id >= 200) không thể tele 0x11 trực tiếp -> bỏ qua 0x11 tránh spam lỗi
                slot.release_all_move_keys()
                self._follower_moving[slot_key] = False
                self._follower_stuck_pos.pop(slot_key, None)
                self._follower_sidestep_until.pop(slot_key, None)
                if (
                    leader_ch.map_id < 200
                    and now >= self._team_home_until
                    and now >= self._follower_pk_until.get(slot_key, 0.0)
                    and now - self._follower_last_tele_ts.get(slot_key, 0.0) >= 4.0
                ):
                    self._follower_last_tele_ts[slot_key] = now
                    l_ch_n = int(leader_ch.channel)
                    # Nếu Đội trưởng đang ở map không có Truyền Tống Trận (vd Địa Hỏa Ma Uyên) -> tự động 2 chặng qua map trung gian!
                    th_fl = None
                    try:
                        from knowledge_engine import get_two_hop_route

                        th_fl = get_two_hop_route(int(leader_ch.map_id))
                    except Exception:
                        th_fl = None
                    if th_fl is not None:
                        via_mid = int(th_fl["via_map_id"])
                        if f_ch.map_id != via_mid:
                            if l_ch_n > 0:
                                slot.send_ws_bytes(b"\x11" + encode_zigzag_varint(via_mid) + encode_zigzag_varint(l_ch_n - 1) + b"\x02")
                            else:
                                slot.send_ws_bytes(b"\x11" + encode_zigzag_varint(via_mid) + b"\x00\x00")
                        self._two_hop_walk[slot_key] = {
                            "via_map_id": via_mid,
                            "via_name": str(th_fl["via_map_name"]),
                            "target_map_id": int(leader_ch.map_id),
                            "target_name": leader_ch.map_name,
                            "door_x": float(th_fl["door_x"]),
                            "door_y": float(th_fl["door_y"]),
                            "expire_ts": now + 95.0,
                        }
                        self._log_activity(
                            slot.display_name,
                            f"🧭 Theo ĐT vào {leader_ch.map_name}: tele qua {th_fl['via_map_name']} rồi tự đi bộ xuyên cổng!",
                        )
                    elif l_ch_n > 0:
                        slot.send_ws_bytes(b"\x11" + encode_zigzag_varint(leader_ch.map_id) + encode_zigzag_varint(l_ch_n - 1) + b"\x02")
                        self._log_activity(slot.display_name, f"🌀 Tele thẳng sang {leader_ch.map_name} (Khu {l_ch_n}) theo Đội trưởng...")
                    else:
                        slot.send_ws_bytes(b"\x11" + encode_zigzag_varint(leader_ch.map_id) + b"\x00\x00")
                        self._log_activity(slot.display_name, f"🌀 Tele sang {leader_ch.map_name} theo Đội trưởng...")
                continue

            # Trường hợp B: Cùng Map nhưng khác Khu -> Đổi khu (0x15)
            if leader_ch.channel > 0 and f_ch.channel > 0 and f_ch.channel != leader_ch.channel:
                slot.release_all_move_keys()
                self._follower_moving[slot_key] = False
                self._follower_stuck_pos.pop(slot_key, None)
                self._follower_sidestep_until.pop(slot_key, None)
                if now >= self._follower_pk_until.get(slot_key, 0.0) and now - self._follower_last_ch_ts.get(slot_key, 0.0) >= 4.0:
                    self._follower_last_ch_ts[slot_key] = now
                    slot.send_ws_bytes(b"\x15\xc0\x02\x02\x02" + encode_zigzag_varint(leader_ch.channel - 1))
                    self._log_activity(slot.display_name, f"📺 Đổi sang Khu {leader_ch.channel} theo Đội trưởng...")
                continue

            # Trường hợp C: Cùng Map & Cùng Khu -> Chạy lần theo dấu chân Đội trưởng (Breadcrumb Trail) + Dash + Click gỡ kẹt!
            f_pos = self._slot_pos.get(slot_key)
            if f_pos is None or leader_pos is None:
                continue

            fx, fy, _ = f_pos
            lx, ly, _ = leader_pos
            dx = lx - fx
            dy = ly - fy
            dist_to_leader = math.hypot(dx, dy)
            was_moving = self._follower_moving.get(slot_key, False)

            # Khi đang trong 12s sau khi hạ Boss và ở gần Đội trưởng -> bước qua gom đồ Boss đã lọc & giữ chân chờ nhặt xong!
            f_in_boss_kill = (now < self._boss_kill_loot_until.get(slot_key, 0.0)) and (now >= self._bag_full_until.get(slot_key, 0.0))
            f_max_leader_d = 720.0
            if f_in_boss_kill and dist_to_leader <= f_max_leader_d:
                ftable = self._active_drops.get(slot_key)
                if ftable:
                    best_fdrop = None
                    best_fscore = 1e9
                    f_has_close = False
                    f_eff_pid = self._slot_pids.get(slot_key, 0)
                    f_bl = self._loot_blacklist.get(slot_key)
                    f_walk_r = 720.0
                    for fdid, fd in list(ftable.items()):
                        if f_bl is not None and now < f_bl.get(fdid, 0.0):
                            ftable.pop(fdid, None)
                            continue
                        if not self._is_boss_loot_allowed(fd):
                            continue
                        f_own = int(fd.get("owner_pid", 0))
                        fdist = math.hypot(fd["x"] - fx, fd["y"] - fy)
                        if fdist <= self.LOOT_WALK_STOP:
                            f_has_close = True
                        elif fdist <= f_walk_r:
                            f_pen = 0.0 if f_own == 0 else 40.0
                            fsc = fdist + f_pen
                            if fsc < best_fscore:
                                best_fscore = fsc
                                best_fdrop = fd
                    if best_fdrop is not None:
                        ldx, ldy = self._steer_avoid_portals(slot_key, fx, fy, best_fdrop["x"] - fx, best_fdrop["y"] - fy)
                        dz_l = 20.0
                        slot.set_move_keys_bg(up=(ldy < -dz_l), down=(ldy > dz_l), left=(ldx < -dz_l), right=(ldx > dz_l))
                        self._follower_moving[slot_key] = True
                        continue
                    elif f_has_close:
                        if self._follower_moving.get(slot_key, False):
                            self._follower_moving[slot_key] = False
                            slot.release_all_move_keys()
                        continue

            if was_moving:
                if dist_to_leader <= 75.0:
                    self._follower_moving[slot_key] = False
                    slot.release_all_move_keys()
                    self._follower_stuck_pos.pop(slot_key, None)
                    self._follower_sidestep_until.pop(slot_key, None)
                    self._follower_dash_hold.pop(slot_key, None)
                    self._follower_use_trail_until.pop(slot_key, None)
                    continue
            else:
                if dist_to_leader <= 105.0:
                    slot.release_all_move_keys()
                    continue
                self._follower_moving[slot_key] = True
                self._follower_stuck_pos[slot_key] = (fx, fy, now)

            # Giảm độ trễ gói vị trí 0x09 trên cửa sổ thu nhỏ bên phải khi đang chạy đuổi xa (> 300px)
            if dist_to_leader > 300.0:
                slot.boost_fps_temporarily(2.0)

            # Giữ ổn định hướng chạy trong 0.30s ngay sau khi Dash (chờ 0x09 cập nhật vị trí mới, chống quay đầu 180° sau Dash!)
            d_hold = self._follower_dash_hold.get(slot_key)
            if d_hold is not None:
                if now < d_hold[0] and dist_to_leader > 110.0:
                    slot.set_move_keys_bg(up=d_hold[1], down=d_hold[2], left=d_hold[3], right=d_hold[4])
                    continue
                self._follower_dash_hold.pop(slot_key, None)

            # v6.25: Mặc định chạy THẲNG tới tọa độ hiện tại của Đội trưởng (lx, ly) + lệch vị trí đứng riêng (Desync) để không chồng bóng!
            fl_ox, fl_oy = self._desync_offset(slot_key, int(leader_ch.map_id), "follow", max_r=75.0)
            tx_f, ty_f = lx + fl_ox, ly + fl_oy
            use_trail = now < self._follower_use_trail_until.get(slot_key, 0.0)
            if use_trail and dist_to_leader > 260.0 and self._leader_trail and self._leader_trail[-1][0] == int(leader_ch.map_id):
                n_tr = len(self._leader_trail)
                best_ti = -1
                for i_tr in range(n_tr - 1, -1, -1):
                    wx_i, wy_i = self._leader_trail[i_tr][1], self._leader_trail[i_tr][2]
                    d_i = math.hypot(wx_i - fx, wy_i - fy)
                    if 160.0 <= d_i <= 450.0:
                        best_ti = i_tr
                        break
                if best_ti >= 0:
                    cand_x, cand_y = self._leader_trail[best_ti][1], self._leader_trail[best_ti][2]
                    if math.hypot(cand_x - fx, cand_y - fy) < dist_to_leader * 0.95:
                        tx_f, ty_f = cand_x, cand_y
                        self._follower_trail_idx[slot_key] = best_ti
            else:
                self._follower_trail_idx.pop(slot_key, None)

            # Dùng KPM2 A* vạch đường mượt khi Đội trưởng ở xa (> 220px) & không có tầm nhìn thẳng -> tránh kẹt tường/đảo!
            if not use_trail and dist_to_leader > 220.0:
                tx_f, ty_f = self._nav_step_target(
                    int(leader_ch.map_id),
                    fx,
                    fy,
                    tx_f,
                    ty_f,
                    portals=self._known_portals.get(int(leader_ch.map_id)),
                    min_dist=220.0,
                )

            tdx, tdy = tx_f - fx, ty_f - fy

            # Nếu đang trong pha lách tường (0.60s) -> giữ hướng vuông góc để trượt qua vật cản
            side = self._follower_sidestep_until.get(slot_key)
            if side is not None and now < side[0]:
                _, sdx, sdy = side
                slot.set_move_keys_bg(up=(sdy < 0), down=(sdy > 0), left=(sdx < 0), right=(sdx > 0))
                continue
            elif side is not None:
                self._follower_sidestep_until.pop(slot_key, None)
                self._follower_stuck_pos[slot_key] = (fx, fy, now)

            # Kiểm tra kẹt vật cản (0.45s không nhích > 22px):
            # - Mức 1 (0.45s): kích hoạt bám dấu chân Đội trưởng (_leader_trail) 2.5s để đi vòng qua tường.
            # - Mức 2 (1.05s): vẫn kẹt -> bật lách vuông góc 0.60s (bỏ click_canvas_frac_bg tránh click-to-move giằng ngược WASD!).
            st = self._follower_stuck_pos.get(slot_key)
            if st is None or math.hypot(fx - st[0], fy - st[1]) > 22.0:
                self._follower_stuck_pos[slot_key] = (fx, fy, now)
            elif now - st[2] >= 0.45:
                if not use_trail:
                    self._follower_use_trail_until[slot_key] = now + 2.5
                if now - st[2] >= 1.05:
                    sign = self._follower_sidestep_dir.get(slot_key, 1)
                    self._follower_sidestep_dir[slot_key] = -sign
                    sdx = -tdy * sign
                    sdy = tdx * sign
                    self._follower_sidestep_until[slot_key] = (
                        now + 0.60,
                        1 if sdx > 20 else (-1 if sdx < -20 else 0),
                        1 if sdy > 20 else (-1 if sdy < -20 else 0),
                    )
                    self._follower_stuck_pos[slot_key] = (fx, fy, now)
                    continue

            dz = 36.0
            k_up = tdy < -dz
            k_down = tdy > dz
            k_left = tdx < -dz
            k_right = tdx > dz
            slot.set_move_keys_bg(
                up=k_up,
                down=k_down,
                left=k_left,
                right=k_right,
            )
            # Đuổi theo Đội trưởng bằng Shift Dash khi bị tụt xa > 480px (CD 1.6s) và đang hướng thẳng về đích
            if (
                dist_to_leader > 480.0
                and (k_up or k_down or k_left or k_right)
                and (now - self._follower_last_dash_ts.get(slot_key, 0.0)) >= 1.6
            ):
                tlen_d = max(1.0, math.hypot(tdx, tdy))
                dash_ux = (1.0 if k_right else (-1.0 if k_left else 0.0))
                dash_uy = (1.0 if k_down else (-1.0 if k_up else 0.0))
                dnorm = max(1.0, math.hypot(dash_ux, dash_uy))
                align_dot = (dash_ux / dnorm) * (tdx / tlen_d) + (dash_uy / dnorm) * (tdy / tlen_d)
                if align_dot >= 0.70:
                    self._follower_last_dash_ts[slot_key] = now
                    slot.tap_dash_bg()
                    # Giữ ổn định hướng phím 0.30s sau khi Dash để gói 0x09 cũ không gây quay đầu 180°
                    self._follower_dash_hold[slot_key] = (now + 0.30, k_up, k_down, k_left, k_right)

