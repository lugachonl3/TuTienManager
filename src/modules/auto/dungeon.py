"""Bí Cảnh (Dungeon 7-Phase State Machine + KPB2 Room Tour + 4 Mini-Games) mixin for AutoHelperModule (v7.109)."""
from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from decoder.binary import encode_zigzag_varint
from knowledge_engine import load_dungeon_rooms

_POINTS_BAO_PHAM = 500
_EXIT_WAIT_SEC = 600.0  # Đợi đúng 10 phút sau khi mở Rương Cơ Duyên Bảo Phẩm (theo yêu cầu người dùng)
_EXIT_PORTAL_PACKET = bytes.fromhex("15df0100")  # SEND 0x15 df 01 00: bước qua cổng ra (xác nhận từ capture Map 210)


class DungeonMixin:
    def _get_dungeon_rooms_for_map(self, map_id: int) -> List[dict]:
        """Nạp danh sách phòng KPB1/KPB2 (tọa độ tâm px) của map Bí Cảnh từ memory/knowledge/dungeon_rooms.json."""
        cache = getattr(self, "_dg_rooms_cache", None)
        if cache is None:
            base_dir = Path(__file__).resolve().parents[3]
            raw = load_dungeon_rooms(base_dir)
            cache = raw.get("maps") if isinstance(raw, dict) else {}
            if not isinstance(cache, dict):
                cache = {}
            self._dg_rooms_cache: Dict[str, dict] = cache
        rec = cache.get(str(map_id))
        if not isinstance(rec, dict):
            return []
        rooms = rec.get("rooms")
        return rooms if isinstance(rooms, list) else []

    def handle_dungeon_state_7f(self, slot_key: str, dg_7f: dict) -> None:
        """
        Ghi nhận trạng thái Bí cảnh Linh Vực / Khe Nứt từ RECV 0x7F (map_id >= 200):
        - Cơ chế vào trước / vào sau / đội trưởng:
          + Ai vào đầu tiên thì người đó làm (`controller`).
          + Vào sau > 2.0s không tranh làm.
          + Vào cùng lúc (<= 2.0s) thì Đội trưởng cầm quyền dẫn.
        - Đồng bộ điểm Linh Khí chính xác (`linh_khi`), mảng `flags`, và tọa độ sống của Linh Hồ (`fox_xy`).
        """
        mid = int(dg_7f.get("map_id", 0) or 0)
        if mid < 200:
            return
        now = time.monotonic()
        if not hasattr(self, "_slot_dungeon_map"):
            self._slot_dungeon_map: Dict[str, Tuple[int, float]] = {}
        self._slot_dungeon_map[slot_key] = (mid, now)
        st = self._dungeon_state.get(mid)
        if st is None or (now - float(st.get("last_ts", 0.0))) > 120.0:
            st = {
                "controller": slot_key,
                "enter_ts": now,
                "last_ts": now,
                "linh_khi": int(dg_7f.get("linh_khi", 0) or 0),
                "eyes_broken": 0,
                "eyes_total": 3,
                "tier_bao": False,
                "boss_down": False,
                "chest_opened": False,
                "exit_at": 0.0,
                "boss_xy": None,
                "exit_xy": None,
                "fox_xy": None,
                "fox_prev_xy": None,
                "fox_active_until": 0.0,
                "solved_games": set(),
                "claimed_games": set(),
                "pending_mg_chest": None,  # (game_name, cx, cy, expire_ts)
                "visited_rooms": set(),
                "room_skip_until": {},
                "sweep_round": 0,
                "phase": "INIT",
                "last_flags": [],
            }
            self._dungeon_state[mid] = st
        else:
            st["last_ts"] = now
            lk = int(dg_7f.get("linh_khi", 0) or 0)
            if lk > int(st.get("linh_khi", 0)):
                st["linh_khi"] = lk
            if int(st.get("linh_khi", 0)) >= _POINTS_BAO_PHAM:
                st["tier_bao"] = True
            # Nếu Đội trưởng vào cùng lúc (<= 2.0s kể từ người đầu) -> nhường Đội trưởng dẫn
            if (
                slot_key != st["controller"]
                and (now - float(st.get("enter_ts", 0.0))) <= 2.0
                and slot_key in self.get_real_leader_slot_keys()
            ):
                st["controller"] = slot_key

        # Cập nhật tọa độ sống của Linh Hồ (từ đuôi gói RECV 0x7F)
        fox_xy = dg_7f.get("fox_xy")
        if isinstance(fox_xy, (tuple, list)) and len(fox_xy) == 2:
            fxy = (float(fox_xy[0]), float(fox_xy[1]))
            prev_fxy = st.get("fox_xy")
            if prev_fxy is not None and math.hypot(fxy[0] - prev_fxy[0], fxy[1] - prev_fxy[1]) >= 8.0:
                # Linh Hồ đang di chuyển -> bật chế độ bám Linh Hồ Dẫn Lộ!
                if "Linh Hồ Dẫn Lộ" not in st.setdefault("solved_games", set()):
                    st["fox_active_until"] = now + 20.0
            st["fox_prev_xy"] = prev_fxy
            st["fox_xy"] = fxy

        flags = dg_7f.get("flags")
        if isinstance(flags, list) and flags:
            st["last_flags"] = flags

    def handle_dungeon_event(self, slot_key: str, dg_ev: dict) -> None:
        """Cập nhật toàn bộ mốc Bí cảnh từ RECV 0x51 (Trận nhãn, 4 Mini-game, Rương 1/người, Bảo phẩm, Boss ngã, Hòm cuối, Rời cổng)."""
        now = time.monotonic()
        ch = self._slot_char.get(slot_key)
        mid = int(ch.map_id) if (ch is not None and int(ch.map_id) >= 200) else 0
        if mid < 200:
            dm = getattr(self, "_slot_dungeon_map", {}).get(slot_key)
            if dm is not None and (now - dm[1]) < 90.0:
                mid = int(dm[0])
        if mid < 200:
            return
        st = self._dungeon_state.get(mid)
        if st is None:
            return
        kind = str(dg_ev.get("kind") or "")
        pos_now = self._slot_pos.get(slot_key)
        parsed = self._parse_slot_key(slot_key)
        sl = self._get_slot_widget(parsed[0], parsed[1]) if parsed is not None else None
        sname = sl.display_name if sl is not None else slot_key

        if kind == "eye_broken":
            cur_e = int(dg_ev.get("cur", 0) or 0)
            tot_e = int(dg_ev.get("tot", 3) or 3)
            st["eyes_broken"] = max(int(st.get("eyes_broken", 0) or 0) + 1, cur_e)
            if tot_e > 0:
                st["eyes_total"] = tot_e
            self._log_activity(sname, f"🏰 Trận nhãn vỡ ({st['eyes_broken']}/{st['eyes_total']}) · Linh khí: {st.get('linh_khi', 0)}")
        elif kind == "tier_bao":
            st["tier_bao"] = True
            self._log_activity(sname, f"🏰 Đạt Bảo Phẩm ({st.get('linh_khi', 0)} điểm) → Đủ điều kiện mở Rương Cơ Duyên!")
        elif kind == "minigame_solved":
            gname = str(dg_ev.get("game") or "minigame")
            st.setdefault("solved_games", set()).add(gname)
            if gname == "Linh Hồ Dẫn Lộ":
                st["fox_active_until"] = 0.0
            # Nếu chưa nhận rương của mini-game này -> đứng nán lại vị trí hiện tại 4.5s để mở đúng 1 rương
            if gname not in st.setdefault("claimed_games", set()) and pos_now is not None:
                st["pending_mg_chest"] = (gname, float(pos_now[0]), float(pos_now[1]), now + 4.5)
            self._log_activity(sname, f"🧩 Đã giải {gname} → Mở 1 rương cơ quan!")
        elif kind == "minigame_chest_limit":
            # Đã mở đủ 1 rương của mini-game -> dừng ngay, không cố mở rương thứ 2 của đồng đội!
            pmg = st.get("pending_mg_chest")
            if pmg is not None:
                st.setdefault("claimed_games", set()).add(str(pmg[0]))
                st["pending_mg_chest"] = None
        elif kind == "boss_down":
            st["boss_down"] = True
            rb = self._recent_boss_pos.get(slot_key)
            if rb is not None and (rb[1] > 0 or rb[2] > 0):
                st["boss_xy"] = (float(rb[1]), float(rb[2]))
            elif pos_now is not None and st.get("boss_xy") is None:
                st["boss_xy"] = (float(pos_now[0]), float(pos_now[1]))
            pts_ok = bool(st.get("tier_bao", False)) or int(st.get("linh_khi", 0) or 0) >= _POINTS_BAO_PHAM
            if pts_ok:
                self._log_activity(sname, "🏰 Boss Bí Cảnh đã ngã (đủ 500 điểm) → Chạy vào mở Rương Bảo Phẩm!")
            else:
                self._log_activity(
                    sname,
                    f"🏰 Boss đã ngã nhưng mới {st.get('linh_khi', 0)}/500 điểm → KHÓA mở rương, tiếp tục đi farm đủ 500 điểm!",
                )
        elif kind == "final_chest_opened":
            st["chest_opened"] = True
            if float(st.get("exit_at", 0.0)) <= 0.0:
                st["exit_at"] = now + _EXIT_WAIT_SEC
                self._log_activity(
                    sname,
                    f"🏰 Đã mở Hòm Cuối Bí Cảnh ({dg_ev.get('text', '')}) → Đứng chờ 10 phút rồi tự thoát!",
                )
        elif kind == "exited":
            self._dungeon_state.pop(mid, None)

    def _dg_move_to(
        self,
        slot_key: str,
        slot: Any,
        mid: int,
        dg_st: dict,
        fx: float,
        fy: float,
        tx: float,
        ty: float,
        now: float,
        stop_r: float = 55.0,
        allow_dash: bool = True,
        goal_tag: str = "",
        target_eid: int = 0,
        room_idx: int = -1,
    ) -> bool:
        """
        Điều hướng A* chống kẹt tường 100% trong Bí Cảnh:
        - Nếu tới nơi (`dist <= stop_r`): dừng phím di chuyển & trả về False (đã đến).
        - Giám sát tiến độ tới đích: nếu không rút ngắn >= 36px sau 0.65s -> ghi tường vào NavGrid,
          lần 1 lách vuông góc 90° tránh kẹt góc, lần >= 2 bỏ qua mục tiêu / phòng bị chặn để không bao giờ đâm tường!
        """
        dist = math.hypot(tx - fx, ty - fy)
        if dist <= stop_r:
            if self._boss_moving.get(slot_key, False):
                self._boss_moving[slot_key] = False
                slot.release_all_move_keys()
            dg_st["stuck_count"] = 0
            return False

        # Giám sát tiến độ kẹt tường
        goal_key = (goal_tag, int(tx) // 32, int(ty) // 32)
        prog = dg_st.get("goal_progress")
        if prog is None or prog[0] != goal_key or dist < float(prog[1]) - 36.0:
            dg_st["goal_progress"] = (goal_key, dist, now)
            dg_st["stuck_count"] = 0
            dg_st["sidestep_until"] = 0.0
        elif (now - float(prog[2])) >= 0.65:
            scnt = int(dg_st.get("stuck_count", 0)) + 1
            dg_st["stuck_count"] = scnt
            dg_st["goal_progress"] = (goal_key, dist, now)
            last_uv = dg_st.get("last_cmd_uv")
            if last_uv is not None:
                self._nav_grid.record_wall_contact(mid, fx, fy, fx, fy, True, last_uv[0], last_uv[1])
            if scnt == 1 and last_uv is not None:
                # Lách vuông góc 90° trong 0.55s để vượt góc tường / cột
                sign = 1.0 if ((int(now * 10) % 2) == 0) else -1.0
                dg_st["sidestep_uv"] = (-last_uv[1] * sign, last_uv[0] * sign)
                dg_st["sidestep_until"] = now + 0.55
            elif scnt >= 2:
                if target_eid > 0:
                    dg_st.setdefault("mob_blacklist", {})[target_eid] = now + 10.0
                if room_idx >= 0:
                    dg_st.setdefault("room_skip_until", {})[room_idx] = now + 25.0
                if goal_tag == "explore":
                    cell_now = (int(fx) // 512, int(fy) // 512)
                    last_h4 = int(dg_st.get("explore_dir4", 0)) % 4
                    dg_st.setdefault("blocked_edges", {})[(cell_now, last_h4)] = now + 60.0
                    dg_st["explore_goal"] = None
                dg_st["goal_progress"] = None
                dg_st["sidestep_until"] = 0.0
                return True

        # Tính vector bước đi (ưu tiên sidestep nếu đang lách góc, ngược lại A* qua NavGrid)
        if now < float(dg_st.get("sidestep_until", 0.0)) and dg_st.get("sidestep_uv") is not None:
            ux, uy = dg_st["sidestep_uv"]
        else:
            wx, wy = self._nav_step_target(mid, fx, fy, tx, ty, min_dist=48.0)
            vx, vy = wx - fx, wy - fy
            vlen = max(1.0, math.hypot(vx, vy))
            ux, uy = vx / vlen, vy / vlen

        dg_st["last_cmd_uv"] = (ux, uy)
        slot.set_move_keys_bg(up=(uy < -0.25), down=(uy > 0.25), left=(ux < -0.25), right=(ux > 0.25))
        if (
            allow_dash
            and dist > 280.0
            and int(dg_st.get("stuck_count", 0)) == 0
            and now >= float(dg_st.get("sidestep_until", 0.0))
            and self._desync_dash_ready(slot_key, mid, 1.35)
        ):
            self._desync_mark_dashed(slot_key, mid, 1.35)
            self._boss_last_dash_ts[slot_key] = now
            slot.tap_dash_bg()
        self._boss_moving[slot_key] = True
        return True

    def _tick_dungeon_slot(self, slot_key: str, slot: Any, fx: float, fy: float, now: float) -> bool:
        """
        Máy trạng thái Bí Cảnh 7 Pha chuẩn thứ tự (v7.109):
        - Pha 7: Đã mở Hòm Cuối -> chờ đủ 10 phút (600s) -> tự rời cổng (`SEND 0x15 df 01 00` + `0x1E`).
        - Pha 6: Boss đã ngã + ĐỦ 500 điểm (`linh_khi >= 500` hoặc `tier_bao`) -> chạy mở Rương Bảo Phẩm.
                 (KHÓA CỨNG: nếu Boss ngã trước khi đủ 500 điểm -> CẤM mở rương, tránh xa `boss_xy` cho tới khi đủ 500!)
        - Pha 1: Nhặt đồ rơi từ Trận Nhãn / Rương / Tinh Anh trong tầm gần (`<= 480px`).
        - Pha 2: Mini-game đang hoạt động (bám tọa độ sống `Linh Hồ Dẫn Lộ`, hoặc mở đúng 1 rương khi vừa giải xong 1 trong 4 trò).
        - Pha 3: Dọn phòng theo thứ tự ưu tiên: Quái Tinh Anh -> Quái thủ Trận Nhãn / quái thường (KHÔNG đâm đầu đánh Boss trước khi đủ 500 điểm).
        - Pha 4: Đủ 500 điểm & Boss chưa ngã -> chạy thẳng tới Boss hạ gục.
        - Pha 5: Quét lần lượt các phòng theo bản đồ KPB1/KPB2 (mở Trận Nhãn, Rương Tinh Phẩm, Mini-game, Tinh Anh).
                 Nếu quét hết vòng mà chưa đủ 500 điểm -> tự reset chạy thêm 1 vòng giết quái!
                 Fallback: 4-Hướng Tremaux nếu map chưa có KPB2.
        """
        ch_dg = self._slot_char.get(slot_key)
        mid_dg = int(ch_dg.map_id) if (ch_dg is not None and int(ch_dg.map_id) >= 200) else 0
        if mid_dg < 200:
            dm_rec = getattr(self, "_slot_dungeon_map", {}).get(slot_key)
            if dm_rec is not None and (now - dm_rec[1]) < 90.0:
                mid_dg = int(dm_rec[0])
        if mid_dg < 200:
            return False

        dg_st = self._dungeon_state.get(mid_dg)
        if dg_st is None or dg_st.get("controller") != slot_key:
            return False

        dg_st["last_ts"] = now
        self._event_active_slots.add(slot_key)
        self._nav_grid.record_walk(mid_dg, fx, fy)

        # Cập nhật ô khám phá (cho fallback Tremaux) & đánh dấu phòng KPB2 đã đi qua
        cell_now = (int(fx) // 512, int(fy) // 512)
        v_cells: Dict[Tuple[int, int], float] = dg_st.setdefault("visited_cells", {})
        v_cnts: Dict[Tuple[int, int], int] = dg_st.setdefault("visited_counts", {})
        if dg_st.get("last_cell") != cell_now:
            dg_st["last_cell"] = cell_now
            v_cnts[cell_now] = int(v_cnts.get(cell_now, 0)) + 1
        v_cells[cell_now] = now
        blk_edges: Dict[Tuple[Tuple[int, int], int], float] = dg_st.setdefault("blocked_edges", {})
        mob_bl: Dict[int, float] = dg_st.setdefault("mob_blacklist", {})

        rooms = self._get_dungeon_rooms_for_map(mid_dg)
        visited_rooms: Set[int] = dg_st.setdefault("visited_rooms", set())
        room_skip_until: Dict[int, float] = dg_st.setdefault("room_skip_until", {})
        for r_idx, rm in enumerate(rooms):
            if r_idx in visited_rooms:
                continue
            rcx, rcy = float(rm["cx"]), float(rm["cy"])
            if math.hypot(rcx - fx, rcy - fy) <= 280.0:
                visited_rooms.add(r_idx)

        # ======================================================================
        # PHA 7: ĐÃ MỞ HÒM CUỐI BẢO PHẨM -> ĐỢI ĐỦ 10 PHÚT RỒI TỰ THOÁT BÍ CẢNH
        # ======================================================================
        if dg_st.get("chest_opened"):
            dg_st["phase"] = "EXIT_WAIT"
            exit_at = float(dg_st.get("exit_at", 0.0))
            if self._boss_moving.get(slot_key, False):
                self._boss_moving[slot_key] = False
                slot.release_all_move_keys()
            if exit_at > 0.0 and now >= exit_at:
                dg_st["exit_at"] = now + 20.0
                slot.send_ws_bytes(_EXIT_PORTAL_PACKET)
                slot.send_ws_bytes(b"\x1e")
                self._log_activity(slot.display_name, "🏰 Đã chờ đủ 10 phút sau Hòm Cuối → Tự thoát Bí Cảnh!")
            return True

        # Bật Auto-Combat khi đang làm Bí Cảnh
        self._yield_farm_to_activity(slot_key, slot, now, stop_gc=False)

        # Kiểm tra điều kiện 500 điểm (Bảo Phẩm)
        linh_khi = int(dg_st.get("linh_khi", 0) or 0)
        points_ready_500 = bool(dg_st.get("tier_bao", False)) or linh_khi >= _POINTS_BAO_PHAM

        # Quét quái sống quanh nhân vật (phân loại: Boss / Tinh Anh / Quái thường)
        mobs_dg_entry = self._slot_nearby_mobs.get(slot_key)
        mobs_dg = mobs_dg_entry[1] if (mobs_dg_entry is not None and (now - mobs_dg_entry[0]) < 5.0) else []
        alive_dg = [
            m
            for m in mobs_dg
            if int(m.get("hp", 0) or 0) > 0
            and (float(m.get("x", 0)) > 0 or float(m.get("y", 0)) > 0)
            and now >= mob_bl.get(int(m.get("eid", 0) or 0), 0.0)
        ]
        boss_mobs_dg = [
            m for m in alive_dg if int(m.get("eid", 0) or 0) >= 900000 or int(m.get("hp", 0) or 0) >= 200000
        ]
        normal_mobs_dg = [m for m in alive_dg if m not in boss_mobs_dg]
        elite_mobs_dg = [m for m in normal_mobs_dg if "tinh anh" in str(m.get("name") or "").lower()]

        if boss_mobs_dg:
            bm0 = boss_mobs_dg[0]
            dg_st["boss_xy"] = (float(bm0["x"]), float(bm0["y"]))

        # ======================================================================
        # PHA 6: BOSS ĐÃ NGÃ + ĐỦ 500 ĐIỂM -> CHẠY VÀO MỞ RƯƠNG BẢO PHẨM
        # (Nếu Boss đã ngã nhưng CHƯA đủ 500 điểm -> KHÓA CỨNG, KHÔNG MỞ!)
        # ======================================================================
        if dg_st.get("boss_down") and points_ready_500 and dg_st.get("boss_xy"):
            dg_st["phase"] = "OPEN_FINAL_CHEST"
            bcx, bcy = float(dg_st["boss_xy"][0]), float(dg_st["boss_xy"][1])
            self._dg_move_to(
                slot_key, slot, mid_dg, dg_st, fx, fy, bcx, bcy, now, stop_r=38.0, goal_tag="final_chest"
            )
            return True

        # ======================================================================
        # PHA 1: NHẶT ĐỒ TỪ TRẬN NHÃN / RƯƠNG / QUÁI RƠI TRONG TẦM GẦN (<= 480px)
        # ======================================================================
        drops_tbl = self._active_drops.get(slot_key)
        if drops_tbl:
            near_drops = [
                d
                for d in drops_tbl.values()
                if (now - float(d.get("ts", 0.0))) < 25.0
                and math.hypot(float(d.get("x", 0.0)) - fx, float(d.get("y", 0.0)) - fy) <= 480.0
            ]
            # Nếu Boss đã ngã nhưng chưa đủ 500 điểm -> tránh nhặt món nằm ngay trên Rương Cơ Duyên (< 160px quanh boss_xy)
            if dg_st.get("boss_down") and not points_ready_500 and dg_st.get("boss_xy"):
                bcx_g, bcy_g = float(dg_st["boss_xy"][0]), float(dg_st["boss_xy"][1])
                near_drops = [
                    d for d in near_drops if math.hypot(float(d.get("x", 0.0)) - bcx_g, float(d.get("y", 0.0)) - bcy_g) > 160.0
                ]
            if near_drops:
                dg_st["phase"] = "LOOT_DROPS"
                d0 = min(near_drops, key=lambda d: math.hypot(float(d["x"]) - fx, float(d["y"]) - fy))
                dx0, dy0 = float(d0["x"]), float(d0["y"])
                did0 = int(d0["drop_id"])
                if math.hypot(dx0 - fx, dy0 - fy) <= 145.0:
                    last_pk = dg_st.setdefault("drop_pick_ts", {}).get(did0, 0.0)
                    if (now - last_pk) >= 0.25:
                        dg_st["drop_pick_ts"][did0] = now
                        slot.send_ws_bytes(b"\x0c" + encode_zigzag_varint(did0) + b"\x00")
                else:
                    self._dg_move_to(
                        slot_key, slot, mid_dg, dg_st, fx, fy, dx0, dy0, now, stop_r=120.0, allow_dash=False, goal_tag="loot"
                    )
                return True

        # ======================================================================
        # PHA 2: 4 MINI-GAME (LINH HỒ DẪN LỘ LIVE + MỞ ĐÚNG 1 RƯƠNG KHI GIẢI XONG)
        # ======================================================================
        # 2a) Đang có rương mini-game vừa hiện ra -> đứng gần mở đúng 1 rương rồi đi luôn
        pmg = dg_st.get("pending_mg_chest")
        if pmg is not None:
            gname, gcx, gcy, gexp = pmg
            if now >= float(gexp) or gname in dg_st.setdefault("claimed_games", set()):
                dg_st.setdefault("claimed_games", set()).add(str(gname))
                dg_st["pending_mg_chest"] = None
            else:
                dg_st["phase"] = f"MG_CHEST:{gname}"
                self._dg_move_to(
                    slot_key, slot, mid_dg, dg_st, fx, fy, float(gcx), float(gcy), now, stop_r=45.0, allow_dash=False, goal_tag="mg_chest"
                )
                return True

        # 2b) Linh Hồ Dẫn Lộ đang di chuyển (tọa độ sống đọc trực tiếp từ RECV 0x7F!)
        fox_xy = dg_st.get("fox_xy")
        if (
            fox_xy is not None
            and now < float(dg_st.get("fox_active_until", 0.0))
            and "Linh Hồ Dẫn Lộ" not in dg_st.setdefault("solved_games", set())
        ):
            dg_st["phase"] = "MG_LINH_HO"
            self._dg_move_to(
                slot_key,
                slot,
                mid_dg,
                dg_st,
                fx,
                fy,
                float(fox_xy[0]),
                float(fox_xy[1]),
                now,
                stop_r=55.0,
                allow_dash=False,
                goal_tag="linh_ho",
            )
            return True

        # ======================================================================
        # PHA 3: DỌN QUÁI TRONG PHÒNG (ƯU TIÊN TINH ANH -> QUÁI THỦ TRẬN NHÃN / QUÁI THƯỜNG)
        # ======================================================================
        # Nếu đủ 500 điểm & thấy Boss ngay trước mặt -> chuyển sang Pha 4 hạ Boss luôn!
        if points_ready_500 and not dg_st.get("boss_down") and boss_mobs_dg:
            dg_st["phase"] = "KILL_BOSS"
            bm = min(boss_mobs_dg, key=lambda m: math.hypot(float(m["x"]) - fx, float(m["y"]) - fy))
            self._dg_move_to(
                slot_key,
                slot,
                mid_dg,
                dg_st,
                fx,
                fy,
                float(bm["x"]),
                float(bm["y"]),
                now,
                stop_r=150.0,
                goal_tag="boss",
                target_eid=int(bm.get("eid", 0) or 0),
            )
            return True

        # Lọc quái thường (nếu Boss đã ngã mà chưa đủ 500 điểm thì tránh quái sát tâm Rương Cơ Duyên < 220px)
        safe_elites = elite_mobs_dg
        safe_normals = normal_mobs_dg
        if dg_st.get("boss_down") and not points_ready_500 and dg_st.get("boss_xy"):
            bcx_g, bcy_g = float(dg_st["boss_xy"][0]), float(dg_st["boss_xy"][1])
            safe_elites = [m for m in safe_elites if math.hypot(float(m["x"]) - bcx_g, float(m["y"]) - bcy_g) > 220.0]
            safe_normals = [m for m in safe_normals if math.hypot(float(m["x"]) - bcx_g, float(m["y"]) - bcy_g) > 220.0]

        if safe_elites:
            dg_st["phase"] = "KILL_ELITE"
            em = min(safe_elites, key=lambda m: math.hypot(float(m["x"]) - fx, float(m["y"]) - fy))
            self._dg_move_to(
                slot_key,
                slot,
                mid_dg,
                dg_st,
                fx,
                fy,
                float(em["x"]),
                float(em["y"]),
                now,
                stop_r=145.0,
                goal_tag="elite",
                target_eid=int(em.get("eid", 0) or 0),
            )
            return True

        if safe_normals:
            dg_st["phase"] = "KILL_MOBS"
            nm = min(safe_normals, key=lambda m: math.hypot(float(m["x"]) - fx, float(m["y"]) - fy))
            self._dg_move_to(
                slot_key,
                slot,
                mid_dg,
                dg_st,
                fx,
                fy,
                float(nm["x"]),
                float(nm["y"]),
                now,
                stop_r=145.0,
                goal_tag="mob",
                target_eid=int(nm.get("eid", 0) or 0),
            )
            return True

        # ======================================================================
        # PHA 4: ĐỦ 500 ĐIỂM & BIẾT VỊ TRÍ BOSS -> QUAY VỀ ĐẤU TRƯỜNG HẠ BOSS
        # ======================================================================
        if points_ready_500 and not dg_st.get("boss_down") and dg_st.get("boss_xy"):
            dg_st["phase"] = "GO_TO_BOSS"
            bx, by = float(dg_st["boss_xy"][0]), float(dg_st["boss_xy"][1])
            self._dg_move_to(slot_key, slot, mid_dg, dg_st, fx, fy, bx, by, now, stop_r=155.0, goal_tag="to_boss")
            return True

        # ======================================================================
        # PHA 5: ĐI QUÉT TỪNG PHÒNG THEO BẢN ĐỒ KPB1/KPB2 (CHỐNG KẸT TƯỜNG & MÙ ĐƯỜNG)
        # (Mở hết Trận Nhãn -> Rương Tinh Phẩm -> Mini-game -> Farm thêm vòng nếu < 500đ)
        # ======================================================================
        if rooms:
            dg_st["phase"] = "ROOM_TOUR"
            cands = []
            for r_idx, rm in enumerate(rooms):
                if r_idx in visited_rooms or now < room_skip_until.get(r_idx, 0.0):
                    continue
                rcx, rcy = float(rm["cx"]), float(rm["cy"])
                # Khóa cứng không bước vào phòng Rương Cơ Duyên nếu Boss đã ngã mà chưa đủ 500 điểm!
                if dg_st.get("boss_down") and not points_ready_500 and dg_st.get("boss_xy"):
                    if math.hypot(rcx - float(dg_st["boss_xy"][0]), rcy - float(dg_st["boss_xy"][1])) <= 280.0:
                        continue
                cands.append((math.hypot(rcx - fx, rcy - fy), r_idx, rcx, rcy))
            if not cands and not points_ready_500:
                # Đã đi hết 1 vòng toàn bộ phòng mà chưa đủ 500 điểm -> reset chạy thêm 1 vòng giết quái!
                visited_rooms.clear()
                room_skip_until.clear()
                dg_st["sweep_round"] = int(dg_st.get("sweep_round", 0)) + 1
                for r_idx, rm in enumerate(rooms):
                    rcx, rcy = float(rm["cx"]), float(rm["cy"])
                    if dg_st.get("boss_down") and dg_st.get("boss_xy"):
                        if math.hypot(rcx - float(dg_st["boss_xy"][0]), rcy - float(dg_st["boss_xy"][1])) <= 280.0:
                            continue
                    cands.append((math.hypot(rcx - fx, rcy - fy), r_idx, rcx, rcy))
            if cands:
                cands.sort(key=lambda x: x[0])
                _, next_ridx, nrx, nry = cands[0]
                self._dg_move_to(
                    slot_key,
                    slot,
                    mid_dg,
                    dg_st,
                    fx,
                    fy,
                    nrx,
                    nry,
                    now,
                    stop_r=140.0,
                    goal_tag=f"room_{next_ridx}",
                    room_idx=next_ridx,
                )
                return True

        # FALLBACK (nếu gặp map Bí Cảnh mới chưa có trong dungeon_rooms.json): 4-Hướng Tremaux Explorer
        dg_st["phase"] = "EXPLORE_TREMAUX"
        _dg_dirs4 = ((1, 0), (0, 1), (-1, 0), (0, -1))
        cur_dir4 = int(dg_st.get("explore_dir4", 0)) % 4
        exp_goal = dg_st.get("explore_goal")
        if exp_goal is not None and math.hypot(exp_goal[0] - fx, exp_goal[1] - fy) <= 115.0:
            exp_goal = None
            dg_st["explore_goal"] = None
            dg_st["goal_progress"] = None
        if exp_goal is None:
            best_cand = None
            for prio_i, off4 in enumerate((0, 1, 3, 2)):
                di = (cur_dir4 + off4) % 4
                if now < blk_edges.get((cell_now, di), 0.0):
                    continue
                ddx, ddy = _dg_dirs4[di]
                nc = (cell_now[0] + ddx, cell_now[1] + ddy)
                if nc[0] < 1 or nc[1] < 1:
                    continue
                vcnt = int(v_cnts.get(nc, 0))
                vts = float(v_cells.get(nc, 0.0))
                rev_pen = 5000.0 if off4 == 2 else (prio_i * 1.5)
                score = (vcnt * 100.0) + (0.0 if vcnt == 0 else (vts * 1e-6)) + rev_pen
                if best_cand is None or score < best_cand[0]:
                    best_cand = (score, di, nc)
            if best_cand is not None:
                _, chosen_di, _ = best_cand
            else:
                for di_c in range(4):
                    blk_edges.pop((cell_now, di_c), None)
                chosen_di = (cur_dir4 + 2) % 4
            dg_st["explore_dir4"] = chosen_di
            ddx, ddy = _dg_dirs4[chosen_di]
            exp_goal = (fx + ddx * 520.0, fy + ddy * 520.0)
            dg_st["explore_goal"] = exp_goal
        self._dg_move_to(
            slot_key, slot, mid_dg, dg_st, fx, fy, float(exp_goal[0]), float(exp_goal[1]), now, stop_r=95.0, goal_tag="explore"
        )
        return True
