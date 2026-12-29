"""Khai Khẩu (Rift Opening Turbo Burst) mixin for AutoHelperModule (Giai Đoạn 3A)."""
from __future__ import annotations

import math
import time
from typing import Any, Dict, List, Optional, Tuple

from packet_decoder import encode_zigzag_varint


class KhaiKhauMixin:
    def _update_kk_countdown_label(self, now: float) -> None:
        if not hasattr(self, "lbl_kk_status") or not self.isVisible():
            return
        if not self._khai_khau_armed and not self._kk_burst_targets:
            if self.lbl_kk_status.isVisible():
                self.lbl_kk_status.setVisible(False)
            return
        lines: List[str] = []
        for eid, arm in list(self._khai_khau_armed.items()):
            o_est = float(arm.get("open_est_ts", 0.0) or 0.0)
            ph2 = float(arm.get("phase2_ts", 0.0) or 0.0)
            mnm = str(arm.get("map_name") or f"Map #{arm.get('map_id', '')}")
            burst_on = any(k[1] == eid for k in self._kk_burst_targets.keys())
            if ph2 > 0.0 and (now - ph2) <= 10.0:
                lines.append(f"⚡ Khe #{eid} ({mnm}): ĐANG MỞ · {'🟢 TURBO!' if burst_on else 'Chờ vào'}")
            elif o_est > now:
                rem = int(round(o_est - now))
                lines.append(f"⚡ Canh Khai Khẩu #{eid} ({mnm}): còn {rem}s {'· 🟢 Đã nạp Turbo!' if burst_on else ''}")
        if lines:
            self.lbl_kk_status.setText("\n".join(lines[:2]))
            if not self.lbl_kk_status.isVisible():
                self.lbl_kk_status.setVisible(True)
        elif self.lbl_kk_status.isVisible():
            self.lbl_kk_status.setVisible(False)


    def _arm_khai_khau_burst(
        self,
        group_idx: int,
        slot_idx: int,
        slot_key: str,
        eid: int,
        map_id: int,
        portal_eid: int,
        map_name: str,
        duration_sec: float = 2.8,
        immediate_shot: bool = False,
    ) -> None:
        """Kích hoạt nhịp bắn Turbo 35ms (SEND 0x12 trực tiếp qua WebSocket, không cần chờ hộp thoại UI hiện!)."""
        now = time.monotonic()
        sk_k = (slot_key, int(eid))
        payload = b"\x12" + encode_zigzag_varint(int(portal_eid))
        cur = self._kk_burst_targets.get(sk_k)
        exp_ts = now + max(0.8, float(duration_sec))
        if cur is None:
            self._kk_burst_targets[sk_k] = {
                "group_idx": int(group_idx),
                "slot_idx": int(slot_idx),
                "map_id": int(map_id),
                "portal_eid": int(portal_eid),
                "payload": payload,
                "expire_ts": exp_ts,
                "sent": 0,
                "max_shots": 75,
            }
            sl_now = self._get_slot_widget(group_idx, slot_idx)
            if sl_now is not None and sl_now.is_open:
                self._log_activity(
                    sl_now.display_name,
                    f"⚡ Khai Khẩu TURBO (35ms): Nạp sẵn lệnh vào khe #{eid} ({map_name})!",
                )
        else:
            cur["expire_ts"] = max(float(cur["expire_ts"]), exp_ts)
            cur["group_idx"] = int(group_idx)
            cur["slot_idx"] = int(slot_idx)
        if immediate_shot:
            sl_now = self._get_slot_widget(group_idx, slot_idx)
            if sl_now is not None and sl_now.is_open:
                sl_now.send_ws_bytes(payload)
                self._kk_burst_targets[sk_k]["sent"] += 1
        if not self._kk_burst_timer.isActive():
            self._kk_burst_timer.start()


    def _tick_khai_khau_burst(self) -> None:
        """Bắn SEND 0x12 mỗi 35ms trong 2s vàng trước/lúc khe mở; tự ngắt NGAY (<35ms) khi đã vào khe hoặc có chủ!"""
        if not self._kk_burst_targets:
            self._kk_burst_timer.stop()
            return
        now = time.monotonic()
        for sk_k, info in list(self._kk_burst_targets.items()):
            slot_key, eid = sk_k
            if now >= float(info["expire_ts"]) or int(info["sent"]) >= int(info["max_shots"]):
                self._kk_burst_targets.pop(sk_k, None)
                continue
            if (
                not self.is_khai_khau_master_enabled()
                or not bool(self._slot_cfg(slot_key).get("auto_khai_khau", False))
                or self._slot_dead.get(slot_key, False)
            ):
                self._kk_burst_targets.pop(sk_k, None)
                continue
            ch = self._slot_char.get(slot_key)
            if ch is None or int(ch.map_id) != int(info["map_id"]):
                # Đã chuyển map vào trong khe (hoặc rời map) -> dừng tức thì!
                self._kk_burst_targets.pop(sk_k, None)
                continue
            arm = self._khai_khau_armed.get(eid)
            if arm is not None and arm.get("owner") and arm.get("phase2_ts", 0.0) > 0.0 and (now - arm["phase2_ts"]) > 0.45:
                self._kk_burst_targets.pop(sk_k, None)
                continue
            sl = self._get_slot_widget(info["group_idx"], info["slot_idx"])
            if sl is None or not sl.is_open:
                self._kk_burst_targets.pop(sk_k, None)
                continue
            sl.send_ws_bytes(info["payload"])
            info["sent"] = int(info["sent"]) + 1
        if not self._kk_burst_targets:
            self._kk_burst_timer.stop()


    def handle_khai_khau_rifts(
        self,
        group_idx: int,
        slot_idx: int,
        slot_key: str,
        rifts_by_map: Dict[int, List[dict]],
    ) -> None:
        """Nhận danh sách Khe nứt / Linh Vực / Cổ Phủ từ RECV 0x7b:
        - CHỈ đánh dấu armed những khe được nhìn thấy từ lúc đếm ngược (phase=1, chưa có chủ).
        - Khe đã mở sẵn (phase=2) khi mới thấy lần đầu -> đưa vào ignored (bỏ qua 100%).
        - Theo dõi chính xác mốc mở theo giây + kích hoạt Turbo 35ms trước 1.8s và bắn tức thì (<1ms, không chặn cooldown) lúc vừa mở!
        """
        now = time.monotonic()
        ch_cur = self._slot_char.get(slot_key)
        want_kk = self.is_khai_khau_master_enabled() and bool(self._slot_cfg(slot_key).get("auto_khai_khau", False))
        sl_cur = self._get_slot_widget(group_idx, slot_idx) if want_kk else None
        pos_cur = self._slot_pos.get(slot_key)

        for mid, rlist in rifts_by_map.items():
            if not rlist:
                continue
            self._khai_khau_rifts[int(mid)] = (now + 12.0, list(rlist))
            for r in rlist:
                eid = int(r.get("eid", 0))
                if eid <= 0:
                    continue
                ph = int(r.get("phase", 0))
                owner = str(r.get("owner") or "").strip()
                r_ch = int(r.get("channel", 0) or 0)
                rem_i = int(r.get("rem_sec", 0) or 0)
                if ph == 1 and not owner:
                    self._khai_khau_ignored.discard(eid)
                    arm = self._khai_khau_armed.get(eid)
                    if arm is None:
                        arm = {
                            "eid": eid,
                            "portal_eid": int(r.get("portal_eid", 1_000_000 + eid)),
                            "etype": int(r.get("etype", 0)),
                            "map_id": int(mid),
                            "map_name": str(r.get("map_name") or ""),
                            "channel": r_ch,
                            "cx": float(r.get("cx", 0.0)),
                            "cy": float(r.get("cy", 0.0)),
                            "armed_ts": now,
                            "phase2_ts": 0.0,
                            "last_rem": rem_i,
                            "open_est_ts": (now + rem_i) if rem_i > 0 else 0.0,
                            "owner": "",
                            "ph2_instant_fired": set(),
                        }
                        self._khai_khau_armed[eid] = arm
                    else:
                        arm["cx"] = float(r.get("cx", arm["cx"]))
                        arm["cy"] = float(r.get("cy", arm["cy"]))
                        arm["channel"] = r_ch
                        prev_rem = int(arm.get("last_rem", 999))
                        if 0 < rem_i < prev_rem:
                            arm["last_rem"] = rem_i
                            arm["open_est_ts"] = now + rem_i
                        elif rem_i == 0 and prev_rem > 0:
                            arm["last_rem"] = 0
                            arm["open_est_ts"] = now
                    # Kích hoạt Turbo Burst 35ms ngay khi còn <= 2s (hoặc <= 1.8s theo đồng hồ nội bộ) và đứng trong tầm 220px!
                    open_est = float(arm.get("open_est_ts", 0.0))
                    near_open = (rem_i <= 2) or (open_est > 0.0 and (open_est - now) <= 1.85)
                    if (
                        near_open
                        and want_kk
                        and sl_cur is not None
                        and sl_cur.is_open
                        and ch_cur is not None
                        and ch_cur.map_id == int(mid)
                        and (r_ch <= 0 or ch_cur.channel <= 0 or r_ch == ch_cur.channel)
                        and pos_cur is not None
                        and not self._slot_dead.get(slot_key, False)
                    ):
                        dist_kk = math.hypot(float(pos_cur[0]) - float(arm["cx"]), float(pos_cur[1]) - float(arm["cy"]))
                        if dist_kk <= 220.0:
                            self._arm_khai_khau_burst(
                                group_idx,
                                slot_idx,
                                slot_key,
                                eid,
                                int(mid),
                                int(arm["portal_eid"]),
                                arm["map_name"],
                                duration_sec=3.0,
                                immediate_shot=(rem_i <= 1),
                            )
                elif ph == 2:
                    # Phát hiện ngay lúc vừa vào (<1s) nếu bất kỳ acc nào của mình vừa ăn thành công Khai Khẩu!
                    if owner and eid not in self._khai_khau_won_eids:
                        ow_low = owner.lower()
                        for w_sk, w_ch in list(self._slot_char.items()):
                            if w_ch is not None and (w_ch.name or "").strip().lower() == ow_low:
                                self._khai_khau_won_eids.add(eid)
                                if len(self._khai_khau_won_eids) > 128:
                                    self._khai_khau_won_eids.clear()
                                    self._khai_khau_won_eids.add(eid)
                                m_nm_w = str(r.get("map_name") or f"Map #{mid}")
                                st_w = str(r.get("status") or "")
                                msg_w = f"🏆 KHAI KHẨU THÀNH CÔNG (×2 quà)! Khe #{eid} · {m_nm_w} ({st_w})"
                                self._log_activity(w_ch.name, msg_w)
                                self.personal_notice_ready.emit(w_sk, f"🏆 Khai Khẩu · {w_ch.name}", msg_w, "boss_reward")
                                self.context.show_toast(
                                    f"🏆 Khai Khẩu thành công · {w_ch.name}!",
                                    f"Khe #{eid} · {m_nm_w}\n{st_w}",
                                    accent_color="#f2cc60",
                                    timeout_ms=8000,
                                )
                                break
                    arm = self._khai_khau_armed.get(eid)
                    if arm is None:
                        # Đã mở sẵn trước khi thấy -> bỏ qua vĩnh viễn!
                        self._khai_khau_ignored.add(eid)
                        continue
                    if owner:
                        arm["owner"] = owner
                    status_str = str(r.get("status") or "")
                    is_sealed = "phong ấn" in status_str.lower()
                    if is_sealed:
                        # Khe vừa chuyển phase=2 nhưng đang còn Phong ấn (vd Huyết Hải Khích 12/12 hộ khe)
                        # -> giữ armed chờ gỡ phong ấn, chưa tính phase2_ts và chưa đốt lượt bắn 0x12!
                        continue
                    if arm.get("phase2_ts", 0.0) <= 0.0:
                        arm["phase2_ts"] = now
                    # Bắn tức thì (< 1ms, BỎ QUA MỌI COOLDOWN ở phát đầu tiên) ngay khoảnh khắc khe mở (phase=2, không phong ấn)!
                    if (
                        want_kk
                        and sl_cur is not None
                        and sl_cur.is_open
                        and ch_cur is not None
                        and ch_cur.map_id == int(mid)
                        and (r_ch <= 0 or ch_cur.channel <= 0 or r_ch == ch_cur.channel)
                        and pos_cur is not None
                        and not self._slot_dead.get(slot_key, False)
                    ):
                        dist_kk = math.hypot(float(pos_cur[0]) - float(arm["cx"]), float(pos_cur[1]) - float(arm["cy"]))
                        # Riêng Hư Thiên Khích (etype=0x14, khe ẩn trong vòng 10 ô): vừa chuyển phase=2 -> bắn ngay Thần Thức Tảo (0ms) tại tâm!
                        if int(arm.get("etype", 0)) == 0x14 and not arm.get("ht_scanned_0ms") and dist_kk <= 360.0:
                            arm["ht_scanned_0ms"] = True
                            sl_cur.send_ws_bytes(b"\x15\xbd\x05\x00")
                        if dist_kk <= 220.0 and (not owner or (now - arm["phase2_ts"]) <= 0.6):
                            fired_set = arm.setdefault("ph2_instant_fired", set())
                            first_ph2 = slot_key not in fired_set
                            if first_ph2:
                                fired_set.add(slot_key)
                                self._log_activity(
                                    sl_cur.display_name,
                                    f"⚡ Khai Khẩu: Khe #{eid} ({arm['map_name']}) VỪA MỞ -> bắn tức thì + Turbo 35ms!",
                                )
                            self._arm_khai_khau_burst(
                                group_idx,
                                slot_idx,
                                slot_key,
                                eid,
                                int(mid),
                                int(arm["portal_eid"]),
                                arm["map_name"],
                                duration_sec=2.0,
                                immediate_shot=first_ph2,
                            )

        # Dọn các bản ghi cũ hết hạn
        for old_m in [m for m, (exp, _) in self._khai_khau_rifts.items() if now >= exp]:
            self._khai_khau_rifts.pop(old_m, None)
        for old_e in [
            e for e, a in self._khai_khau_armed.items()
            if (a.get("phase2_ts", 0.0) > 0.0 and (now - a["phase2_ts"]) > 15.0)
            or (now - a.get("armed_ts", now)) > 240.0
        ]:
            self._khai_khau_armed.pop(old_e, None)
        if len(self._khai_khau_ignored) > 256:
            self._khai_khau_ignored.clear()


    def _tick_khai_khau_slot(self, slot_key: str, parsed_chk: Tuple[int, int], slot: Any, fx: float, fy: float, now: float) -> bool:
        ch_kk = self._slot_char.get(slot_key)
        if ch_kk is not None and ch_kk.map_id >= 0:
            kk_entry = self._khai_khau_rifts.get(ch_kk.map_id)
            if kk_entry is not None and now < kk_entry[0]:
                best_kk = None
                best_kk_score = 1e18
                for r in kk_entry[1]:
                    eid_k = int(r.get("eid", 0))
                    arm_k = self._khai_khau_armed.get(eid_k)
                    if arm_k is None or eid_k in self._khai_khau_ignored:
                        continue  # Bỏ qua 100% khe đã mở sẵn trước khi vào map!
                    r_ch_k = int(r.get("channel", 0) or 0)
                    if r_ch_k > 0 and (ch_kk.channel <= 0 or r_ch_k != ch_kk.channel):
                        continue
                    ph_k = int(r.get("phase", 0))
                    owner_k = str(r.get("owner") or "").strip()
                    ph2_ts = float(arm_k.get("phase2_ts", 0.0))
                    tries_k, _ = self._khai_khau_sent.get((slot_key, eid_k), (0, 0.0))
                    if ph_k == 2:
                        if tries_k >= 18 or (ph2_ts > 0.0 and (now - ph2_ts) > 4.5):
                            continue
                        if owner_k and ph2_ts > 0.0 and (now - ph2_ts) > 1.2:
                            continue
                    kx, ky = float(r.get("cx", 0.0)), float(r.get("cy", 0.0))
                    if kx <= 0.0 and ky <= 0.0:
                        continue
                    kd = math.hypot(kx - fx, ky - fy)
                    # Ưu tiên khe sắp mở nhất (rem_sec nhỏ nhất / đã phase=2), rồi tới gần nhất
                    rem_k = 0 if ph_k == 2 else int(r.get("rem_sec", 99))
                    sc_k = rem_k * 100.0 + kd
                    if sc_k < best_kk_score:
                        best_kk_score = sc_k
                        best_kk = (r, arm_k, kx, ky, kd)

                if best_kk is not None:
                    r_k, arm_k, kx, ky, kd = best_kk
                    eid_k = int(r_k["eid"])
                    ph_k = int(r_k.get("phase", 1))
                    rem_k = int(r_k.get("rem_sec", 0))
                    self._event_active_slots.add(slot_key)
                    self._yield_farm_to_activity(slot_key, slot, now, stop_gc=(kd <= 55.0))
                    lkey_k = (slot_key, eid_k)
                    if now >= self._khai_khau_logged.get(lkey_k, 0.0):
                        self._khai_khau_logged[lkey_k] = now + 20.0
                        self._log_activity(
                            slot.display_name,
                            f"⚡ Khai Khẩu: Phát hiện khe #{eid_k} ({r_k.get('map_name', '')}) sắp mở còn {rem_k}s tại ({int(kx)},{int(ky)}) -> tự chạy tới canh sẵn!",
                        )
                    is_sealed_k = "phong ấn" in str(r_k.get("status") or "").lower()
                    open_est_k = float(arm_k.get("open_est_ts", 0.0))
                    should_turbo_k = (ph_k == 2 and not is_sealed_k) or (
                        ph_k == 1 and (rem_k <= 2 or (open_est_k > 0.0 and (open_est_k - now) <= 1.85))
                    )
                    # Đã vào tầm tương tác cổng (<= 220px) & còn <= 2s -> nạp sẵn Turbo 35ms ngay cả khi đang đi nốt vài bước vào tâm!
                    if kd <= 220.0 and should_turbo_k:
                        self._arm_khai_khau_burst(
                            parsed_chk[0],
                            parsed_chk[1],
                            slot_key,
                            eid_k,
                            int(ch_kk.map_id),
                            int(arm_k["portal_eid"]),
                            str(arm_k.get("map_name") or ""),
                            duration_sec=2.8,
                            immediate_shot=False,
                        )
                    if kd > 55.0:
                        # Theo dõi kẹt tường khi chạy tới khe nứt -> dùng NavGrid A* hoặc trượt mép tường ±85°!
                        kk_st = self._kk_stuck.get(slot_key)
                        if kk_st is None or math.hypot(fx - kk_st[0], fy - kk_st[1]) > 22.0:
                            self._kk_stuck[slot_key] = (fx, fy, now)
                        aim_kx, aim_ky = kx, ky
                        kk_slide = self._kk_slide_until.get(slot_key)
                        if kk_st is not None and (now - kk_st[2]) >= 0.75 and kd > 140.0:
                            k_dl = max(1.0, math.hypot(kx - fx, ky - fy))
                            self._nav_grid.record_wall_contact(
                                ch_kk.map_id, kk_st[0], kk_st[1], fx, fy, True, (kx - fx) / k_dl, (ky - fy) / k_dl
                            )
                            prev_side = kk_slide[1] if kk_slide is not None else 1
                            new_side = -prev_side if (kk_slide is not None and now < kk_slide[0]) else prev_side
                            self._kk_slide_until[slot_key] = (now + 1.4, new_side)
                            self._kk_stuck[slot_key] = (fx, fy, now)
                            kk_slide = self._kk_slide_until[slot_key]
                        if kd > 220.0:
                            kk_wp = self._nav_grid.find_next_waypoint(
                                ch_kk.map_id, fx, fy, kx, ky,
                                portals=self._known_portals.get(ch_kk.map_id),
                                max_nodes=1200,
                            )
                            if kk_wp is not None:
                                aim_kx, aim_ky = float(kk_wp[0]), float(kk_wp[1])
                        kvx, kvy = aim_kx - fx, aim_ky - fy
                        if kk_slide is not None and now < kk_slide[0]:
                            ang_s = math.atan2(kvy, kvx) + math.radians(85.0 * kk_slide[1])
                            kvx, kvy = math.cos(ang_s) * 200.0, math.sin(ang_s) * 200.0
                        kvx, kvy = self._steer_avoid_portals(slot_key, fx, fy, kvx, kvy)
                        klen = max(1.0, math.hypot(kvx, kvy))
                        kux, kuy = kvx / klen, kvy / klen
                        slot.set_move_keys_bg(
                            up=(kuy < -0.25),
                            down=(kuy > 0.25),
                            left=(kux < -0.25),
                            right=(kux > 0.25),
                        )
                        if (
                            kd > 280.0
                            and (kk_slide is None or now >= kk_slide[0])
                            and (now - self._boss_last_dash_ts.get(slot_key, 0.0)) >= 1.25
                            and not self._is_point_near_portal(slot_key, fx + kux * 192.0, fy + kuy * 192.0, 165.0)
                        ):
                            self._boss_last_dash_ts[slot_key] = now
                            slot.tap_dash_bg()
                        self._boss_moving[slot_key] = True
                        return True
                    else:
                        # Đã đứng đúng tâm khe nứt (<= 55px) -> đứng im canh sẵn; Turbo 35ms đã tự lo bắn SEND 0x12 ở trên!
                        if self._boss_moving.get(slot_key, False):
                            self._boss_moving[slot_key] = False
                            slot.release_all_move_keys()
                        return True
        return False
