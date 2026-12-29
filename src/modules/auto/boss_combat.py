"""Boss Combat, AoE/Ultimate Dodge & All-in Dash mixin for AutoHelperModule (Giai Đoạn 3B)."""
from __future__ import annotations

import math
import random
import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from PySide6.QtCore import QTimer

from boss_catalog import BOSS_ID_TO_INFO, MAP_ID_TO_NAME, UYEN_BOSS_TYPES
from boss_patterns import get_weapon_combat_band
from packet_decoder import encode_zigzag_varint


class AutoBossCombatMixin:
    def handle_boss_spawns(self, slot_key: str, spawns: List[dict]) -> None:
        """Ghi nhận thực thể Boss thật từ RECV 0x49 (kèm tọa độ pixel & boss_type để bám 10Hz trên mọi Khu!)."""
        now = time.monotonic()
        rt_map = self._realtime_bosses.setdefault(slot_key, {})
        for sp in spawns:
            eid = int(sp.get("eid", 0) or 0)
            if eid <= 0:
                continue
            hp_v = int(sp.get("hp", 0) or 0)
            bnm_sp = str(sp.get("name") or "").strip().lower()
            if bnm_sp and bnm_sp != "boss":
                self._recent_slot_boss_names[slot_key] = (bnm_sp, now + 15.0)
            if hp_v <= 0:
                rt_map.pop(eid, None)
                continue
            prev_rt = rt_map.get(eid)
            prev_mhp = int(prev_rt.get("max_hp", 0) or 0) if prev_rt else 0
            mhp_v = max(int(sp.get("max_hp", 0) or 0), prev_mhp, hp_v)
            rt_map[eid] = {
                "eid": eid,
                "boss_type": int(sp.get("boss_type", 0) or 0),
                "name": str(sp.get("name") or "Boss"),
                "x": float(sp.get("x", 0)),
                "y": float(sp.get("y", 0)),
                "hp": hp_v,
                "max_hp": mhp_v,
                "ts": now,
            }


    def handle_boss_engaged(self, slot_key: str, info: dict) -> None:
        """Ghi nhận nhân vật vừa đánh trúng Boss thật (RECV 0x4c) để nhận diện chính xác khi tử vong trên mọi Khu."""
        self._last_boss_engaged[slot_key] = (
            time.monotonic(),
            str(info.get("boss_name") or "Boss"),
            int(info.get("boss_type", 0) or 0),
        )


    def _get_live_boss_targets(
        self, slot_key: str, fx: float, fy: float, now: float, max_dist: float = 2000.0
    ) -> List[dict]:
        """Trả về danh sách Boss đang sống gần nhân vật (ưu tiên tọa độ 10Hz từ 0x49+0x46 -> 0x58 -> 0x59)."""
        out: List[dict] = []
        seen_names: Set[str] = set()
        # 1. Nguồn chính xác nhất: thực thể Boss realtime 10Hz từ 0x49 + 0x46 (đúng trên mọi Khu kể cả Khu 24!)
        ch = self._slot_char.get(slot_key)
        rt_map = self._realtime_bosses.get(slot_key)
        if rt_map:
            for eid, rec in list(rt_map.items()):
                if now - float(rec.get("ts", 0.0)) > 20.0 or int(rec.get("hp", 0)) <= 0:
                    rt_map.pop(eid, None)
                    continue
                bx, by = float(rec["x"]), float(rec["y"])
                dist = math.hypot(bx - fx, by - fy)
                if dist <= max_dist:
                    bt = int(rec.get("boss_type", 0) or 0)
                    nm = str(rec.get("name") or "Boss")
                    reach = float(BOSS_ID_TO_INFO.get(bt, {}).get("reach", 60.0) or 60.0)
                    hp_now = int(rec.get("hp", 0) or 0)
                    mhp_ref = int(rec.get("max_hp", 0) or 0)
                    # Đối chiếu max_hp chuẩn từ 0x58 (_live_bosses) để tính % HP chính xác kể cả khi vào Boss muộn!
                    if ch is not None and ch.map_id >= 0 and self._live_bosses:
                        nm_l = nm.lower()
                        for lb in self._live_bosses.values():
                            if lb.map_id != ch.map_id or lb.max_hp <= 0:
                                continue
                            if ch.channel > 0 and lb.channel > 0 and lb.channel != ch.channel:
                                continue
                            if (bt > 0 and int(getattr(lb, "boss_id", 0) or 0) == bt) or (
                                nm_l != "boss" and str(getattr(lb, "boss_name", "") or "").lower() == nm_l
                            ):
                                mhp_ref = max(mhp_ref, int(lb.max_hp))
                                break
                    hp_pct = (hp_now * 100.0 / mhp_ref) if (mhp_ref > 0 and hp_now > 0) else 100.0
                    out.append({"x": bx, "y": by, "reach": reach, "name": nm, "boss_type": bt, "dist": dist, "hp_pct": hp_pct, "source": "realtime"})
                    seen_names.add(nm.lower())
        # 2. Nguồn phụ: 0x58 (LiveBossState dùng boss_name & boss_id!)
        dead_names = getattr(self, "_recent_dead_boss_names", None) or {}
        if ch is not None and ch.map_id >= 0 and self._live_bosses:
            for b in self._live_bosses.values():
                if b.hp <= 0 or b.map_id != ch.map_id:
                    continue
                if ch.channel > 0 and b.channel > 0 and b.channel != ch.channel:
                    continue
                nm = str(getattr(b, "boss_name", "") or "Boss")
                nm_low = nm.lower()
                if nm_low in seen_names:
                    continue
                # Bỏ qua bản ghi 0x58 cũ của Boss vừa bị hạ (chờ server phát bản tin 0x58 mới xóa hẳn)
                if now < float(dead_names.get(nm_low, 0.0)):
                    continue
                bx = float(b.x) * 64.0 + 32.0
                by = float(b.y) * 64.0 + 32.0
                dist = math.hypot(bx - fx, by - fy)
                if dist <= max_dist:
                    bt = int(getattr(b, "boss_id", 0) or 0)
                    reach = float(BOSS_ID_TO_INFO.get(bt, {}).get("reach", 60.0) or 60.0)
                    hp_pct = (float(b.hp) * 100.0 / float(b.max_hp)) if b.max_hp > 0 else float(getattr(b, "hp_pct", 100.0) or 100.0)
                    out.append({"x": bx, "y": by, "reach": reach, "name": nm, "boss_type": bt, "dist": dist, "hp_pct": hp_pct, "source": "0x58"})
                    seen_names.add(nm_low)
        # 3. Fallback tâm 0x59 gần nhất (vd Toan Nghê trên Khu 24 khi chưa kịp bắt 0x49)
        if not out:
            rb = self._recent_boss_pos.get(slot_key)
            if rb is not None and now < rb[0]:
                dist = math.hypot(rb[1] - fx, rb[2] - fy)
                if dist <= max_dist:
                    eng = self._last_boss_engaged.get(slot_key)
                    bt = int(eng[2]) if (eng and now - eng[0] <= 45.0) else 0
                    nm = (eng[1] if (eng and now - eng[0] <= 45.0) else self._boss_ult_names.get(slot_key, "Boss").split("·")[0].strip()) or "Boss"
                    reach = float(BOSS_ID_TO_INFO.get(bt, {}).get("reach", 65.0) or 65.0)
                    out.append({"x": float(rb[1]), "y": float(rb[2]), "reach": reach, "name": nm, "boss_type": bt, "dist": dist, "source": "0x59"})
        out.sort(key=lambda x: x["dist"])
        return out


    def _is_boss_dash_safe(
        self,
        slot_key: str,
        fx: float,
        fy: float,
        ux: float,
        uy: float,
        bx: float,
        by: float,
        now: float,
    ) -> bool:
        """Kiểm tra điểm đáp Shift Dash (~192px) an toàn: không lao vào AoE/vũng cháy, không gần cổng, không văng xa Boss."""
        lx = fx + ux * 192.0
        ly = fy + uy * 192.0
        bdist_land = math.hypot(lx - bx, ly - by)
        if bdist_land > 430.0 or bdist_land < 115.0:
            return False

        ch = self._slot_char.get(slot_key)
        if ch is not None and ch.map_id >= 0:
            pts = self._known_portals.get(ch.map_id)
            if pts:
                mx_p = fx + ux * 96.0
                my_p = fy + uy * 96.0
                for ptx, pty in pts:
                    # Vùng cấm tuyệt đối quanh cổng: không bao giờ Dash đáp vào <= 360px hoặc lướt qua <= 280px quanh cổng!
                    if math.hypot(lx - ptx, ly - pty) < 360.0 or math.hypot(mx_p - ptx, my_p - pty) < 280.0:
                        return False

        aoe_list = self._boss_heavy_aoe.get(slot_key)
        if aoe_list:
            mx = fx + ux * 96.0
            my = fy + uy * 96.0
            for exp_a, hz in aoe_list:
                if now >= exp_a:
                    continue
                hx, hy = float(hz["x"]), float(hz["y"])
                r1 = float(hz.get("r1", 0.0))
                st = int(hz.get("style", 0))
                for cx_t, cy_t in ((lx, ly), (mx, my)):
                    rx, ry = cx_t - hx, cy_t - hy
                    dist = math.hypot(rx, ry)
                    if st == 0 and dist <= r1 + 32.0:
                        return False
                    if st == 2:
                        r2 = float(hz.get("r2", 0.0))
                        if max(0.0, r2 - 28.0) <= dist <= r1 + 32.0:
                            return False
                    if st == 1 and dist <= r1 + 32.0:
                        return False
                    if st == 3 and dist <= r1 + 32.0:
                        udx, udy = float(hz.get("dx", 0.0)), float(hz.get("dy", 0.0))
                        ulen = math.hypot(udx, udy)
                        if ulen > 0.01:
                            p_ux, p_uy = udx / ulen, udy / ulen
                            proj = rx * p_ux + ry * p_uy
                            perp = abs(rx * (-p_uy) + ry * p_ux)
                            half_w = max(float(hz.get("w", 24.0)), 22.0) + 28.0
                            if -20.0 <= proj <= r1 + 20.0 and perp <= half_w:
                                return False
        return True


    def _point_boss_aoe_penalty(self, slot_key: str, px: float, py: float, now: float) -> float:
        """Tính mức độ nguy hiểm AoE Boss tại tọa độ (px, py) để chặn vòng lượn/kiting đâm ngược vào vòng nhỏ hoặc tia."""
        hlist = self._boss_heavy_aoe.get(slot_key)
        if not hlist:
            return 0.0
        pen = 0.0
        for hexp, hz in hlist:
            rem = hexp - now
            if rem <= 0.0:
                continue
            win = float(hz.get("_run_away_window", 0.0))
            # Dư chấn hẹn giờ còn lâu (> win + 0.65s) thì tạm chưa coi là vật cản đường đi
            if win > 0.0 and rem > win + 0.65:
                continue
            st = int(hz.get("style", -1))
            zx, zy = float(hz.get("x", 0.0)), float(hz.get("y", 0.0))
            r1 = float(hz.get("r1", 0.0))
            r2 = float(hz.get("r2", 0.0))
            rx, ry = px - zx, py - zy
            dist = math.hypot(rx, ry)
            urg = 2.2 if rem <= 0.9 else 1.0
            if st == 0:
                if hz.get("_gravity_core"):
                    need_r = 210.0
                elif r1 >= 110.0:
                    # Vòng đáp nhanh (Côn Bằng 120px / 150px, Hư Không 160px): đệm an toàn +58px để tuyệt đối không bước/lướt vào mép!
                    need_r = r1 + 58.0
                else:
                    need_r = r1 + 26.0
                if dist < need_r:
                    pen += (10000.0 + (need_r - dist) * 20.0) * urg
            elif st == 1:
                if dist < r1 + 20.0:
                    udx, udy = float(hz.get("dx", 0.0)), float(hz.get("dy", 0.0))
                    ulen = math.hypot(udx, udy)
                    if ulen > 0.01 and dist > 1.0:
                        if ((rx * (udx / ulen) + ry * (udy / ulen)) / dist) >= 0.72:
                            pen += 10000.0 * urg
            elif st == 2:
                if (r2 - 12.0) < dist < (r1 + 22.0):
                    pen += 10000.0 * urg
            elif st == 3:
                udx, udy = float(hz.get("dx", 0.0)), float(hz.get("dy", 0.0))
                ulen = math.hypot(udx, udy)
                if ulen > 0.01:
                    ux, uy = udx / ulen, udy / ulen
                    proj = rx * ux + ry * uy
                    perp = abs(rx * (-uy) + ry * ux)
                    half_w = max(float(hz.get("w", 24.0)), 22.0) + 22.0
                    if -22.0 <= proj <= r1 + 22.0 and perp <= half_w:
                        pen += (10000.0 + (half_w - perp) * 35.0) * urg
        return pen


    def _steer_avoid_boss_aoe(
        self, slot_key: str, fx: float, fy: float, vx: float, vy: float, now: float
    ) -> Tuple[float, float]:
        """Nắn hướng di chuyển (Kiting / Lượn quanh Boss / Áp sát) né sạch mọi vòng nhỏ & tia phía trước mặt."""
        vlen = math.hypot(vx, vy)
        if vlen < 1.0 or not self._boss_heavy_aoe.get(slot_key):
            return (vx, vy)
        ux, uy = vx / vlen, vy / vlen
        # Nhìn trước 3 bước (45px, 95px & 155px): nếu đường phía trước thoáng sạch -> giữ nguyên vector gốc
        p_ahead = (
            self._point_boss_aoe_penalty(slot_key, fx + ux * 45.0, fy + uy * 45.0, now)
            + self._point_boss_aoe_penalty(slot_key, fx + ux * 95.0, fy + uy * 95.0, now) * 0.75
            + self._point_boss_aoe_penalty(slot_key, fx + ux * 155.0, fy + uy * 155.0, now) * 0.45
        )
        if p_ahead <= 0.0:
            return (vx, vy)
        base_ang = math.atan2(uy, ux)
        best_v = (vx, vy)
        best_sc = p_ahead
        for k in range(1, 16):
            # Ưu tiên góc lệch nhỏ nhất (±22.5°, ±45°, ±67.5°...) để lách mượt quanh mép vòng
            sign = 1 if (k % 2 == 1) else -1
            step_k = (k + 1) // 2
            ang = base_ang + sign * step_k * (math.pi / 8.0)
            cux, cuy = math.cos(ang), math.sin(ang)
            sc = (
                self._point_boss_aoe_penalty(slot_key, fx + cux * 45.0, fy + cuy * 45.0, now)
                + self._point_boss_aoe_penalty(slot_key, fx + cux * 95.0, fy + cuy * 95.0, now) * 0.75
                + self._point_boss_aoe_penalty(slot_key, fx + cux * 155.0, fy + cuy * 155.0, now) * 0.45
                + step_k * 28.0
            )
            if self._is_point_near_portal(slot_key, fx + cux * 95.0, fy + cuy * 95.0, 165.0):
                sc += 6000.0
            if sc < best_sc:
                best_sc = sc
                best_v = (cux * vlen, cuy * vlen)
        # Nếu MỌI hướng bước tới đều dính AoE (>= 9500) mà chỗ đứng hiện tại đang AN TOÀN -> trả về (0, 0) để ĐỨNG YÊN chờ nổ xong!
        if best_sc >= 9500.0 and self._point_boss_aoe_penalty(slot_key, fx, fy, now) <= 0.0:
            return (0.0, 0.0)
        return best_v


    def _try_arm_boss_return(self, group_idx: int, slot_idx: int, slot_key: str) -> bool:
        """Kích hoạt tự hồi sinh về làng -> quay lại đúng Map, đúng Khu, đúng vị trí Boss nếu chết khi Boss còn sống."""
        if slot_key in self._boss_return_state:
            return True
        ch = self._slot_char.get(slot_key)
        pos = self._slot_pos.get(slot_key)
        if ch is None or ch.map_id < 0 or pos is None:
            return False
        now = time.monotonic()
        fx, fy = float(pos[0]), float(pos[1])
        # Nhận diện Boss đang sống từ mọi nguồn: 0x49+0x46 10Hz, 0x58, 0x59, và 0x4c boss_engaged trong 35s gần nhất!
        targets = self._get_live_boss_targets(slot_key, fx, fy, now, 1900.0)
        alive_boss_name = targets[0]["name"] if targets else ""
        if not alive_boss_name:
            eng = self._last_boss_engaged.get(slot_key)
            if eng is not None and (now - eng[0]) <= 35.0:
                alive_boss_name = eng[1]
        if not alive_boss_name:
            return False
        slot = self._get_slot_widget(group_idx, slot_idx)
        if slot is not None and slot.is_open:
            slot.release_all_move_keys()
            self._boss_moving[slot_key] = False
            self._log_activity(
                slot.display_name,
                f"🔄 Tử vong khi đánh {alive_boss_name} ({ch.map_name} K{ch.channel}) -> tự hồi sinh về làng & quay lại Boss!",
            )
        self._boss_return_state[slot_key] = {
            "boss_name": alive_boss_name,
            "map_id": int(ch.map_id),
            "map_name": ch.map_name,
            "channel": int(ch.channel),
            "x": fx,
            "y": fy,
            "stage": "revive",
            "started_ts": now,
            "next_ts": now + 1.2,
        }
        return True


    def _tick_boss_return_slot(self, slot_key: str, slot, now: float) -> bool:
        """Máy trạng thái tự hồi sinh về làng -> tele map -> đổi khu -> chạy lại vị trí Boss. Trả True nếu đang chiếm quyền."""
        st = self._boss_return_state.get(slot_key)
        if st is None:
            return False
        if now - float(st["started_ts"]) > 95.0:
            self._boss_return_state.pop(slot_key, None)
            return False
        ch = self._slot_char.get(slot_key)
        if ch is None:
            return True
        stage = st["stage"]
        if stage == "revive":
            if now >= float(st["next_ts"]):
                # Gửi 0x0e 00: hồi sinh về làng miễn phí (không tốn Linh Thạch)
                slot.send_ws_bytes(b"\x0e\x00")
                st["stage"] = "wait_town"
                st["next_ts"] = now + 2.0
            return True
        if stage == "wait_town":
            if (not self._slot_dead.get(slot_key, False)) and ch.hp > 0 and now >= float(st["next_ts"]):
                if ch.map_id != int(st["map_id"]):
                    t_ch = int(st.get("channel", 0) or 0)
                    if t_ch > 0:
                        slot.send_ws_bytes(b"\x11" + encode_zigzag_varint(int(st["map_id"])) + encode_zigzag_varint(t_ch - 1) + b"\x02")
                    else:
                        slot.send_ws_bytes(b"\x11" + encode_zigzag_varint(int(st["map_id"])) + b"\x00\x00")
                    st["stage"] = "wait_map"
                    st["next_ts"] = now + 2.2
                else:
                    st["stage"] = "wait_map"
                    st["next_ts"] = now + 0.5
            return True
        if stage == "wait_map":
            if ch.map_id != int(st["map_id"]):
                if now >= float(st["next_ts"]) + 5.0:
                    t_ch = int(st.get("channel", 0) or 0)
                    if t_ch > 0:
                        slot.send_ws_bytes(b"\x11" + encode_zigzag_varint(int(st["map_id"])) + encode_zigzag_varint(t_ch - 1) + b"\x02")
                    else:
                        slot.send_ws_bytes(b"\x11" + encode_zigzag_varint(int(st["map_id"])) + b"\x00\x00")
                    st["next_ts"] = now + 2.5
                return True
            tgt_ch = int(st["channel"])
            if tgt_ch > 0 and ch.channel > 0 and ch.channel != tgt_ch:
                if now >= float(st["next_ts"]):
                    slot.send_ws_bytes(b"\x15\xc0\x02\x02\x02" + encode_zigzag_varint(tgt_ch - 1))
                    st["next_ts"] = now + 3.0
                return True
            st["stage"] = "walk_back"
            st["walk_started_ts"] = now
            st["unstuck_phase"] = 0
            st["sidestep_until"] = 0.0
            st["click_hold_until"] = 0.0
            # Xóa tọa độ cũ lúc chết cạnh Boss để tránh lỗi nhận nhầm dist=0 <= 260px ngay sau khi vừa tele sang map!
            self._slot_pos.pop(slot_key, None)
            self._boss_return_stuck.pop(slot_key, None)
            self._log_activity(slot.display_name, f"🏃 Đã về lại {st['map_name']} K{tgt_ch} -> đang chạy lại vị trí {st['boss_name']}!")
            return True
        if stage == "walk_back":
            pos = self._slot_pos.get(slot_key)
            if pos is None:
                # Nhích nhẹ 1 nhịp WASD để Unity gửi gói 0x09 cập nhật tọa độ mới tại cổng map
                if now - float(st.get("walk_started_ts", now)) >= 0.45:
                    slot.set_move_keys_bg(up=True, down=False, left=False, right=False)
                return True
            fx, fy = float(pos[0]), float(pos[1])
            tx, ty = float(st["x"]), float(st["y"])
            # Ưu tiên tọa độ mới nhất của Boss nếu đã thấy Boss trên cùng map/khu
            live_t = self._get_live_boss_targets(slot_key, fx, fy, now, 6000.0)
            for bt_item in live_t:
                if st["boss_name"].lower() in bt_item["name"].lower():
                    tx, ty = float(bt_item["x"]), float(bt_item["y"])
                    break
            dist = math.hypot(tx - fx, ty - fy)
            if dist <= 260.0:
                slot.release_all_move_keys()
                self._boss_moving[slot_key] = False
                self._boss_return_state.pop(slot_key, None)
                self._boss_return_stuck.pop(slot_key, None)
                self._log_activity(slot.display_name, f"⚔ Đã quay lại vị trí {st['boss_name']} -> tiếp tục chiến đấu!")
                return False

            # Đang trong nhịp Click-to-Move gỡ kẹt (1.0s) -> TUYỆT ĐỐI không bấm WASD đè hủy pathfinding của Unity!
            if now < float(st.get("click_hold_until", 0.0)):
                return True

            # Đang trong pha lách tường WASD (±85° / ±125°) -> giữ hướng lách trọn nhịp
            if now < float(st.get("sidestep_until", 0.0)):
                svx, svy = float(st.get("ss_vx", 0.0)), float(st.get("ss_vy", 0.0))
                slot.set_move_keys_bg(up=(svy < -0.25), down=(svy > 0.25), left=(svx < -0.25), right=(svx > 0.25))
                self._boss_moving[slot_key] = True
                return True

            # Gỡ kẹt 3 pha thông minh: Pha 0 (+85° WASD 1.1s) -> Pha 1 (-85° WASD 1.2s + Dash) ->
            # Pha 2 (Click chuột lệch ±60° + khóa WASD 1.0s) -> Pha 3 (-125° WASD 1.3s + Dash)
            rst = self._boss_return_stuck.get(slot_key)
            if rst is None or math.hypot(fx - rst[0], fy - rst[1]) > 22.0:
                self._boss_return_stuck[slot_key] = (fx, fy, now)
            elif now - rst[2] >= 0.55:
                phase_u = int(st.get("unstuck_phase", 0)) % 4
                st["unstuck_phase"] = phase_u + 1
                self._boss_return_stuck[slot_key] = (fx, fy, now)
                base_ang = math.atan2(ty - fy, tx - fx)
                if phase_u == 2:
                    # Pha C: Click chuột lệch góc +60°/-60° và khóa WASD 1.0s để Unity tự chạy vòng
                    c_ang = base_ang + math.radians(60.0 if (st["unstuck_phase"] % 2 == 0) else -60.0)
                    slot.release_all_move_keys()
                    self._boss_moving[slot_key] = False
                    slot.click_world_dir_bg(math.cos(c_ang) * 240.0, math.sin(c_ang) * 240.0)
                    st["click_hold_until"] = now + 1.0
                    return True
                else:
                    deg_map = {0: 85.0, 1: -85.0, 3: -125.0}
                    dur_map = {0: 1.1, 1: 1.2, 3: 1.3}
                    ang_ss = base_ang + math.radians(deg_map[phase_u])
                    svx, svy = math.cos(ang_ss), math.sin(ang_ss)
                    st["ss_vx"], st["ss_vy"] = svx, svy
                    st["sidestep_until"] = now + dur_map[phase_u]
                    slot.set_move_keys_bg(up=(svy < -0.25), down=(svy > 0.25), left=(svx < -0.25), right=(svx > 0.25))
                    if phase_u in (1, 3) and (now - self._boss_last_dash_ts.get(slot_key, 0.0)) >= 1.2:
                        if not self._is_point_near_portal(slot_key, fx + svx * 192.0, fy + svy * 192.0, 165.0):
                            self._boss_last_dash_ts[slot_key] = now
                            slot.tap_dash_bg()
                    self._boss_moving[slot_key] = True
                    return True
            vx, vy = self._steer_avoid_portals(slot_key, fx, fy, tx - fx, ty - fy)
            vlen = max(1.0, math.hypot(vx, vy))
            ux, uy = vx / vlen, vy / vlen
            slot.set_move_keys_bg(up=(uy < -0.25), down=(uy > 0.25), left=(ux < -0.25), right=(ux > 0.25))
            if (
                dist > 360.0
                and (now - self._boss_last_dash_ts.get(slot_key, 0.0)) >= 1.5
                and not self._is_point_near_portal(slot_key, fx + ux * 192.0, fy + uy * 192.0, 165.0)
            ):
                self._boss_last_dash_ts[slot_key] = now
                slot.tap_dash_bg()
            self._boss_moving[slot_key] = True
            return True
        return False


    def handle_boss_ultimate(self, slot_key: str, ult_info: dict) -> None:
        """Lưu tên chiêu tuyệt sát / mech_warn (0x5a); xử lý 'ĐỨNG YÊN!' và 'Cốt Lung Thu Hẹp' (Thần Tâm Ma Tạng Pha 3)."""
        bname = ult_info.get("boss_name", "Boss")
        sname = ult_info.get("skill_name", "Tuyệt Sát")
        hint = str(ult_info.get("hint", "") or "")
        mech_id = int(ult_info.get("mech_id", 0) or 0)
        self._boss_ult_names[slot_key] = f"{bname} · {sname}"
        now = time.monotonic()
        # Côn Bằng Tàn Hồn (mech.2 — Thuấn Di Ấn / Bom vòng đỏ): gắn bom r1=120px nổ lần lượt 4 nhịp (t+2.2s -> t+7.0s)
        # -> mỗi acc tự tách ra 1 góc riêng quanh Boss (0°/90°/180°/270°) để KHÔNG nổ chồng 1-shot, khi vòng 120px hiện -> 1B Dash thoát ngay!
        if mech_id == 2:
            self._con_bang_bomb_until[slot_key] = now + 7.5
            parsed_b2 = self._parse_slot_key(slot_key)
            if parsed_b2 is not None:
                sl_b2 = self._get_slot_widget(parsed_b2[0], parsed_b2[1])
                if sl_b2 is not None and sl_b2.is_open:
                    self._log_activity(sl_b2.display_name, f"💣 {bname} gắn bom vòng đỏ (mech.2) -> Tự tách góc riêng & Dash né nổ!")
        # Côn Bằng Tàn Hồn (mech.3 — Côn Bằng Giáng Thế): Boss bay lên trời ~8s (HP đóng băng, cái bóng lướt đuổi theo rồi thả vòng đáp 150px)
        # -> tự động né xa khỏi cái bóng >= 320px cho đến khi Boss hạ cánh!
        if mech_id == 3:
            self._con_bang_air_until[slot_key] = now + 9.5
            cb_hp = 0
            rt_cb = self._realtime_bosses.get(slot_key) or {}
            for rec_cb in rt_cb.values():
                if int(rec_cb.get("hp", 0)) > 0:
                    cb_hp = int(rec_cb.get("hp", 0))
                    break
            self._con_bang_air_hp[slot_key] = (now, cb_hp)
            parsed_cb = self._parse_slot_key(slot_key)
            if parsed_cb is not None:
                sl_cb = self._get_slot_widget(parsed_cb[0], parsed_cb[1])
                if sl_cb is not None and sl_cb.is_open:
                    self._log_activity(sl_cb.display_name, f"🦅 {bname} bay lên trời (mech.3) -> Tự chạy tránh xa bóng >= 320px!")
        # Thần Tâm Ma Tạng Pha 3 (mech.6 — Cốt Lung Thu Hẹp): kẹp điểm né ở bên trong lồng (~260px quanh Boss)
        if mech_id == 6:
            cx_c, cy_c = None, None
            rb = self._recent_boss_pos.get(slot_key)
            if rb is not None and now < rb[0]:
                cx_c, cy_c = float(rb[1]), float(rb[2])
            else:
                pos_c = self._slot_pos.get(slot_key)
                if pos_c is not None:
                    cx_c, cy_c = float(pos_c[0]), float(pos_c[1])
            if cx_c is not None and cy_c is not None:
                self._boss_arena_clamp[slot_key] = (now + 35.0, cx_c, cy_c, 250.0)
        if "đứng yên" in hint.lower() and self.is_boss_dodge_master_enabled():
            sc = self._slot_cfg(slot_key)
            if bool(sc.get("dodge_boss", False)):
                self._boss_freeze_until[slot_key] = now + 4.2
                self._boss_safe_zones.pop(slot_key, None)
                self._boss_heavy_aoe.pop(slot_key, None)
                self._boss_strafe_until.pop(slot_key, None)
                self._boss_moving[slot_key] = False
                parsed = self._parse_slot_key(slot_key)
                if parsed is not None:
                    sl = self._get_slot_widget(parsed[0], parsed[1])
                    if sl is not None and sl.is_open:
                        sl.release_all_move_keys()
                        self._log_activity(sl.display_name, f"🛑 Boss hô ĐỨNG YÊN ({bname} · {sname}) -> Đã khóa đứng im 4.2s!")


    def handle_boss_loot_lock(self, slot_key: str, lock_sec: int) -> None:
        """Tạm dừng nhặt đồ vô chủ Boss đúng bằng số giây khóa server báo từ 0x51 và tự đánh thức nhặt ngay khi mở khóa."""
        sec = max(1, min(15, int(lock_sec)))
        now = time.monotonic()
        unlock_at = now + sec + 0.25
        prev = self._boss_loot_lock_until.get(slot_key, 0.0)
        self._boss_loot_lock_until[slot_key] = max(prev, unlock_at)
        if unlock_at > prev + 0.15:
            parsed = self._parse_slot_key(slot_key)
            if parsed is not None:
                g_i, s_i = parsed

                def _wake(gi=g_i, si=s_i, sk=slot_key) -> None:
                    for rec in self._active_drops.get(sk, {}).values():
                        if rec.get("owner_pid", 0) == 0:
                            rec["last_try_ts"] = 0.0
                    self._try_pickup_nearby_drops(gi, si, sk)

                QTimer.singleShot(int((sec + 0.30) * 1000), _wake)


    def _get_slot_combat_band(
        self,
        slot_key: str,
        boss_reach: float = 60.0,
        boss_id: int = 0,
    ) -> dict:
        """Lấy vành đai tầm đánh Boss theo đúng lựa chọn thủ công Cận chiến / Đánh xa của nhân vật."""
        style = str(self._slot_cfg(slot_key).get("boss_style", "ranged") or "ranged")
        if style not in ("melee", "ranged", "all_in", "stand_still"):
            style = "ranged"
        band_mode = "melee" if style in ("melee", "all_in") else "ranged"
        return get_weapon_combat_band(None, boss_reach=boss_reach, boss_id=boss_id, forced_mode=band_mode)


    def handle_weapon_detected(self, slot_key: str, weapon_kind: int, from_normal: bool = False) -> None:
        """Đã chuyển sang chọn thủ công Cận chiến / Đánh xa theo từng nhân vật (v6.66); giữ hàm rỗng để tương thích caller."""
        return


    def handle_boss_zones(self, slot_key: str, zones: List[dict]) -> None:
        """Nhận danh sách vùng chiêu từ RECV 0x59: chia các Vòng Sáng An Toàn (flag_safe==2) thành từng ĐỢT theo thời gian nổ."""
        now = time.monotonic()
        danger = [z for z in zones if z.get("flag_safe") == 1 and float(z.get("r1", 0.0)) > 0.0]
        # CHỈ cập nhật _recent_boss_pos từ flag_safe==1 khi CHƯA có tọa độ Boss 10Hz và KHÔNG phải dải đường thẳng style==3
        # (tránh gán đường bóng rồng Long Hồn Phá Thiên làm tâm Boss khiến nhân vật tự chạy vào vùng tuyệt sát!)
        if danger and not self._realtime_bosses.get(slot_key):
            for dz0 in danger:
                if int(dz0.get("style", -1)) != 3:
                    self._recent_boss_pos[slot_key] = (now + 12.0, float(dz0["x"]), float(dz0["y"]))
                    break
        elif zones:
            # CHỈ cập nhật tâm Boss từ 0x59 khi chiêu có nguồn phát từ người Boss (style 1=Quạt, 2=Nhẫn, 3=Tia).
            # TUYỆT ĐỐI KHÔNG lấy style=0 (vòng tròn AoE thả ngẫu nhiên khắp sân cách Boss 1000-1800px làm nhảy tọa độ loạn xạ!).
            for z0 in zones:
                if (
                    z0.get("flag_safe") == 0
                    and int(z0.get("style", -1)) in (1, 2, 3)
                    and z0.get("x", 0) > 0
                    and z0.get("y", 0) > 0
                ):
                    self._recent_boss_pos[slot_key] = (now + 8.0, float(z0["x"]), float(z0["y"]))
                    break

        # Chỉ nhận vùng né 0x59 khi công tắc tổng Đánh Boss đang BẬT
        if not self.is_boss_dodge_master_enabled():
            self._boss_safe_zones.pop(slot_key, None)
            self._boss_heavy_aoe.pop(slot_key, None)
            return

        # Bắt trực tiếp vùng Cấm Di Chuyển (flag_safe == 3, vd Độc Thiềm Vương · Thiềm Minh Chấn Hồn) ngay cả khi lỡ gói 0x5a
        freeze_zones = [z for z in zones if z.get("flag_safe") == 3 and float(z.get("dur", 0.0)) > 0.25]
        if freeze_zones and not self.is_following(slot_key):
            sc = self._slot_cfg(slot_key)
            if bool(sc.get("dodge_boss", False)):
                pos = self._slot_pos.get(slot_key)
                in_fz = True
                if pos is not None:
                    in_fz = any(
                        math.hypot(float(fz["x"]) - pos[0], float(fz["y"]) - pos[1])
                        <= max(float(fz.get("r1", 640.0)), 640.0) + 40.0
                        for fz in freeze_zones
                    )
                if in_fz:
                    max_fdur = max(float(fz.get("dur", 0.0)) for fz in freeze_zones)
                    was_frozen = now < self._boss_freeze_until.get(slot_key, 0.0)
                    self._boss_freeze_until[slot_key] = max(
                        self._boss_freeze_until.get(slot_key, 0.0), now + max_fdur + 0.3
                    )
                    self._boss_safe_zones.pop(slot_key, None)
                    self._boss_heavy_aoe.pop(slot_key, None)
                    self._boss_strafe_until.pop(slot_key, None)
                    self._boss_moving[slot_key] = False
                    parsed = self._parse_slot_key(slot_key)
                    if parsed is not None:
                        sl = self._get_slot_widget(parsed[0], parsed[1])
                        if sl is not None and sl.is_open:
                            sl.release_all_move_keys()
                            if not was_frozen:
                                self._log_activity(
                                    sl.display_name,
                                    f"🛑 Vùng Cấm Di Chuyển (0x59 flag=3) -> Khóa đứng im {max_fdur + 0.3:.1f}s!",
                                )
                    return

        # Lưu các chiêu thường của Boss theo đúng hình dạng `style` (0=Tròn, 1=Quạt, 2=Nhẫn, 3=Tia)
        # Nâng cấp v4.9: hạ ngưỡng AoE tròn xuống r1 >= 32px + vũng cháy tồn dư (is_hazard)
        # Nâng cấp v5.4 (Hư Không Thôn Thiên Ma 1043):
        #  - Dư chấn nổ chậm (mech.11: dur >= 3.0s, vd 7.1s–7.85s) -> gán _run_away_window=1.65s để không chạy oan suốt 6s đầu!
        #  - Cặp Hư Không Hấp Lực (mech.9: vòng hút r1>=320 + lõi r1<=60 đồng tâm) -> đánh dấu _gravity_core để ưu tiên Dash thoát lực hút!
        gravity_centers = [
            (float(z.get("x", 0.0)), float(z.get("y", 0.0)))
            for z in zones
            if z.get("flag_safe") == 0
            and int(z.get("style", -1)) == 0
            and float(z.get("r1", 0.0)) >= 320.0
            and float(z.get("dur", 0.0)) <= 2.2
        ]
        heavy = []
        for z in zones:
            if z.get("flag_safe") != 0 or int(z.get("style", -1)) not in (0, 1, 2, 3):
                continue
            z_dur = float(z.get("dur", 0.0))
            z_st = int(z.get("style", -1))
            z_r1 = float(z.get("r1", 0.0))
            is_haz = bool(z.get("is_hazard", False))
            if not (
                is_haz
                or (
                    z_dur >= (0.50 if (z_st == 0 and z_r1 < 75.0) else 0.45)
                    and z_r1 >= (32.0 if z_st == 0 else 100.0)
                )
            ):
                continue
            z_copy = dict(z)
            # Dư chấn hẹn giờ nổ chậm (vd Hư Không Dư Chấn dur=7.1s..7.85s): chỉ né trong 1.65s cuối trước khi nổ!
            if (not is_haz) and z_dur >= 3.0 and float(z_copy.get("_run_away_window", 0.0)) <= 0.0:
                z_copy["_run_away_window"] = 1.65
            # Lõi Hố Đen (r1 <= 60px nằm cùng tâm với vòng hút >= 320px của Hư Không Thôn Thiên Ma)
            if z_st == 0 and z_r1 <= 60.0 and gravity_centers:
                zx_g, zy_g = float(z.get("x", 0.0)), float(z.get("y", 0.0))
                if any(math.hypot(zx_g - gx, zy_g - gy) <= 25.0 for gx, gy in gravity_centers):
                    z_copy["_gravity_core"] = True
            heavy.append((now + z_dur + 0.1, z_copy))
        # Nhận diện bị Boss target từ 0x59: tia/quạt chĩa thẳng về phía mình hoặc vòng AoE thả sát chân <= 55px
        pos_now = self._slot_pos.get(slot_key)
        if pos_now is not None:
            px0, py0 = float(pos_now[0]), float(pos_now[1])
            for z in zones:
                if z.get("flag_safe") != 0:
                    continue
                st_z = int(z.get("style", -1))
                zx, zy = float(z.get("x", 0.0)), float(z.get("y", 0.0))
                r1_z = float(z.get("r1", 0.0))
                rx, ry = px0 - zx, py0 - zy
                dz_p = math.hypot(rx, ry)
                if st_z == 0 and r1_z >= 60.0 and dz_p <= 55.0:
                    self._boss_aggro_until[slot_key] = now + 4.5
                    break
                elif st_z in (1, 3) and r1_z >= 100.0 and 15.0 <= dz_p <= r1_z + 120.0:
                    udx, udy = float(z.get("dx", 0.0)), float(z.get("dy", 0.0))
                    ulen = math.hypot(udx, udy)
                    if ulen > 0.01 and ((rx * udx + ry * udy) / (dz_p * ulen)) >= 0.88:
                        self._boss_aggro_until[slot_key] = now + 4.5
                        break
        # Tuyệt sát vùng an toàn: flag_safe == 2 (vòng tròn / hình quạt / hành lang bóng sau đá) HOẶC flag_safe == 4 (vòng lửa đứng chung)
        safe = [z for z in zones if z.get("flag_safe") in (2, 4) and float(z.get("dur", 0.0)) > 0.25]
        # Nâng cấp v6.0: Nếu có vùng Tuyệt Sát flag_safe == 1 mà KHÔNG có vòng an toàn (vd Thanh Tiêu Tinh Long · Long Hồn Phá Thiên
        # style=3 dải bóng rồng, hoặc quạt/nhẫn/tròn <= 260px) -> BẮT BUỘC đưa vào heavy_aoe với cờ _is_lethal_ult=True để né tuyệt đối!
        if (not safe) and danger:
            from boss_patterns import COMMON_BOSS_RULES
            _dr = COMMON_BOSS_RULES["dodge"]
            _max_c = float(_dr.get("lethal_ult_circle_max_r1", 260.0))
            for dz in danger:
                dz_st = int(dz.get("style", -1))
                dz_dur = float(dz.get("dur", 0.0))
                dz_r1 = float(dz.get("r1", 0.0))
                # Chỉ nhận diện Tuyệt Sát thực thụ (0.25s < dur <= 10.0s); bỏ qua vùng đếm ngược sự kiện/địa hình kéo dài >10s (vd zid=104 dur=22s)!
                if dz_dur <= 0.25 or dz_dur > 10.0:
                    continue
                if dz_st in (1, 2, 3) or (dz_st == 0 and dz_r1 <= _max_c):
                    dz_copy = dict(dz)
                    dz_copy["_is_lethal_ult"] = True
                    if dz_dur >= 2.8:
                        dz_copy["_run_away_window"] = 2.4
                    heavy.append((now + dz_dur + 0.12, dz_copy))
        if heavy:
            prev = [h for h in self._boss_heavy_aoe.get(slot_key, []) if now < h[0]]
            by_zid = {int(h[1].get("zid", -1)): h for h in prev}
            for h in heavy:
                zid_h = int(h[1].get("zid", -1))
                # Giữ nguyên _run_away_window của Dư Chấn hẹn giờ khi server cập nhật đếm ngược dur tụt xuống < 3.0s!
                old_h = by_zid.get(zid_h)
                if old_h is not None:
                    old_win = float(old_h[1].get("_run_away_window", 0.0))
                    if old_win > 0.0 and float(h[1].get("_run_away_window", 0.0)) <= 0.0:
                        h[1]["_run_away_window"] = old_win
                by_zid[zid_h] = h
            self._boss_heavy_aoe[slot_key] = list(by_zid.values())

        if not safe:
            return

        # Gom các vòng an toàn có cùng thời điểm nổ (sai số ±0.25s) thành từng đợt: Đợt 1 -> Đợt 2 -> Đợt 3
        safe_sorted = sorted(safe, key=lambda z: float(z.get("dur", 0.0)))
        waves: List[Tuple[float, List[dict], List[dict]]] = []
        for z in safe_sorted:
            dur = float(z.get("dur", 0.0))
            exp_ts = now + dur + 0.15
            if waves and abs(exp_ts - waves[-1][0]) <= 0.25:
                waves[-1][1].append(z)
                waves[-1] = (max(waves[-1][0], exp_ts), waves[-1][1], waves[-1][2])
            else:
                # Gắn các vùng nguy hiểm có cùng đợt nổ (hoặc tất cả danger nếu không khớp)
                w_danger = [d for d in danger if abs(float(d.get("dur", 0.0)) - dur) <= 0.35] or danger
                waves.append((exp_ts, [z], w_danger))
        self._boss_safe_zones[slot_key] = waves


    def handle_boss_killed(self, group_idx: int, slot_idx: int, slot_key: str, boss_info: dict) -> None:
        """Khi Boss vừa bị hạ (RECV 0x5a): xóa sạch vùng né cũ & thực thể Boss chết, nhả bám Boss & tập trung nhặt đồ (lan truyền sang đồng đội cùng Map+Khu!)."""
        now = time.monotonic()
        self._boss_safe_zones.pop(slot_key, None)
        self._boss_heavy_aoe.pop(slot_key, None)
        self._boss_arena_clamp.pop(slot_key, None)
        self._con_bang_air_until.pop(slot_key, None)
        self._con_bang_air_hp.pop(slot_key, None)
        self._con_bang_bomb_until.pop(slot_key, None)
        self._recent_boss_pos.pop(slot_key, None)
        self._realtime_bosses.pop(slot_key, None)
        self._boss_strafe_until.pop(slot_key, None)
        self._boss_auto_engaged.discard(slot_key)
        self._boss_moving[slot_key] = False
        bname = boss_info.get("boss_name", "Boss")
        # Lưu tên Boss vừa chết trong 12s để _get_live_boss_targets bỏ qua bản ghi 0x58 cũ chưa kịp cập nhật HP=0
        dead_map = getattr(self, "_recent_dead_boss_names", None)
        if dead_map is None:
            dead_map = {}
            self._recent_dead_boss_names = dead_map
        if bname and bname.lower() != "boss":
            dead_map[bname.lower()] = now + 12.0
        # Lan truyền trạng thái hạ Boss sang các acc khác đang ở CÙNG Map & CÙNG Khu (tránh trường hợp chỉ 1 acc nhận 0x5a còn acc khác vẫn né/lùi khỏi bãi đồ!)
        ch_src = self._slot_char.get(slot_key)
        pos_src = self._slot_pos.get(slot_key)
        if ch_src is not None and ch_src.map_id >= 0:
            for sib_sk, sib_ch in list(self._slot_char.items()):
                if sib_sk == slot_key or sib_ch is None or sib_ch.map_id != ch_src.map_id:
                    continue
                if ch_src.channel > 0 and sib_ch.channel > 0 and sib_ch.channel != ch_src.channel:
                    continue
                sib_pos = self._slot_pos.get(sib_sk)
                if pos_src is not None and sib_pos is not None and math.hypot(sib_pos[0] - pos_src[0], sib_pos[1] - pos_src[1]) > 1500.0:
                    continue
                self._boss_safe_zones.pop(sib_sk, None)
                self._boss_heavy_aoe.pop(sib_sk, None)
                self._boss_arena_clamp.pop(sib_sk, None)
                self._recent_boss_pos.pop(sib_sk, None)
                self._realtime_bosses.pop(sib_sk, None)
                self._boss_auto_engaged.discard(sib_sk)
                self._boss_kill_loot_until[sib_sk] = max(self._boss_kill_loot_until.get(sib_sk, 0.0), now + 12.0)
                sib_p = self._parse_slot_key(sib_sk)
                if sib_p is not None:
                    self._try_pickup_nearby_drops(sib_p[0], sib_p[1], sib_sk, force_boss_burst=True)
        # Hủy tự quay lại Boss nếu chính Boss đó đã chết!
        ret_st = self._boss_return_state.get(slot_key)
        if ret_st is not None and (not ret_st.get("boss_name") or ret_st["boss_name"].lower() in bname.lower() or bname.lower() in ret_st["boss_name"].lower()):
            self._boss_return_state.pop(slot_key, None)
        slot = self._get_slot_widget(group_idx, slot_idx)
        label = slot.display_name if slot is not None else slot_key
        if slot is not None and slot.is_open:
            if not self.is_following(slot_key):
                slot.release_all_move_keys()
            self._log_activity(label, f"💀 {bname} đã bị hạ!")
        # Ghi nhận thành viên tham gia đánh con Boss vừa hạ (gom tất cả acc hạ Boss trong cửa sổ 4s)
        now_bk = time.monotonic()
        if (now_bk - self._last_boss_kill_ts) > 4.0:
            self._last_boss_participants.clear()
        self._last_boss_kill_ts = now_bk
        self._last_boss_participants.add(slot_key)
        # Mở cửa sổ 11s gom đầy đủ thưởng Boss (trực tiếp + đồ rơi riêng + đồ vô chủ đã nhặt sau 5s) -> đẩy vào Tin Nhanh từng acc
        old_buf = self._boss_reward_buf.pop(slot_key, None)
        if old_buf and old_buf.get("timer") is not None:
            old_buf["timer"].stop()
            old_buf["timer"].deleteLater()
        tmr = QTimer(self)
        tmr.setSingleShot(True)
        tmr.timeout.connect(lambda sk=slot_key: self._flush_boss_reward_summary(sk))
        self._boss_reward_buf[slot_key] = {
            "boss_name": bname,
            "label": label,
            "direct": [],
            "own_drops": {},  # item_name -> qty (từ RECV 0x4e owner==my_pid)
            "picked": {},     # item_name -> qty (từ RECV 0x51 +qty <item>)
            "guild_dmg": "",
            "exp": 0,
            "timer": tmr,
        }
        tmr.start(11000)
        # Chế độ mặc định khi Boss bị kết liễu: bật spam nhặt TẤT CẢ đồ rơi quanh nhân vật liên tục trong 12 giây!
        self._boss_kill_loot_until[slot_key] = time.monotonic() + 12.0
        self._try_pickup_nearby_drops(group_idx, slot_idx, slot_key, force_boss_burst=True)


    @staticmethod
    def _is_equipment_name(name: str) -> bool:
        """Nhận diện trang bị thường (để lọc bỏ khỏi danh sách quà Boss cho gọn, trừ Thiên Tứ sau này)."""
        low = str(name or "").strip().lower()
        if not low:
            return False
        if "thiên tứ" in low:
            return False
        return any(
            suf in low
            for suf in ("· luyện khí", "· trúc cơ", "· kim đan", "· nguyên anh", "· hóa thần")
        )


    def handle_boss_reward_msgs(
        self,
        slot_key: str,
        direct_msgs: List[str],
        picked_msgs: Optional[List[str]] = None,
        tu_vi_gain: int = 0,
        guild_boss_dmg: str = "",
    ) -> None:
        """Gom đầy đủ thưởng trực tiếp & đồ nhặt vào túi ngay sau khi hạ Boss (bỏ Tranh Phong Bang & lọc bỏ trang bị thường)."""
        rb = self._boss_reward_buf.get(slot_key)
        if rb is None:
            # Nếu acc phụ nhận thưởng trực tiếp từ Boss mà lỡ hụt gói boss_killed -> tự mở cửa sổ gom 6s để không bị sót quà!
            has_boss_direct = any("từ boss" in str(m).lower() or "hồn điểm từ" in str(m).lower() for m in (direct_msgs or []))
            if not has_boss_direct:
                return
            parsed = self._parse_slot_key(slot_key)
            sl = self._get_slot_widget(parsed[0], parsed[1]) if parsed else None
            lbl = sl.display_name if sl else slot_key
            tmr = QTimer(self)
            tmr.setSingleShot(True)
            tmr.timeout.connect(lambda sk=slot_key: self._flush_boss_reward_summary(sk))
            rb = {
                "boss_name": "Boss",
                "label": lbl,
                "direct": [],
                "own_drops": {},
                "picked": {},
                "exp": 0,
                "timer": tmr,
            }
            self._boss_reward_buf[slot_key] = rb
            tmr.start(6000)
        if tu_vi_gain > 0:
            rb["exp"] = int(rb.get("exp", 0)) + int(tu_vi_gain)
        for m in (direct_msgs or []):
            if m and "tranh phong" not in m.lower() and m not in rb["direct"]:
                rb["direct"].append(m)
        for p in (picked_msgs or []):
            if not p:
                continue
            # Parse '+N <Tên>' để cộng gộp số lượng gọn gàng (loại bỏ trang bị thường)
            s = p.strip()
            if s.startswith("+") and " " in s:
                q_part, nm_part = s[1:].split(" ", 1)
                q_digits = q_part.replace(".", "").replace(",", "")
                if q_digits.isdigit():
                    nm_clean = nm_part.strip()
                    if self._is_equipment_name(nm_clean):
                        continue
                    rb["picked"][nm_clean] = rb["picked"].get(nm_clean, 0) + int(q_digits)
                    continue
            if not self._is_equipment_name(s) and s not in rb["direct"]:
                rb["direct"].append(s)


    def _flush_boss_reward_summary(self, slot_key: str) -> None:
        rb = self._boss_reward_buf.pop(slot_key, None)
        if rb is None:
            return
        tmr = rb.get("timer")
        if tmr is not None:
            tmr.deleteLater()

        sections: List[str] = []
        direct_parts: List[str] = []
        exp_v = int(rb.get("exp", 0))
        if exp_v > 0:
            direct_parts.append(f"+{exp_v:,} Tu vi".replace(",", "."))
        for d_msg in rb.get("direct", []):
            if "tu vi" in d_msg.lower() and exp_v > 0:
                continue
            if "tranh phong" in d_msg.lower():
                continue
            direct_parts.append(d_msg)
        if direct_parts:
            sections.append("Trực tiếp: " + ", ".join(direct_parts))

        own_drops: Dict[str, int] = {
            nm: q for nm, q in (rb.get("own_drops") or {}).items() if not self._is_equipment_name(nm)
        }
        if own_drops:
            own_str = ", ".join(f"{nm} ×{q}" if q > 1 else nm for nm, q in own_drops.items())
            sections.append(f"Rơi riêng: {own_str}")

        picked: Dict[str, int] = {
            nm: q for nm, q in (rb.get("picked") or {}).items() if not self._is_equipment_name(nm)
        }
        if picked:
            pick_str = ", ".join(f"{nm} ×{q}" if q > 1 else nm for nm, q in picked.items())
            sections.append(f"Đã nhặt: {pick_str}")

        if sections:
            full_msg = f"🎁 Hạ {rb['boss_name']} · " + " | ".join(sections)
            self._log_activity(rb["label"], full_msg)
            self.personal_notice_ready.emit(slot_key, rb["label"], full_msg, "boss_reward")


    def teleport_boss_party(self, map_id: int, channel: int, boss_name: str = "") -> None:
        """Dịch chuyển thẳng 1 gói (11 <map_id> <ch-1> 02, không dính debuff 60s) cho Đội trưởng + các thành viên đã tham gia con Boss vừa hạ!
        Nếu thành viên tham gia đang tử vong -> tự gửi Về thành (0x0e 00) trước rồi tự tele sang Boss mới sau 2.2s."""
        if map_id <= 0 or map_id >= 200:
            return
        leader_key = self.get_leader_slot_key()
        targets: Set[str] = {leader_key}
        # Chỉ kéo thêm những thành viên CÓ tham gia đánh con Boss vừa hạ (những acc không tham gia chứng tỏ đang làm việc khác -> giữ nguyên!)
        for sk in list(self._last_boss_participants):
            if sk != leader_key:
                targets.add(sk)
        now = time.monotonic()
        ch_val = max(0, int(channel) - 1) if int(channel) > 0 else 0
        # Kiểm tra xem map đích có Truyền Tống Trận không (vd Map 20 Địa Hỏa Ma Uyên -> đi 2 chặng qua Map 17 Long Uyên Phong!)
        two_hop = None
        try:
            from knowledge_engine import get_two_hop_route

            two_hop = get_two_hop_route(int(map_id))
        except Exception:
            two_hop = None

        tele_map_id = int(two_hop["via_map_id"]) if two_hop is not None else int(map_id)
        tele_pkt = b"\x11" + encode_zigzag_varint(tele_map_id) + (
            encode_zigzag_varint(ch_val) + b"\x02" if int(channel) > 0 else b"\x00\x00"
        )
        mname = MAP_ID_TO_NAME.get(int(map_id), f"Map #{map_id}")
        ch_lbl = f"Khu {channel}" if int(channel) > 0 else "Khu 1"
        for sk in sorted(targets):
            parsed = self._parse_slot_key(sk)
            if parsed is None:
                continue
            sl = self._get_slot_widget(parsed[0], parsed[1])
            if sl is None or not sl.is_open:
                continue
            ch_s = self._slot_char.get(sk)
            if self._slot_dead.get(sk, False) or (ch_s is not None and ch_s.hp <= 0):
                # Đang tử vong -> gửi Về thành miễn phí trước, hẹn 2.2s sau tele thẳng sang Boss!
                sl.send_ws_bytes(b"\x0e\x00")
                self._pending_boss_tele[sk] = (int(map_id), int(channel), boss_name, now + 2.2)
                self._log_activity(sl.display_name, f"🏠 Đang tử vong -> tự Về thành rồi tele thẳng tới {boss_name or mname} ({ch_lbl})...")
                continue
            if ch_s is not None and ch_s.map_id == int(map_id) and int(channel) > 0 and ch_s.channel != int(channel):
                # Đang đứng cùng map đích -> chỉ đổi khu để đồng bộ debuff 60s
                self._two_hop_walk.pop(sk, None)
                sl.send_ws_bytes(b"\x15\xc0\x02\x02\x02" + encode_zigzag_varint(ch_val))
                self._log_activity(sl.display_name, f"📺 Đổi thẳng sang {ch_lbl} ({boss_name or mname})!")
            elif two_hop is not None and (ch_s is None or ch_s.map_id != int(map_id)):
                # Map đích KHÔNG có Truyền Tống Trận -> tele tới map trung gian (vd Long Uyên Phong) rồi tự đi bộ KPM2 xuyên cổng!
                if ch_s is not None and ch_s.map_id == tele_map_id:
                    if int(channel) > 0 and ch_s.channel != int(channel):
                        sl.send_ws_bytes(b"\x15\xc0\x02\x02\x02" + encode_zigzag_varint(ch_val))
                else:
                    sl.send_ws_bytes(tele_pkt)
                self._two_hop_walk[sk] = {
                    "via_map_id": tele_map_id,
                    "via_name": str(two_hop["via_map_name"]),
                    "target_map_id": int(map_id),
                    "target_name": mname,
                    "door_x": float(two_hop["door_x"]),
                    "door_y": float(two_hop["door_y"]),
                    "expire_ts": now + 95.0,
                }
                self._log_activity(
                    sl.display_name,
                    f"🧭 {mname} không có Truyền Tống Trận -> Tele qua {two_hop['via_map_name']} ({ch_lbl}) rồi tự đi bộ xuyên cổng!",
                )
            else:
                self._two_hop_walk.pop(sk, None)
                sl.send_ws_bytes(tele_pkt)
                self._log_activity(sl.display_name, f"🌀 Tele thẳng tới {boss_name or mname} · {mname} ({ch_lbl})!")


    def _has_non_uyen_boss_on_map(self, slot_key: str, map_id: int, channel: int, now: float) -> bool:
        """Trả về True nếu trên (map_id, channel) hiện có Boss map/Thế giới còn sống (KHÔNG phải Khích Nhãn Yêu)."""
        if map_id < 0:
            return False
        rt_map = self._realtime_bosses.get(slot_key)
        if rt_map:
            for rb in rt_map.values():
                if now - float(rb.get("ts", 0.0)) > 8.0 or int(rb.get("hp", 0) or 0) <= 0:
                    continue
                bt = int(rb.get("boss_type", 0) or 0)
                bnm = str(rb.get("name") or "").lower()
                if bt not in UYEN_BOSS_TYPES and "khích nhãn" not in bnm:
                    return True
        for b in self._live_bosses.values():
            if int(b.map_id) != int(map_id) or int(b.hp) <= 0:
                continue
            if channel > 0 and int(b.channel) > 0 and int(b.channel) != int(channel):
                continue
            if int(b.boss_id) in UYEN_BOSS_TYPES or "khích nhãn" in str(b.boss_name or "").lower():
                continue
            return True
        return False


    def _is_in_boss_range(self, slot_key: str, fx: float, fy: float, now: float, max_dist: float = 1400.0) -> bool:
        """Kiểm tra nhân vật có đang trong tầm Boss (<= 1400px) hoặc đang có cảnh báo Tuyệt Sát / AoE Boss không."""
        if self._boss_safe_zones.get(slot_key) or self._boss_heavy_aoe.get(slot_key):
            return True
        return bool(self._get_live_boss_targets(slot_key, fx, fy, now, max_dist))


    def _get_dash_charges(self, slot_key: str, now: float) -> float:
        """Tính số stack Dash hiện có (hồi ~2.0s/stack, max 3 stack). Nếu bấm Dash bị kẹt animation (không thấy SEND 0x28 sau 0.35s) thì mở khóa retry ngay thay vì phạt nặng."""
        max_st = 3.0
        rec = self._dash_charges.get(slot_key)
        if rec is None:
            self._dash_charges[slot_key] = (max_st, now)
            return max_st
        chg, last_ts = rec
        pend = self._dash_pending_check.get(slot_key)
        if pend is not None and (now - pend[0]) >= 0.35:
            self._dash_pending_check.pop(slot_key, None)
            miss_map = getattr(self, "_dash_miss_streak", None)
            if miss_map is None:
                miss_map = {}
                self._dash_miss_streak = miss_map
            miss_cnt = miss_map.get(slot_key, 0) + 1
            miss_map[slot_key] = miss_cnt
            # Mở khóa cooldown retry để tick kế thử lại ngay nếu vừa kẹt animation chiêu
            self._boss_last_dash_ts[slot_key] = 0.0
            # Chỉ hạ ước lượng stack xuống < 1 khi trượt liên tiếp >= 3 lần (~1.0s) nghĩa là game thực sự hết stack
            if miss_cnt >= 3:
                chg = min(chg, 0.90)
                miss_map[slot_key] = 0
        new_chg = min(max_st, max(0.0, chg + max(0.0, now - last_ts) / 2.0))
        self._dash_charges[slot_key] = (new_chg, now)
        return new_chg


    def handle_dash_sent(self, slot_key: str) -> None:
        """Ghi nhận nhân vật vừa lướt Dash thật (SEND 0x28) -> trừ 1.0 stack."""
        now = time.monotonic()
        self._dash_pending_check.pop(slot_key, None)
        miss_map = getattr(self, "_dash_miss_streak", None)
        if miss_map is not None:
            miss_map[slot_key] = 0
        cur = self._get_dash_charges(slot_key, now)
        self._dash_charges[slot_key] = (max(0.0, cur - 1.0), now)


    def _can_spare_dash_for_dps(self, slot_key: str, now: float, melee: bool = False) -> bool:
        """Cho phép xả Dash chủ động khi đánh Boss (luôn giữ >= 1.0 stack dự phòng né Tuyệt Sát; Cận chiến xả mượt hơn ở >= 1.35 stack!)."""
        thr = 1.35 if melee else 1.75
        return self._get_dash_charges(slot_key, now) >= thr


    def handle_live_bosses(self, live_bosses: Any) -> None:
        if isinstance(live_bosses, dict):
            self._live_bosses = live_bosses
        elif isinstance(live_bosses, list):
            self._live_bosses = {b.key: b for b in live_bosses}


    def notify_boss_aggro(self, slot_key: str) -> None:
        """Nhận tín hiệu từ RECV 0x4c (Boss đánh trúng nhân vật) -> bật chế độ chạy vòng quanh Boss 4.5s."""
        self._boss_aggro_until[slot_key] = time.monotonic() + 4.5


    def _tick_boss_dodge_slot(self, slot_key: str, slot: Any, fx: float, fy: float, now: float, want_dodge: bool, following_now: bool) -> bool:
        # Chế độ 'Đứng im' (stand_still): KHÔNG di chuyển, KHÔNG né, đứng vững tại chỗ & tự spam toàn bộ skill (1–6 + F2) giống nút ⚡ Skill khi có Boss ở gần!
        if want_dodge and str(self._slot_cfg(slot_key).get("boss_style", "ranged") or "ranged") == "stand_still":
            if self._boss_moving.get(slot_key, False):
                self._boss_moving[slot_key] = False
                slot.release_all_move_keys()
            live_ss = self._get_live_boss_targets(slot_key, fx, fy, now, max_dist=1400.0)
            near_ss = any(
                float(b.get("dist", math.hypot(float(b["x"]) - fx, float(b["y"]) - fy))) <= 1400.0
                for b in live_ss
            )
            if near_ss or slot_key in self._boss_auto_engaged:
                self._boss_active_slots.add(slot_key)
                self._yield_farm_to_activity(slot_key, slot, now, stop_gc=False)
                return True
            return False

        # --- Ưu tiên 1: TỰ NÉ CHIÊU TUYỆT SÁT BOSS & AoE ---
        want_dodge_any = want_dodge
        if want_dodge_any:
            waves = self._boss_safe_zones.get(slot_key)
            if waves:
                # Loại bỏ các đợt đã nổ xong; luôn bám Đợt SỚM NHẤT chưa nổ
                active_waves = [w for w in waves if now < w[0] and w[1]]
                if active_waves:
                    self._boss_safe_zones[slot_key] = active_waves
                    exp_ts, safe_list, danger_list = active_waves[0]
                    next_wave = active_waves[1] if len(active_waves) > 1 else None

                    def _safe_target_xy(z: dict) -> Tuple[float, float, str, float, float]:
                        zx, zy = float(z["x"]), float(z["y"])
                        st_z = int(z.get("style", 0))
                        fs_z = int(z.get("flag_safe", 2))
                        udx, udy = float(z.get("dx", 0.0)), float(z.get("dy", 0.0))
                        ulen = math.hypot(udx, udy)
                        if st_z == 1 and ulen > 0.01:
                            # Hình quạt / miếng Pizza sau lưng Boss (Tích Dịch Võ Vương · Bạt Đao Trảm)
                            ux, uy = udx / ulen, udy / ulen
                            r_sec = float(z.get("r1", 320.0))
                            s_dist = min(max(r_sec * 0.55, 110.0), max(80.0, r_sec - 45.0))
                            return (zx + ux * s_dist, zy + uy * s_dist, "sector", ux, uy)
                        if st_z == 3 and ulen > 0.01:
                            # Hành lang bóng râm sau tảng đá / xe hàng / trụ đá (Kim Hoàn Xà Vương, Sa Tặc Thủ Lĩnh, Liệt Dương Hạt Vương)
                            ux, uy = udx / ulen, udy / ulen
                            r_len = float(z.get("r1", 500.0))
                            proj = (fx - zx) * ux + (fy - zy) * uy
                            t_clamped = min(max(proj, 65.0), max(85.0, r_len - 45.0))
                            return (zx + ux * t_clamped, zy + uy * t_clamped, "strip", ux, uy)
                        return (zx, zy, "soak" if fs_z == 4 else "circle", 0.0, 0.0)

                    # Loại bỏ vòng sáng nằm đè lên cổng dịch chuyển (< 260px) nếu còn vòng sáng khác an toàn
                    non_portal_safe = [
                        z for z in safe_list
                        if not self._is_point_near_portal(slot_key, _safe_target_xy(z)[0], _safe_target_xy(z)[1], 150.0)
                    ]
                    pick_pool = non_portal_safe if non_portal_safe else safe_list
                    nearest = min(
                        pick_pool,
                        key=lambda z: math.hypot(_safe_target_xy(z)[0] - fx, _safe_target_xy(z)[1] - fy),
                    )
                    tx, ty, safe_kind, sec_ux, sec_uy = _safe_target_xy(nearest)
                    dist_to_center = math.hypot(tx - fx, ty - fy)
                    # Nâng cấp v6.3 (sửa lỗi Tử Hà Bàn Long & Tử Tiêu Long Ngâm kéo người từ ngoài an toàn CHUI VÀO vùng tử thần!):
                    # - Với vòng tử thần lớn (r1 >= 250px, vd 640px): CHỈ nguy hiểm khi đang đứng TRONG vòng (dist <= r1 + 50px)!
                    #   Nếu đã đứng ngoài vòng (vd 709px > 690px) -> ĐÃ AN TOÀN, tuyệt đối KHÔNG chui ngược vào trong!
                    # - Với Tử Hà Bàn Long (r1 <= 100px — vòng rồng cuộn bán kính ~480px, fl=2 là khe thoát ra ngoài):
                    #   CHỈ chạy qua khe sáng khi đang BỊ NHỐT BÊN TRONG (dist <= 520px); nếu đang ở ngoài (> 520px) -> TUYỆT ĐỐI KHÔNG CHUI VÀO!
                    def _is_inside_danger(dz_zone: dict) -> bool:
                        r_dz = float(dz_zone.get("r1", 640.0))
                        d_dz = math.hypot(float(dz_zone["x"]) - fx, float(dz_zone["y"]) - fy)
                        if r_dz <= 100.0:
                            return d_dz <= 520.0
                        return d_dz <= (r_dz + 50.0)

                    in_danger_zone = (not danger_list) or any(_is_inside_danger(dz_zone) for dz_zone in danger_list)
                    in_danger = (dist_to_center <= 1800.0) and in_danger_zone
                    # Nếu vòng sáng an toàn còn > 1.35s mới nổ NHƯNG đang có tia/vòng AoE sắp nổ ngay (<= 0.65s) sát người ->
                    # ưu tiên nhường Priority 1B né đòn sắp nổ trước rồi mới chạy vào vòng sáng (tránh chạy xuyên tia chết oan như Côn Bằng 16:10:09)!
                    imminent_aoe = False
                    if (exp_ts - now) > 1.35:
                        for h_exp, h_z in (self._boss_heavy_aoe.get(slot_key) or []):
                            h_rem = h_exp - now
                            if 0.0 < h_rem <= 0.65:
                                h_st = int(h_z.get("style", -1))
                                h_r1 = float(h_z.get("r1", 0.0))
                                if h_st == 3 and math.hypot(fx - float(h_z.get("x", 0.0)), fy - float(h_z.get("y", 0.0))) <= h_r1 + 30.0:
                                    imminent_aoe = True
                                    break
                                if h_st == 0 and h_r1 >= 110.0 and math.hypot(fx - float(h_z.get("x", 0.0)), fy - float(h_z.get("y", 0.0))) <= h_r1 + 20.0:
                                    imminent_aoe = True
                                    break
                    if in_danger and not imminent_aoe:
                        # Báo vào Log 1 lần cho mỗi chuỗi tuyệt sát
                        if now >= self._boss_dodge_logged_until.get(slot_key, 0.0):
                            final_exp = active_waves[-1][0]
                            self._boss_dodge_logged_until[slot_key] = final_exp
                            rem_s = max(0.1, exp_ts - now - 0.15)
                            ult_lbl = self._boss_ult_names.get(slot_key, "Tuyệt Sát Boss")
                            w_txt = f"{len(active_waves)} đợt (Đợt 1 còn {rem_s:.1f}s)" if len(active_waves) > 1 else f"còn {rem_s:.1f}s"
                            tag_map = {
                                "sector": " [Hình quạt]",
                                "strip": " [Bóng sau đá]",
                                "soak": " [Vòng đứng chung]",
                            }
                            shape_tag = tag_map.get(safe_kind, "")
                            self._log_activity(
                                slot.display_name,
                                f"🛡 Boss tung chiêu ({ult_lbl}{shape_tag}) -> Đang né {w_txt}!",
                            )

                        is_moving_gap = False

                        # Ép mép đón đầu hướng đợt kế tiếp (chỉ áp dụng cho vòng tròn cố định style=0)
                        if (not is_moving_gap) and safe_kind == "circle" and next_wave is not None and next_wave[1]:
                            nxt_spot = min(
                                next_wave[1],
                                key=lambda z: math.hypot(_safe_target_xy(z)[0] - tx, _safe_target_xy(z)[1] - ty),
                            )
                            ntx, nty = _safe_target_xy(nxt_spot)[:2]
                            ndx, ndy = ntx - tx, nty - ty
                            ndist = math.hypot(ndx, ndy)
                            if ndist > 30.0:
                                shift_r = min(20.0, float(nearest.get("r1", 42.0)) * 0.45)
                                tx += (ndx / ndist) * shift_r
                                ty += (ndy / ndist) * shift_r

                        dx = tx - fx
                        dy = ty - fy
                        dist_to_target = math.hypot(dx, dy)
                        if is_moving_gap:
                            arrived = dist_to_target <= 28.0
                        elif safe_kind in ("circle", "soak"):
                            r_safe = float(nearest.get("r1", 42.0))
                            arrived = dist_to_target <= max(20.0, min(48.0, r_safe * 0.50))
                        elif safe_kind == "strip":
                            # Đã đứng gọn trong dải bóng râm sau vật cản (cách đá >= 45px và lệch trục <= w - 8)
                            zx0, zy0 = float(nearest["x"]), float(nearest["y"])
                            r_len = float(nearest.get("r1", 500.0))
                            half_w = max(10.0, float(nearest.get("w", 26.0)) - 8.0)
                            proj = (fx - zx0) * sec_ux + (fy - zy0) * sec_uy
                            perp = abs((fx - zx0) * (-sec_uy) + (fy - zy0) * sec_ux)
                            arrived = (45.0 <= proj <= max(75.0, r_len - 25.0)) and (perp <= half_w)
                        else:
                            arrived = dist_to_target <= 26.0
                            if not arrived:
                                d_apex = math.hypot(fx - float(nearest["x"]), fy - float(nearest["y"]))
                                r_sec = float(nearest.get("r1", 320.0))
                                if 75.0 <= d_apex <= max(100.0, r_sec - 30.0):
                                    dot = ((fx - float(nearest["x"])) * sec_ux + (fy - float(nearest["y"])) * sec_uy) / d_apex
                                    if dot >= 0.90:
                                        arrived = True

                        if arrived:
                            # Thiên Lý Hành Vân bản mới (12/2026): "lắc tại chỗ không tính" -> KHÔNG lắc vi mô ±14px trong lõi an toàn,
                            # đứng vững gọn giữa vòng an toàn Tuyệt Sát tránh giật lệch mép!
                            if self._boss_moving.get(slot_key, False):
                                self._boss_moving[slot_key] = False
                                slot.release_all_move_keys()
                        else:
                            # Luôn đi qua Vùng Cấm Tuyệt Đối 340px quanh cổng dịch chuyển!
                            sdx, sdy = self._steer_avoid_portals(slot_key, fx, fy, dx, dy)
                            slen = max(1.0, math.hypot(sdx, sdy))
                            sux, suy = sdx / slen, sdy / slen
                            dz = 14.0
                            slot.set_move_keys_bg(up=(sdy < -dz), down=(sdy > dz), left=(sdx < -dz), right=(sdx > dz))
                            # Tự bấm Shift (Dash): chiêu Rồng Dash sớm từ >120px (CD 0.6s), vòng tròn cố định >210px (CD 0.9s)
                            dash_thr = 120.0 if is_moving_gap else 210.0
                            dash_cd = 0.60 if is_moving_gap else 0.90
                            if (
                                dist_to_target > dash_thr
                                and (now - self._boss_last_dash_ts.get(slot_key, 0.0)) >= dash_cd
                                and not self._is_point_near_portal(slot_key, fx + sux * 192.0, fy + suy * 192.0, 320.0)
                            ):
                                self._boss_last_dash_ts[slot_key] = now
                                slot.tap_dash_bg()
                            self._boss_moving[slot_key] = True
                        self._boss_active_slots.add(slot_key)
                        return True
                else:
                    self._boss_safe_zones.pop(slot_key, None)

            # --- Ưu tiên 1B: NÉ ĐA CHIÊU THƯỜNG v4.9 (tìm điểm an toàn 12 hướng tránh ĐỒNG THỜI mọi tia/nhẫn/vòng AoE) ---
            # Chế độ 'All in': CHỈ né Tuyệt Sát (_is_lethal_ult), tank thẳng mọi đòn AoE thường!
            is_all_in_style = str(self._slot_cfg(slot_key).get("boss_style", "ranged") or "ranged") == "all_in"
            heavy_list = self._boss_heavy_aoe.get(slot_key)
            if heavy_list:
                active_h = [
                    h for h in heavy_list
                    if now < h[0] and ((not is_all_in_style) or bool(h[1].get("_is_lethal_ult", False)))
                ]
                if active_h:
                    self._boss_heavy_aoe[slot_key] = active_h
                    threatened = False
                    need_urgent_dash = False
                    eval_zones: List[Tuple[float, dict]] = []
                    for hexp, hz in active_h:
                        rem = hexp - now
                        win = float(hz.get("_run_away_window", 0.0))
                        if win > 0.0 and rem > win:
                            continue
                        eval_zones.append((rem, hz))
                        st = int(hz.get("style", -1))
                        zx, zy = float(hz.get("x", 0.0)), float(hz.get("y", 0.0))
                        r1 = float(hz.get("r1", 0.0))
                        r2 = float(hz.get("r2", 0.0))
                        rx, ry = fx - zx, fy - zy
                        dist = math.hypot(rx, ry)
                        if st == 0:
                            if hz.get("_gravity_core"):
                                # Lõi Hư Không Hấp Lực (Hư Không Thôn Thiên Ma): nếu đứng gần < 190px -> kích Dash thoát lực hút ngay!
                                if dist < 190.0:
                                    threatened = True
                                    if rem <= 1.25:
                                        need_urgent_dash = True
                            else:
                                # Vòng đáp lớn (Côn Bằng 150px -> +68px, 120px -> +52px): kích Dash thoát sớm!
                                margin = 68.0 if r1 >= 145.0 else (52.0 if r1 >= 110.0 else (42.0 if win > 0.0 else 22.0))
                                if dist < r1 + margin:
                                    threatened = True
                                    # Vòng đáp nhanh (vd Côn Bằng · Thuấn Di Ấn r1=120px, dur=0.85s; Cuồng Phong 150px):
                                    # kích Shift Dash sớm từ rem <= 1.05s để thoát sạch khỏi vùng đáp trước khi Boss rơi xuống!
                                    if r1 >= 110.0 and rem <= 1.05:
                                        need_urgent_dash = True
                                    elif rem <= 0.55 and (r1 - dist) > 95.0:
                                        need_urgent_dash = True
                        elif st == 1:
                            if dist < r1 + 18.0:
                                udx, udy = float(hz.get("dx", 0.0)), float(hz.get("dy", 0.0))
                                ulen = math.hypot(udx, udy)
                                if ulen > 0.01 and dist > 1.0:
                                    dot = (rx * (udx / ulen) + ry * (udy / ulen)) / dist
                                    # Góc quạt chuẩn (~36° nửa góc -> không né oan giữa 6 cánh quạt 30° của Bạch Trạch!)
                                    if dot >= 0.80:
                                        threatened = True
                                        if rem <= 0.60 and dist > 60.0:
                                            need_urgent_dash = True
                                elif dist <= 45.0:
                                    threatened = True
                        elif st == 2:
                            if (r2 - 10.0) < dist < (r1 + 20.0):
                                threatened = True
                                if rem <= 0.65 and r1 >= 180.0:
                                    need_urgent_dash = True
                        elif st == 3:
                            udx, udy = float(hz.get("dx", 0.0)), float(hz.get("dy", 0.0))
                            ulen = math.hypot(udx, udy)
                            if ulen > 0.01:
                                ux, uy = udx / ulen, udy / ulen
                                proj = rx * ux + ry * uy
                                perp = rx * (-uy) + ry * ux
                                is_lu = bool(hz.get("_is_lethal_ult", False))
                                half_w = max(float(hz.get("w", 24.0)), 22.0) + (80.0 if is_lu else 18.0)
                                pad_len = 120.0 if is_lu else 24.0
                                if -pad_len <= proj <= r1 + pad_len and abs(perp) <= half_w:
                                    threatened = True
                                    if is_lu and rem <= 2.4:
                                        need_urgent_dash = True
                                    elif rem <= 0.70:
                                        need_urgent_dash = True

                    if threatened and eval_zones:
                        any_lethal_ult = any(bool(hz.get("_is_lethal_ult", False)) for _, hz in eval_zones)
                        # Nếu đang nằm trong vùng AoE rộng (r1 >= 220px, vd Hư Không Hấp Lực 360px) -> dùng bước nhảy dài & TẮT lực kéo về Boss!
                        in_wide_aoe = any(
                            (int(hz.get("style", -1)) == 0)
                            and (float(hz.get("r1", 0.0)) >= 220.0 or bool(hz.get("_gravity_core", False)))
                            and math.hypot(fx - float(hz.get("x", 0.0)), fy - float(hz.get("y", 0.0))) < float(hz.get("r1", 0.0)) + 45.0
                            for _, hz in eval_zones
                        )
                        if in_wide_aoe:
                            need_urgent_dash = True
                        # Nếu bị chùm >= 3 hình quạt (shape=11, r1=200px ở Thiên Ma Lão Tổ / Bạch Trạch Yêu Hoàng)
                        # -> nới tầm thoát ra ngoài r1 + 55px và kích Shift Dash thoát sạch 6 quạt trong 1 nhịp!
                        cone_r1s = [float(hz.get("r1", 0.0)) for _, hz in eval_zones if int(hz.get("style", -1)) == 1]
                        is_multi_cone = len(cone_r1s) >= 3
                        max_cone_r1 = max(cone_r1s) if cone_r1s else 0.0
                        if is_multi_cone and any(rem_z <= 0.85 for rem_z, hz in eval_zones if int(hz.get("style", -1)) == 1):
                            need_urgent_dash = True
                        boss_far_thr = max(265.0, max_cone_r1 + 60.0) if is_multi_cone else 265.0
                        # Nâng cấp v6.1: Thêm bước dài (265px, 355px) cho vòng rộng 360px & tắt lực kéo về Boss khi đang thoát vòng rộng/tuyệt sát!
                        if in_wide_aoe:
                            step_ds = (265.0, 355.0, 190.0)
                        elif need_urgent_dash or is_multi_cone or any_lethal_ult:
                            step_ds = (195.0, 120.0)
                        else:
                            step_ds = (85.0, 145.0, 200.0)
                        rb_pos = None if (any_lethal_ult or in_wide_aoe) else self._recent_boss_pos.get(slot_key)
                        ref_bxy = (rb_pos[1], rb_pos[2]) if (rb_pos is not None and now < rb_pos[0]) else None
                        best_cand = None
                        best_score = 1e18
                        for step_d in step_ds:
                            for k_ang in range(16):
                                ang = k_ang * (math.pi / 8.0)
                                cand_x = fx + math.cos(ang) * step_d
                                cand_y = fy + math.sin(ang) * step_d
                                score = 0.0 if step_d <= 125.0 else 45.0
                                if self._is_point_near_portal(slot_key, cand_x, cand_y, 165.0):
                                    score += 6000.0
                                # Lọc tường tĩnh KPM2 khi né Tuyệt Sát / AoE Boss -> tuyệt đối không lùi đập lưng vào vách đá/bờ nước!
                                ch_dod = self._slot_char.get(slot_key)
                                if ch_dod is not None and ch_dod.map_id >= 0:
                                    if self._nav_grid.is_tile_blocked(int(ch_dod.map_id), int(cand_x) // 64, int(cand_y) // 64) or (
                                        not self._nav_grid.has_line_of_sight(int(ch_dod.map_id), fx, fy, cand_x, cand_y)
                                    ):
                                        score += 25000.0
                                if ref_bxy is not None:
                                    _eng1b = self._last_boss_engaged.get(slot_key)
                                    _bt1b = int(_eng1b[2]) if (_eng1b and now - _eng1b[0] <= 60.0) else 0
                                    _wb1b = self._get_slot_combat_band(slot_key, boss_id=_bt1b)
                                    _min_b1b = float(_wb1b["min_r"])
                                    _max_b1b = max(boss_far_thr, float(_wb1b["max_r"]) + 35.0)
                                    db_c = math.hypot(cand_x - ref_bxy[0], cand_y - ref_bxy[1])
                                    if db_c > _max_b1b:
                                        score += (db_c - _max_b1b) * 6.0
                                    elif db_c < _min_b1b:
                                        # Phạt cực nặng điểm né lao vào trong vành đai Boss với vũ khí Đánh xa!
                                        score += (_min_b1b - db_c) * (32.0 if _wb1b["mode"] == "ranged" else 8.0)
                                        if _wb1b["mode"] == "ranged" and db_c < (_min_b1b - 25.0):
                                            score += 4500.0
                                for rem_z, hz in eval_zones:
                                    is_lu = bool(hz.get("_is_lethal_ult", False))
                                    base_pen = 50000.0 if is_lu else 10000.0
                                    urg = 2.5 if (is_lu or rem_z <= 0.7) else 1.0
                                    st = int(hz.get("style", -1))
                                    zx, zy = float(hz.get("x", 0.0)), float(hz.get("y", 0.0))
                                    r1 = float(hz.get("r1", 0.0))
                                    r2 = float(hz.get("r2", 0.0))
                                    crx, cry = cand_x - zx, cand_y - zy
                                    cdist = math.hypot(crx, cry)
                                    if st == 0:
                                        if hz.get("_gravity_core"):
                                            need_r = 210.0
                                            if cdist < need_r:
                                                score += (15000.0 + (need_r - cdist) * 35.0) * urg
                                        else:
                                            need_r = r1 + (44.0 if (is_lu or float(hz.get("_run_away_window", 0.0)) > 0.0) else 22.0)
                                            if cdist < need_r:
                                                score += (base_pen + (need_r - cdist) * 25.0) * urg
                                    elif st == 1:
                                        if cdist < r1 + 20.0:
                                            udx, udy = float(hz.get("dx", 0.0)), float(hz.get("dy", 0.0))
                                            ulen = math.hypot(udx, udy)
                                            if ulen > 0.01 and cdist > 1.0:
                                                cdot = (crx * (udx / ulen) + cry * (udy / ulen)) / cdist
                                                if cdot >= 0.58:
                                                    score += (base_pen + (cdot - 0.58) * 3000.0) * urg
                                    elif st == 2:
                                        if (r2 - 12.0) < cdist < (r1 + 24.0):
                                            pen = min(cdist - (r2 - 12.0), (r1 + 24.0) - cdist)
                                            score += (base_pen + max(0.0, pen) * 25.0) * urg
                                        elif r2 <= 105.0 and (r1 - r2) >= 100.0 and cdist <= r2 + 8.0:
                                            # CHỈ ép thoát ra ngoài r1 với Nhẫn đơn lõi hẹp (vd Băng Triều 240/90, Uyên Hạch 280/70).
                                            # Với Sóng Nhẫn Lan (Waves: r1-r2 <= 80px, vd Tiên Ma Đồng Thể 55px) -> cho phép bước vào lõi vừa nổ!
                                            score += 6000.0 * urg
                                    elif st == 3:
                                        udx, udy = float(hz.get("dx", 0.0)), float(hz.get("dy", 0.0))
                                        ulen = math.hypot(udx, udy)
                                        if ulen > 0.01:
                                            ux, uy = udx / ulen, udy / ulen
                                            cproj = crx * ux + cry * uy
                                            cperp = abs(crx * (-uy) + cry * ux)
                                            half_w = max(float(hz.get("w", 24.0)), 22.0) + (80.0 if is_lu else 22.0)
                                            pad_len = 120.0 if is_lu else 24.0
                                            if -pad_len <= cproj <= r1 + pad_len and cperp <= half_w:
                                                score += (base_pen + (half_w - cperp) * 45.0) * urg
                                # Kẹp điểm né bên trong Cốt Lung (Thần Tâm Ma Tạng Pha 3) nếu đang kích hoạt
                                clamp_a = self._boss_arena_clamp.get(slot_key)
                                if clamp_a is not None and now < clamp_a[0]:
                                    d_cl = math.hypot(cand_x - clamp_a[1], cand_y - clamp_a[2])
                                    if d_cl > clamp_a[3]:
                                        score += 14000.0 + (d_cl - clamp_a[3]) * 35.0
                                if score < best_score:
                                    best_score = score
                                    best_cand = (cand_x, cand_y)

                        if best_cand is not None:
                            esc_vx, esc_vy = best_cand[0] - fx, best_cand[1] - fy
                            esc_vx, esc_vy = self._steer_avoid_portals(slot_key, fx, fy, esc_vx, esc_vy)
                            elen = max(1.0, math.hypot(esc_vx, esc_vy))
                            esc_vx /= elen
                            esc_vy /= elen
                            slot.set_move_keys_bg(
                                up=(esc_vy < -0.25),
                                down=(esc_vy > 0.25),
                                left=(esc_vx < -0.25),
                                right=(esc_vx > 0.25),
                            )
                            # Đánh xa: cấm kích Shift Dash 1B nếu điểm đáp lao thẳng vào bụng Boss (< min_r - 20px), trừ khi đang né Tuyệt Sát!
                            allow_1b_dash = True
                            if need_urgent_dash and (not any_lethal_ult):
                                rb_dash = self._recent_boss_pos.get(slot_key)
                                if rb_dash is not None and now < rb_dash[0]:
                                    _eng1d = self._last_boss_engaged.get(slot_key)
                                    _bt1d = int(_eng1d[2]) if (_eng1d and now - _eng1d[0] <= 60.0) else 0
                                    _wb1d = self._get_slot_combat_band(slot_key, boss_id=_bt1d)
                                    if _wb1d["mode"] == "ranged":
                                        _land_bdist = math.hypot((fx + esc_vx * 210.0) - rb_dash[1], (fy + esc_vy * 210.0) - rb_dash[2])
                                        if _land_bdist < float(_wb1d["min_r"]) - 20.0:
                                            allow_1b_dash = False
                            if (
                                need_urgent_dash
                                and allow_1b_dash
                                and (now - self._boss_last_dash_ts.get(slot_key, 0.0)) >= 0.85
                                and not self._is_point_near_portal(slot_key, fx + esc_vx * 192.0, fy + esc_vy * 192.0, 320.0)
                            ):
                                self._boss_last_dash_ts[slot_key] = now
                                slot.tap_dash_bg()
                            self._boss_moving[slot_key] = True
                            self._boss_active_slots.add(slot_key)
                            return True
                else:
                    self._boss_heavy_aoe.pop(slot_key, None)

        # Khóa đứng yên tuyệt đối khi đang tương tác / giải Ngộ Đạo Bia Truyền Thừa (TRÊN cả Nguyên Khí Triều, Nhặt đồ, Theo ĐT, Farm!)
        bia_locked = (now < self._bia_lock_until.get(slot_key, 0.0)) or any(
            k_b[0] == slot_key and now < exp_b for k_b, exp_b in self._bia_quiz_pending.items()
        )
        if bia_locked:
            self._event_active_slots.add(slot_key)
            if self._boss_moving.get(slot_key, False):
                self._boss_moving[slot_key] = False
                slot.release_all_move_keys()
            return True

        # Kiểm tra đang trong tầm Boss (<= 1400px): CHỈ ưu tiên chặn Sự kiện / Farm khi acc ĐANG BẬT Đánh Boss hoặc Kiting Boss!
        # (Nếu acc tắt cả Đánh Boss lẫn Kiting Boss -> Nguyên Khí Triều, Sự kiện & Farm chạy tự do 100% không bị Boss chặn!)
        return False

    def _tick_boss_combat_slot(self, slot_key: str, slot: Any, fx: float, fy: float, now: float, want_dodge: bool, want_fboss: bool, following_now: bool) -> bool:
        # --- Ưu tiên 3: TỰ ĐI THEO & GIỮ CỰ LY ĐÁNH GẦN / ĐÁNH XA TỰ ĐỘNG THEO VŨ KHÍ (tầm quét 2000px, bám 3200px) ---
        # Khi đang có Tuyệt Sát trên sân (vòng nổ 640px / Tử Hà Bàn Long / đường bổ nhào Hư Không Phá Thiên):
        # TUYỆT ĐỐI KHÔNG chạy đuổi theo Boss vào trong vùng tuyệt sát! Đứng yên an toàn ngoài vòng chờ nổ xong!
        active_ult_hold = bool(self._boss_safe_zones.get(slot_key)) or any(
            (now < h[0]) and bool(h[1].get("_is_lethal_ult", False))
            for h in (self._boss_heavy_aoe.get(slot_key) or [])
        )
        if active_ult_hold and want_dodge:
            self._boss_active_slots.add(slot_key)
            if self._boss_moving.get(slot_key, False):
                self._boss_moving[slot_key] = False
                slot.release_all_move_keys()
            return True

        if want_fboss:
            scan_boss_r = 3200.0 if (slot_key in self._boss_auto_engaged) else 2000.0
            boss_targets = self._get_live_boss_targets(slot_key, fx, fy, now, scan_boss_r)
            boss_xy: Optional[Tuple[float, float]] = None
            best_bdist = scan_boss_r
            boss_reach = 60.0
            boss_bt = 0
            boss_hp_pct = 100.0
            boss_hp_cur = 0
            if boss_targets:
                bt0 = boss_targets[0]
                boss_xy = (float(bt0["x"]), float(bt0["y"]))
                best_bdist = float(bt0["dist"])
                boss_reach = float(bt0.get("reach", 60.0) or 60.0)
                boss_bt = int(bt0.get("boss_type", 0) or 0)
                boss_hp_pct = float(bt0.get("hp_pct", 100.0) or 100.0)
                boss_hp_cur = int(bt0.get("hp", 0) or 0)

            # Tự xác nhận bám Boss khi đang bật Đánh Boss và vào tầm phát hiện rộng (<= 1300px)
            auto_engaged = slot_key in self._boss_auto_engaged
            if boss_xy is not None and best_bdist <= 1300.0 and want_dodge:
                self._boss_auto_engaged.add(slot_key)
                auto_engaged = True
            elif boss_xy is None or best_bdist > 3200.0:
                self._boss_auto_engaged.discard(slot_key)
                auto_engaged = False

            if boss_xy is not None and (want_fboss or auto_engaged):
                bx, by = boss_xy
                dx = bx - fx
                dy = by - fy

                # 1) Côn Bằng Tàn Hồn bay lên trời (mech.3 — Côn Bằng Giáng Thế):
                #    Cái bóng lướt đuổi theo người chơi ~8s rồi khóa điểm đáp r1=150px -> KHÔNG áp sát bóng, chạy thẳng ra ngoài >= 320px!
                cb_air_exp = self._con_bang_air_until.get(slot_key, 0.0)
                if want_dodge and now < cb_air_exp:
                    # Tự tắt sớm nếu Boss đã hạ cánh (HP bắt đầu tụt giảm sau > 2.5s)
                    air_hp_info = self._con_bang_air_hp.get(slot_key)
                    if air_hp_info is not None and (now - air_hp_info[0]) >= 2.5 and air_hp_info[1] > 0:
                        rt_cb_now = self._realtime_bosses.get(slot_key) or {}
                        if any(0 < int(r.get("hp", 0)) < air_hp_info[1] - 1000 for r in rt_cb_now.values()):
                            self._con_bang_air_until.pop(slot_key, None)
                            cb_air_exp = 0.0
                if want_dodge and now < cb_air_exp:
                    if best_bdist < 330.0:
                        flee_vx = (fx - bx) if best_bdist > 5.0 else 100.0
                        flee_vy = (fy - by) if best_bdist > 5.0 else 0.0
                        flee_vx, flee_vy = self._steer_avoid_portals(slot_key, fx, fy, flee_vx, flee_vy)
                        flee_vx, flee_vy = self._steer_avoid_boss_aoe(slot_key, fx, fy, flee_vx, flee_vy, now)
                        flen = max(1.0, math.hypot(flee_vx, flee_vy))
                        fux, fuy = flee_vx / flen, flee_vy / flen
                        slot.set_move_keys_bg(up=(fuy < -0.25), down=(fuy > 0.25), left=(fux < -0.25), right=(fux > 0.25))
                        if (
                            best_bdist < 220.0
                            and (now - self._boss_last_dash_ts.get(slot_key, 0.0)) >= 0.90
                            and not self._is_point_near_portal(slot_key, fx + fux * 192.0, fy + fuy * 192.0, 320.0)
                        ):
                            self._boss_last_dash_ts[slot_key] = now
                            slot.tap_dash_bg()
                        self._boss_moving[slot_key] = True
                        return True
                    else:
                        if self._boss_moving.get(slot_key, False):
                            self._boss_moving[slot_key] = False
                            slot.release_all_move_keys()
                        return True

                # 1b) Côn Bằng Tàn Hồn gắn bom vòng đỏ (mech.2 — Thuấn Di Ấn):
                #     Mỗi acc tự tách sang 1 góc riêng (0°/90°/180°/270° quanh Boss, bán kính >= 290px) để không bao giờ nổ chồng 1-shot!
                #     Khi vòng bom 120px (dur=0.85s) xuất hiện dưới chân, Ưu tiên 1B (chạy trước) sẽ tự kích Shift Dash thoát ngay!
                if want_dodge and now < self._con_bang_bomb_until.get(slot_key, 0.0):
                    p_idx_b = self._parse_slot_key(slot_key)
                    s_ang_idx = (p_idx_b[1] if p_idx_b is not None else 0) % 4
                    spread_ang = s_ang_idx * (math.pi * 0.5)
                    wband_b = self._get_slot_combat_band(slot_key, boss_reach=boss_reach, boss_id=boss_bt)
                    spread_r = max(290.0, float(wband_b["ideal_r"]) + 65.0)
                    sp_tx = bx + math.cos(spread_ang) * spread_r
                    sp_ty = by + math.sin(spread_ang) * spread_r
                    d_sp = math.hypot(sp_tx - fx, sp_ty - fy)
                    if d_sp > 55.0:
                        svx, svy = self._steer_avoid_portals(slot_key, fx, fy, sp_tx - fx, sp_ty - fy)
                        svx, svy = self._steer_avoid_boss_aoe(slot_key, fx, fy, svx, svy, now)
                        slen = math.hypot(svx, svy)
                        if slen >= 1.0:
                            sux, suy = svx / slen, svy / slen
                            slot.set_move_keys_bg(up=(suy < -0.25), down=(suy > 0.25), left=(sux < -0.25), right=(sux > 0.25))
                            self._boss_moving[slot_key] = True
                            return True
                    else:
                        if self._boss_moving.get(slot_key, False):
                            self._boss_moving[slot_key] = False
                            slot.release_all_move_keys()
                        return True

                # 2) Chống bước ngược vào Sóng Nhẫn Lan (st=2, vd nhẫn 50/100/150/200 của Thiên Niên Thụ Vương / Thần Tâm Ma Tạng):
                #    - Chế độ 'All in': BỎ QUA nhẫn AoE thường (chỉ né nếu _is_lethal_ult=True)!
                #    - Cận chiến thường: khi đang ở ngoài vòng nhẫn lớn nhất, TIẾP TỤC chạy vòng tròn 1 chiều ngoài mép nhẫn thay vì đứng im!
                is_all_in_ring = str(self._slot_cfg(slot_key).get("boss_style", "ranged") or "ranged") == "all_in"
                active_rings = [
                    hz for hexp, hz in (self._boss_heavy_aoe.get(slot_key) or [])
                    if now < hexp
                    and int(hz.get("style", -1)) == 2
                    and ((not is_all_in_ring) or bool(hz.get("_is_lethal_ult", False)))
                ]
                if want_dodge and active_rings:
                    max_ring_r1 = max(float(hz.get("r1", 0.0)) for hz in active_rings)
                    if best_bdist >= max_ring_r1 + 4.0:
                        wband_r = self._get_slot_combat_band(slot_key, boss_reach=boss_reach, boss_id=boss_bt)
                        if wband_r["mode"] == "melee":
                            sdir_rg = self._boss_strafe_dir.get(slot_key, 1)
                            ux_rg = dx / max(1.0, best_bdist)
                            uy_rg = dy / max(1.0, best_bdist)
                            tx_rg = -uy_rg * sdir_rg
                            ty_rg = ux_rg * sdir_rg
                            rvx_g, rvy_g = self._steer_avoid_portals(slot_key, fx, fy, tx_rg * 120.0, ty_rg * 120.0)
                            rvx_g, rvy_g = self._steer_avoid_boss_aoe(slot_key, fx, fy, rvx_g, rvy_g, now)
                            rlen_g = math.hypot(rvx_g, rvy_g)
                            if rlen_g >= 1.0:
                                rux_g, ruy_g = rvx_g / rlen_g, rvy_g / rlen_g
                                slot.set_move_keys_bg(up=(ruy_g < -0.25), down=(ruy_g > 0.25), left=(rux_g < -0.25), right=(rux_g > 0.25))
                                self._boss_moving[slot_key] = True
                                return True
                        if self._boss_moving.get(slot_key, False):
                            self._boss_moving[slot_key] = False
                            slot.release_all_move_keys()
                        return True

                # 2b) Bảo vệ Cận chiến vừa hồi sinh / tụt máu sâu (< 65% HP) cạnh Boss (vd Thần Tâm Ma Tạng Pha 3 đánh 6-8k/đòn):
                #     Tạm lùi nhẹ ra ngoài tầm đánh thường (>= 230px) thay vì lao mặt vào ăn 1-shot khi chỉ còn 50% máu!
                ch_hp_chk = self._slot_char.get(slot_key)
                max_hp_map = getattr(self, "_slot_max_hp", None)
                if max_hp_map is None:
                    max_hp_map = {}
                    self._slot_max_hp = max_hp_map
                if ch_hp_chk is not None and ch_hp_chk.hp and ch_hp_chk.hp > max_hp_map.get(slot_key, 0):
                    max_hp_map[slot_key] = int(ch_hp_chk.hp)
                mhp_est = max_hp_map.get(slot_key, 0)
                if (
                    want_dodge
                    and ch_hp_chk is not None
                    and ch_hp_chk.hp is not None
                    and mhp_est > 0
                    and 0 < ch_hp_chk.hp < int(mhp_est * 0.65)
                    and best_bdist < 235.0
                ):
                    ux_lv = dx / max(1.0, best_bdist)
                    uy_lv = dy / max(1.0, best_bdist)
                    lvx, lvy = self._steer_avoid_portals(slot_key, fx, fy, -ux_lv * 160.0, -uy_lv * 160.0)
                    lvx, lvy = self._steer_avoid_boss_aoe(slot_key, fx, fy, lvx, lvy, now)
                    llen = math.hypot(lvx, lvy)
                    if llen >= 1.0:
                        lux, luy = lvx / llen, lvy / llen
                        slot.set_move_keys_bg(up=(luy < -0.25), down=(luy > 0.25), left=(lux < -0.25), right=(lux > 0.25))
                        self._boss_moving[slot_key] = True
                        return True

                was_bm = self._boss_moving.get(slot_key, False)
                wband = self._get_slot_combat_band(slot_key, boss_reach=boss_reach, boss_id=boss_bt)
                w_min_r = float(wband["min_r"])
                w_ideal_r = float(wband["ideal_r"])
                w_max_r = float(wband["max_r"])
                stop_r = w_max_r if was_bm else float(wband["stop_r"])

                # =========================================================================
                # 2b-bis) BẢO VỆ ĐÁNH XA VỪA HỒI SINH (2.5s đầu): lập tức lùi ra khỏi tầm Boss/Donut (>= 270px)
                #         để không đứng yên tại điểm hồi sinh ăn trọn chu kỳ chiêu kế tiếp (vd Quy Khư Hải Hoàng 7s)!
                # =========================================================================
                rev_ts = getattr(self, "_just_revived_ts", {}).get(slot_key, 0.0)
                if (
                    want_dodge
                    and wband["mode"] == "ranged"
                    and rev_ts > 0.0
                    and (now - rev_ts) <= 2.5
                    and best_bdist < max(270.0, w_ideal_r)
                ):
                    ux_rv = dx / max(1.0, best_bdist)
                    uy_rv = dy / max(1.0, best_bdist)
                    rvx, rvy = self._steer_avoid_portals(slot_key, fx, fy, -ux_rv * 180.0, -uy_rv * 180.0)
                    rvx, rvy = self._steer_avoid_boss_aoe(slot_key, fx, fy, rvx, rvy, now)
                    rlen = math.hypot(rvx, rvy)
                    if rlen >= 1.0:
                        rux, ruy = rvx / rlen, rvy / rlen
                        slot.set_move_keys_bg(up=(ruy < -0.25), down=(ruy > 0.25), left=(rux < -0.25), right=(rux > 0.25))
                        self._boss_moving[slot_key] = True
                        return True

                # =========================================================================
                # 2c) BOSS SẮP CHẾT -> TẤT CẢ NHÂN VẬT TIẾN VỀ VÒNG NHẶT ĐỒ AN TOÀN (75..120px) QUANH BOSS!
                #     - Boss máu trâu Nguyên Anh (vd 68M HP): chỉ áp sát khi < 3% (hoặc < 5% và <= 1.8M HP) để không lao vào quá sớm.
                #     - Không Dash nếu < 340px (tránh lướt lố 240px đâm thẳng vào tâm 10px) và không đứng im ở < 75px!
                # =========================================================================
                boss_near_death = (0.0 < boss_hp_pct < 3.0) or (
                    0.0 < boss_hp_pct < 5.0 and 0 < boss_hp_cur <= 1_800_000
                )
                if boss_near_death:
                    if best_bdist > 120.0:
                        lvx, lvy = self._steer_avoid_portals(slot_key, fx, fy, dx, dy)
                        lvx, lvy = self._steer_avoid_boss_aoe(slot_key, fx, fy, lvx, lvy, now)
                        llen = math.hypot(lvx, lvy)
                        if llen >= 1.0:
                            lux, luy = lvx / llen, lvy / llen
                            slot.set_move_keys_bg(up=(luy < -0.25), down=(luy > 0.25), left=(lux < -0.25), right=(lux > 0.25))
                            if (
                                want_dodge
                                and best_bdist >= 340.0
                                and (now - self._boss_last_dash_ts.get(slot_key, 0.0)) >= 1.25
                                and self._is_boss_dash_safe(slot_key, fx, fy, lux, luy, bx, by, now)
                            ):
                                self._boss_last_dash_ts[slot_key] = now
                                slot.tap_dash_bg()
                            self._boss_moving[slot_key] = True
                            return True
                    elif best_bdist < 75.0:
                        # Đang đứng quá sát tâm Boss (< 75px) -> lùi nhẹ ra vòng 95..115px để vẫn nhặt đồ tức thì mà không ăn cận chiến!
                        ux_out = dx / max(1.0, best_bdist)
                        uy_out = dy / max(1.0, best_bdist)
                        lvx, lvy = self._steer_avoid_portals(slot_key, fx, fy, -ux_out * 110.0, -uy_out * 110.0)
                        lvx, lvy = self._steer_avoid_boss_aoe(slot_key, fx, fy, lvx, lvy, now)
                        llen = math.hypot(lvx, lvy)
                        if llen >= 1.0:
                            lux, luy = lvx / llen, lvy / llen
                            slot.set_move_keys_bg(up=(luy < -0.25), down=(luy > 0.25), left=(lux < -0.25), right=(lux > 0.25))
                            self._boss_moving[slot_key] = True
                            return True
                    if wband["mode"] == "melee":
                        # Cận chiến & All-in: giữ quỹ đạo chạy vòng tròn 1 chiều mượt ở cự ly 85..115px để không đứt chuỗi 3s Thiên Lý Hành Vân!
                        sdir_nd = self._boss_strafe_dir.get(slot_key, 1)
                        ux_nd = dx / max(1.0, best_bdist)
                        uy_nd = dy / max(1.0, best_bdist)
                        tx_nd = -uy_nd * sdir_nd
                        ty_nd = ux_nd * sdir_nd
                        lvx, lvy = self._steer_avoid_portals(slot_key, fx, fy, tx_nd * 110.0, ty_nd * 110.0)
                        lvx, lvy = self._steer_avoid_boss_aoe(slot_key, fx, fy, lvx, lvy, now)
                        llen = math.hypot(lvx, lvy)
                        if llen >= 1.0:
                            lux, luy = lvx / llen, lvy / llen
                            slot.set_move_keys_bg(up=(luy < -0.25), down=(luy > 0.25), left=(lux < -0.25), right=(lux > 0.25))
                            self._boss_moving[slot_key] = True
                            return True
                    if self._boss_moving.get(slot_key, False):
                        self._boss_moving[slot_key] = False
                        slot.release_all_move_keys()
                    return True

                # =========================================================================
                # PHÂN TÁCH RÕ RÀNG 2 CHẾ ĐỘ ĐÁNH BOSS (v6.18):
                # - CASE 2 (Đánh xa — Quạt/Trượng/Cung/Quyền/Phiên/Châm/Bút):
                #     Gấp đôi khoảng cách tới Boss, ĐỨNG YÊN HẠN CHẾ DI CHUYỂN khi trong vùng [w_min_r .. w_max_r]
                #     (Ưu tiên 1A Tuyệt Sát, 1B Né AoE, Côn Bằng bay/bom vẫn chạy đầy đủ ở trên!).
                # - CASE 1 (Cận chiến — Kiếm/Liêm/Đao/Tay không):
                #     Giữ nguyên 100%, di chuyển lượn vòng liên tục quanh Boss!
                # =========================================================================
                if wband["mode"] == "ranged":
                    repost_map = getattr(self, "_ranged_repost_mode", None)
                    if repost_map is None:
                        repost_map = {}
                        self._ranged_repost_mode = repost_map
                    rmode = repost_map.get(slot_key)
                    # Cập nhật trạng thái có trễ (hysteresis) để lùi/tiến dứt khoát tới w_ideal_r rồi ĐỨNG YÊN, tránh nhấp nhả ở mép!
                    if best_bdist < w_min_r:
                        rmode = "back"
                        repost_map[slot_key] = rmode
                    elif best_bdist > w_max_r:
                        rmode = "approach"
                        repost_map[slot_key] = rmode
                    elif rmode == "back" and best_bdist >= w_ideal_r:
                        rmode = None
                        repost_map.pop(slot_key, None)
                    elif rmode == "approach" and best_bdist <= (w_ideal_r + 20.0):
                        rmode = None
                        repost_map.pop(slot_key, None)

                    if rmode == "back":
                        # Bị Boss áp vào trong vòng cấm (< w_min_r) -> lùi thẳng ra xa tới w_ideal_r rồi dừng!
                        ux_r = dx / max(1.0, best_bdist)
                        uy_r = dy / max(1.0, best_bdist)
                        sdir = self._boss_strafe_dir.get(slot_key, 1)
                        tx_o = -uy_r * sdir
                        ty_o = ux_r * sdir
                        raw_ox = (-ux_r * 1.0 + tx_o * 0.10) * 165.0
                        raw_oy = (-uy_r * 1.0 + ty_o * 0.10) * 165.0
                        # Kiểm tra tường tĩnh KPM2 phía sau lưng khi Kiting Đánh xa -> nếu bị tường chặn thì trượt tiếp tuyến thay vì lùi vào góc kẹt!
                        ch_rk = self._slot_char.get(slot_key)
                        if ch_rk is not None and ch_rk.map_id >= 0:
                            _rk_mid = int(ch_rk.map_id)
                            if self._nav_grid.is_tile_blocked(_rk_mid, int(fx - ux_r * 64.0) // 64, int(fy - uy_r * 64.0) // 64):
                                if self._nav_grid.is_tile_blocked(_rk_mid, int(fx + tx_o * 64.0) // 64, int(fy + ty_o * 64.0) // 64):
                                    sdir = -sdir
                                    self._boss_strafe_dir[slot_key] = sdir
                                    tx_o, ty_o = -tx_o, -ty_o
                                raw_ox, raw_oy = tx_o * 165.0, ty_o * 165.0
                        ovx, ovy = self._steer_avoid_portals(slot_key, fx, fy, raw_ox, raw_oy)
                        ovx, ovy = self._steer_avoid_boss_aoe(slot_key, fx, fy, ovx, ovy, now)
                        olen = math.hypot(ovx, ovy)
                        if olen < 1.0:
                            if self._boss_moving.get(slot_key, False):
                                self._boss_moving[slot_key] = False
                                slot.release_all_move_keys()
                            return True
                        oux, ouy = ovx / olen, ovy / olen
                        slot.set_move_keys_bg(up=(ouy < -0.25), down=(ouy > 0.25), left=(oux < -0.25), right=(oux > 0.25))
                        dash_land_bdist = math.hypot((fx + oux * 192.0) - bx, (fy + ouy * 192.0) - by)
                        if (
                            want_dodge
                            and best_bdist < max(180.0, w_min_r - 130.0)
                            and dash_land_bdist > best_bdist + 60.0
                            and (now - self._boss_last_dash_ts.get(slot_key, 0.0)) >= 0.90
                            and self._is_boss_dash_safe(slot_key, fx, fy, oux, ouy, bx, by, now)
                        ):
                            self._boss_last_dash_ts[slot_key] = now
                            slot.tap_dash_bg()
                        self._boss_moving[slot_key] = True
                        return True

                    if rmode == "approach":
                        # Quá xa Boss (> w_max_r) -> tiến lại nhẹ về điểm lệch 26° trên vành w_ideal_r (KHÔNG đâm thẳng tâm Boss)!
                        ss_map = getattr(self, "_boss_approach_sidestep", None)
                        if ss_map is None:
                            ss_map = {}
                            self._boss_approach_sidestep = ss_map
                        ost = self._boss_orbit_stuck.get(slot_key)
                        if ost is None or math.hypot(fx - ost[0], fy - ost[1]) > 20.0:
                            self._boss_orbit_stuck[slot_key] = (fx, fy, now)
                        elif now - ost[2] >= 0.60:
                            new_dir = -self._boss_strafe_dir.get(slot_key, 1)
                            self._boss_strafe_dir[slot_key] = new_dir
                            ss_map[slot_key] = (now + 0.90, new_dir)
                            self._boss_orbit_stuck[slot_key] = (fx, fy, now)
                        ss_info = ss_map.get(slot_key)
                        if ss_info is not None and now < ss_info[0]:
                            ang = math.atan2(dy, dx) + ss_info[1] * math.radians(75.0)
                            aim_x = math.cos(ang) * max(120.0, best_bdist)
                            aim_y = math.sin(ang) * max(120.0, best_bdist)
                        else:
                            if ss_info is not None:
                                ss_map.pop(slot_key, None)
                            sdir = self._boss_strafe_dir.get(slot_key, 1)
                            ang_t = math.atan2(fy - by, fx - bx) + sdir * 0.45
                            aim_x = (bx + math.cos(ang_t) * w_ideal_r) - fx
                            aim_y = (by + math.sin(ang_t) * w_ideal_r) - fy
                        vx, vy = self._steer_avoid_portals(slot_key, fx, fy, aim_x, aim_y)
                        vx, vy = self._steer_avoid_boss_aoe(slot_key, fx, fy, vx, vy, now)
                        vlen = math.hypot(vx, vy)
                        if vlen < 1.0:
                            if self._boss_moving.get(slot_key, False):
                                self._boss_moving[slot_key] = False
                                slot.release_all_move_keys()
                            return True
                        vux, vuy = vx / vlen, vy / vlen
                        dz = 34.0
                        slot.set_move_keys_bg(up=(vy < -dz), down=(vy > dz), left=(vx < -dz), right=(vx > dz))
                        if (
                            want_dodge
                            and best_bdist >= 1300.0
                            and (ss_info is None or now >= ss_info[0])
                            and (now - self._boss_last_dash_ts.get(slot_key, 0.0)) >= 1.35
                            and self._is_boss_dash_safe(slot_key, fx, fy, vux, vuy, bx, by, now)
                        ):
                            self._boss_last_dash_ts[slot_key] = now
                            slot.tap_dash_bg()
                        self._boss_moving[slot_key] = True
                        return True

                    # Đang đứng trong vùng an toàn [w_min_r .. w_max_r]:
                    # Thiên Lý Hành Vân bản mới đếm 3s chạy liên tục (đứng lại reset) -> BỎ xả Dash dây cung rồi dừng vô ích,
                    # giữ trọn 2-3 stack Dash dự phòng cho né Tuyệt Sát & AoE khẩn cấp!
                    if self._boss_moving.get(slot_key, False):
                        self._boss_moving[slot_key] = False
                        slot.release_all_move_keys()
                    return True

                # --- CASE 1: CẬN CHIẾN & ALL IN (QUỸ ĐẠO TRÒN 1 CHIỀU MƯỢT — TỐI ƯU THIÊN LÝ HÀNH VÂN BẢN MỚI) ---
                if want_dodge and best_bdist <= float(wband["stop_r"]) + 15.0:
                    is_all_in_c1 = str(self._slot_cfg(slot_key).get("boss_style", "ranged") or "ranged") == "all_in"
                    # Chỉ đảo chiều khi thực sự bị kẹt tường/góc (>= 0.45s không dịch chuyển > 18px),
                    # TUYỆT ĐỐI KHÔNG đảo zic-zac mỗi 2.8-4.2s (gây "lắc tại chỗ không tính" với Thiên Lý Hành Vân 3s)!
                    ost = self._boss_orbit_stuck.get(slot_key)
                    if ost is None or math.hypot(fx - ost[0], fy - ost[1]) > 18.0:
                        self._boss_orbit_stuck[slot_key] = (fx, fy, now)
                    elif now - ost[2] >= 0.45:
                        self._boss_strafe_dir[slot_key] = -self._boss_strafe_dir.get(slot_key, 1)
                        self._boss_orbit_stuck[slot_key] = (fx, fy, now)
                    sdir = self._boss_strafe_dir.get(slot_key, 1)
                    ux_r = dx / max(1.0, best_bdist)
                    uy_r = dy / max(1.0, best_bdist)
                    tx_o = -uy_r * sdir
                    ty_o = ux_r * sdir
                    # Kiểm tra trước tường KPM2 phía trước hướng tiếp tuyến -> tự đổi chiều sớm trước khi đụng tường!
                    ch_c1_w = self._slot_char.get(slot_key)
                    if ch_c1_w is not None and ch_c1_w.map_id >= 0:
                        _c1_mid = int(ch_c1_w.map_id)
                        if self._nav_grid.is_tile_blocked(_c1_mid, int(fx + tx_o * 64.0) // 64, int(fy + ty_o * 64.0) // 64):
                            if not self._nav_grid.is_tile_blocked(_c1_mid, int(fx - tx_o * 64.0) // 64, int(fy - ty_o * 64.0) // 64):
                                sdir = -sdir
                                self._boss_strafe_dir[slot_key] = sdir
                                tx_o, ty_o = -tx_o, -ty_o
                    if best_bdist < w_min_r:
                        raw_ox = (tx_o - ux_r * 0.35) * 120.0
                        raw_oy = (ty_o - uy_r * 0.35) * 120.0
                    else:
                        radial_pull = max(-0.35, min(0.45, (best_bdist - w_ideal_r) / 110.0))
                        raw_ox = (tx_o + ux_r * radial_pull) * 120.0
                        raw_oy = (ty_o + uy_r * radial_pull) * 120.0
                    ovx, ovy = self._steer_avoid_portals(slot_key, fx, fy, raw_ox, raw_oy)
                    if not is_all_in_c1:
                        ovx, ovy = self._steer_avoid_boss_aoe(slot_key, fx, fy, ovx, ovy, now)
                    olen = math.hypot(ovx, ovy)
                    if olen < 1.0:
                        # Đứng yên ở điểm an toàn hiện tại thay vì bước vào vùng AoE đang vây xung quanh!
                        if self._boss_moving.get(slot_key, False):
                            self._boss_moving[slot_key] = False
                            slot.release_all_move_keys()
                        return True
                    oux, ouy = ovx / olen, ovy / olen
                    slot.set_move_keys_bg(up=(ouy < -0.25), down=(ouy > 0.25), left=(oux < -0.25), right=(oux > 0.25))
                    # Dash tiếp tuyến thuần 1 chiều (v7.119 — tối ưu Thiên Lý Hành Vân 350px/lần, triệt tiêu đảo chiều > 115° gây "lắc tại chỗ"):
                    # - All in: xả ngay khi chạm 2 stack (>= 1.98) về 1 stack theo đúng hướng tiếp tuyến đang chạy (KHÔNG cắt ngang tâm Boss, KHÔNG đảo ngược 180°)!
                    # - Cận chiến: xả Dash tiếp tuyến khi đủ stack dự phòng & điểm đáp an toàn.
                    if is_all_in_c1:
                        d_chg = self._get_dash_charges(slot_key, now)
                        can_dash_now = (d_chg >= 1.98) and ((now - self._boss_last_dash_ts.get(slot_key, 0.0)) >= 0.58)
                    else:
                        can_dash_now = (
                            self._can_spare_dash_for_dps(slot_key, now, melee=True)
                            and (now - self._boss_last_dash_ts.get(slot_key, 0.0)) >= 0.45
                        )
                    if can_dash_now:
                        ch_c1 = self._slot_char.get(slot_key)
                        mid_c1 = int(ch_c1.map_id) if ch_c1 is not None else -1
                        # Khi gần (< 165px): dash tiếp tuyến thuần 0° (đáp ~238px, giữ nguyên 100% hướng chạy, KHÔNG lật góc!)
                        # Khi hơi xa (>= 165px): cong nhẹ 15° hướng về vòng quỹ đạo (sin=0.25, cos=0.968)
                        sin_a_m = 0.0 if best_bdist < 165.0 else 0.25
                        cos_a_m = math.sqrt(max(0.05, 1.0 - sin_a_m * sin_a_m))
                        # Chỉ ưu tiên hướng TIẾN thuận chiều quay (tx_o, ty_o) và hướng chạy hiện tại (oux, ouy) — tránh đảo 180°!
                        dash_cands = [
                            (tx_o * cos_a_m + ux_r * sin_a_m, ty_o * cos_a_m + uy_r * sin_a_m, False),
                            (oux, ouy, False),
                        ]
                        for cdx_m, cdy_m, flip_dir in dash_cands:
                            clen_m = math.hypot(cdx_m, cdy_m)
                            if clen_m < 0.01:
                                continue
                            cdx_m, cdy_m = cdx_m / clen_m, cdy_m / clen_m
                            lx_m, ly_m = fx + cdx_m * 192.0, fy + cdy_m * 192.0
                            dash_land_bdist = math.hypot(lx_m - bx, ly_m - by)
                            if is_all_in_c1:
                                dash_ok = (
                                    not self._is_point_near_portal(slot_key, lx_m, ly_m, 165.0)
                                    and (mid_c1 <= 0 or self._nav_grid.has_line_of_sight(mid_c1, fx, fy, lx_m, ly_m))
                                )
                                min_ok = 60.0
                                max_ok = float(wband["dash_max_r"]) + 150.0
                            else:
                                dash_ok = self._is_boss_dash_safe(slot_key, fx, fy, cdx_m, cdy_m, bx, by, now)
                                min_ok = max(65.0, float(wband["dash_min_r"]) - 25.0)
                                max_ok = float(wband["dash_max_r"]) + 115.0
                            if min_ok <= dash_land_bdist <= max_ok and dash_ok:
                                if flip_dir:
                                    self._boss_strafe_dir[slot_key] = -sdir
                                slot.set_move_keys_bg(
                                    up=(cdy_m < -0.25),
                                    down=(cdy_m > 0.25),
                                    left=(cdx_m < -0.25),
                                    right=(cdx_m > 0.25),
                                )
                                self._boss_last_dash_ts[slot_key] = now
                                self._dash_pending_check[slot_key] = (now, self._get_dash_charges(slot_key, now))
                                slot.tap_dash_bg()
                                break
                    self._boss_moving[slot_key] = True
                    return True

                if best_bdist > stop_r:
                    is_all_in_ap = str(self._slot_cfg(slot_key).get("boss_style", "ranged") or "ranged") == "all_in"
                    # Nhận diện Boss đang ở vùng không thể đi tới (vd Boss Rùa dưới nước / sau tường KPM2):
                    # Nếu ô của Boss bị tường/nước chặn HOẶC ô cách 52px trước mặt về phía Boss bị chặn -> LẮC LƯ dọc mép bờ thay vì đâm tường!
                    ch_ap = self._slot_char.get(slot_key)
                    mid_ap = int(ch_ap.map_id) if ch_ap is not None else -1
                    ux_ap = dx / max(1.0, best_bdist)
                    uy_ap = dy / max(1.0, best_bdist)
                    boss_unreachable_edge = False
                    if mid_ap > 0 and best_bdist <= 520.0:
                        ahead_blk = self._nav_grid.is_tile_blocked(mid_ap, int(fx + ux_ap * 52.0) // 64, int(fy + uy_ap * 52.0) // 64)
                        boss_blk = self._nav_grid.is_tile_blocked(mid_ap, int(bx) // 64, int(by) // 64)
                        if ahead_blk and (boss_blk or not self._nav_grid.has_line_of_sight(mid_ap, fx, fy, bx, by)):
                            boss_unreachable_edge = True
                    if boss_unreachable_edge:
                        nxt_sw = self._boss_strafe_next.get(slot_key, 0.0)
                        if now >= nxt_sw:
                            self._boss_strafe_dir[slot_key] = -self._boss_strafe_dir.get(slot_key, 1)
                            self._boss_strafe_next[slot_key] = now + random.uniform(2.2, 3.0)
                        sdir_sw = self._boss_strafe_dir.get(slot_key, 1)
                        tx_sw, ty_sw = -uy_ap * sdir_sw, ux_ap * sdir_sw
                        if self._nav_grid.is_tile_blocked(mid_ap, int(fx + tx_sw * 56.0) // 64, int(fy + ty_sw * 56.0) // 64):
                            sdir_sw = -sdir_sw
                            self._boss_strafe_dir[slot_key] = sdir_sw
                            tx_sw, ty_sw = -uy_ap * sdir_sw, ux_ap * sdir_sw
                        svx, svy = self._steer_avoid_portals(slot_key, fx, fy, tx_sw * 120.0, ty_sw * 120.0)
                        if not is_all_in_ap:
                            svx, svy = self._steer_avoid_boss_aoe(slot_key, fx, fy, svx, svy, now)
                        slen = math.hypot(svx, svy)
                        if slen >= 1.0:
                            sux, suy = svx / slen, svy / slen
                            slot.set_move_keys_bg(up=(suy < -0.25), down=(suy > 0.25), left=(sux < -0.25), right=(sux > 0.25))
                            if is_all_in_ap:
                                d_chg_sw = self._get_dash_charges(slot_key, now)
                                if (
                                    d_chg_sw >= 1.98
                                    and (now - self._boss_last_dash_ts.get(slot_key, 0.0)) >= 0.62
                                    and self._nav_grid.has_line_of_sight(mid_ap, fx, fy, fx + sux * 192.0, fy + suy * 192.0)
                                    and not self._is_point_near_portal(slot_key, fx + sux * 192.0, fy + suy * 192.0, 165.0)
                                ):
                                    self._boss_last_dash_ts[slot_key] = now
                                    self._dash_pending_check[slot_key] = (now, d_chg_sw)
                                    slot.tap_dash_bg()
                            self._boss_moving[slot_key] = True
                        return True

                    # Cận chiến chạy quay về Boss: kiểm tra kẹt tường/vật cản (< 20px trong 0.6s) -> lách ±75° trong 0.9s
                    ss_map = getattr(self, "_boss_approach_sidestep", None)
                    if ss_map is None:
                        ss_map = {}
                        self._boss_approach_sidestep = ss_map
                    ost = self._boss_orbit_stuck.get(slot_key)
                    if ost is None or math.hypot(fx - ost[0], fy - ost[1]) > 20.0:
                        self._boss_orbit_stuck[slot_key] = (fx, fy, now)
                    elif now - ost[2] >= 0.60:
                        new_dir = -self._boss_strafe_dir.get(slot_key, 1)
                        self._boss_strafe_dir[slot_key] = new_dir
                        ss_map[slot_key] = (now + 0.90, new_dir)
                        self._boss_orbit_stuck[slot_key] = (fx, fy, now)

                    ss_info = ss_map.get(slot_key)
                    if ss_info is not None and now < ss_info[0]:
                        ang = math.atan2(dy, dx) + ss_info[1] * math.radians(75.0)
                        aim_x = math.cos(ang) * max(120.0, best_bdist)
                        aim_y = math.sin(ang) * max(120.0, best_bdist)
                    else:
                        if ss_info is not None:
                            ss_map.pop(slot_key, None)
                        sdir = self._boss_strafe_dir.get(slot_key, 1)
                        aim_x = dx - dy * 0.22 * sdir
                        aim_y = dy + dx * 0.22 * sdir
                    vx, vy = self._steer_avoid_portals(slot_key, fx, fy, aim_x, aim_y)
                    if not is_all_in_ap:
                        vx, vy = self._steer_avoid_boss_aoe(slot_key, fx, fy, vx, vy, now)
                    vlen = math.hypot(vx, vy)
                    if vlen < 1.0:
                        if self._boss_moving.get(slot_key, False):
                            self._boss_moving[slot_key] = False
                            slot.release_all_move_keys()
                        return True
                    vux, vuy = vx / vlen, vy / vlen
                    dz = 34.0
                    slot.set_move_keys_bg(up=(vy < -dz), down=(vy > dz), left=(vx < -dz), right=(vx > dz))
                    if is_all_in_ap:
                        d_chg_ap = self._get_dash_charges(slot_key, now)
                        if (
                            want_dodge
                            and d_chg_ap >= 1.98
                            and (now - self._boss_last_dash_ts.get(slot_key, 0.0)) >= 0.62
                            and not self._is_point_near_portal(slot_key, fx + vux * 192.0, fy + vuy * 192.0, 165.0)
                        ):
                            self._boss_last_dash_ts[slot_key] = now
                            self._dash_pending_check[slot_key] = (now, d_chg_ap)
                            slot.tap_dash_bg()
                    elif (
                        want_dodge
                        and best_bdist >= 380.0
                        and (ss_info is None or now >= ss_info[0])
                        and (now - self._boss_last_dash_ts.get(slot_key, 0.0)) >= 1.35
                        and self._is_boss_dash_safe(slot_key, fx, fy, vux, vuy, bx, by, now)
                    ):
                        self._boss_last_dash_ts[slot_key] = now
                        slot.tap_dash_bg()
                    self._boss_moving[slot_key] = True
                    return True
                elif best_bdist < 160.0:
                    # Boss áp quá sát -> lùi/lách nhẹ ra xa để giữ khoảng cách an toàn + né cổng đi bộ
                    vx, vy = self._steer_avoid_portals(slot_key, fx, fy, -dx, -dy)
                    dz = 26.0
                    slot.set_move_keys_bg(up=(vy < -dz), down=(vy > dz), left=(vx < -dz), right=(vx > dz))
                    self._boss_moving[slot_key] = True
                    return True
                else:
                    # Đã trong tầm đánh an toàn (160..340px): DI CHUYỂN VÒNG QUANH BOSS LIÊN TỤC + DASH CHỦ ĐỘNG (~1.2–1.3s/lần, chừa 1 stack) như tay lái!
                    sdir = self._boss_strafe_dir.get(slot_key, 1)
                    next_t = self._boss_strafe_next.get(slot_key, 0.0)
                    if next_t == 0.0 or now >= next_t:
                        if next_t > 0.0 and random.random() < 0.55:
                            sdir = -sdir
                        self._boss_strafe_dir[slot_key] = sdir
                        self._boss_strafe_next[slot_key] = now + random.uniform(2.6, 4.5)
                    # Vector tiếp tuyến xoay vòng quanh Boss + giữ nhẹ cự ly lý tưởng (~235px)
                    if best_bdist > 30.0:
                        ux_b, uy_b = dx / best_bdist, dy / best_bdist
                        tx_orb, ty_orb = -uy_b * sdir, ux_b * sdir
                        rad_err = (best_bdist - 235.0) / 160.0
                        ovx = (tx_orb + ux_b * max(-0.45, min(0.45, rad_err))) * 200.0
                        ovy = (ty_orb + uy_b * max(-0.45, min(0.45, rad_err))) * 200.0
                        svx, svy = self._steer_avoid_portals(slot_key, fx, fy, ovx, ovy)
                        slen = max(1.0, math.hypot(svx, svy))
                        sux, suy = svx / slen, svy / slen
                        slot.set_move_keys_bg(
                            up=(suy < -0.25),
                            down=(suy > 0.25),
                            left=(sux < -0.25),
                            right=(sux > 0.25),
                        )
                        # Dash chủ động liên tục (~1.25s/lần, luôn giữ lại 1 stack khi không nguy cấp & kiểm tra an toàn)
                        if (
                            want_dodge
                            and (now - self._boss_last_dash_ts.get(slot_key, 0.0)) >= 1.25
                            and self._is_boss_dash_safe(slot_key, fx, fy, sux, suy, bx, by, now)
                            and not self._is_point_near_portal(slot_key, fx + sux * 192.0, fy + suy * 192.0, 320.0)
                        ):
                            self._boss_last_dash_ts[slot_key] = now
                            slot.tap_dash_bg()
                        self._boss_moving[slot_key] = True
                        return True
        return False
