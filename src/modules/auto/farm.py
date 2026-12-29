"""Farm Quái, Chạy Bãi, Auto Vẽ KPM2 & Nhặt Đồ mixin for AutoHelperModule (Giai Đoạn 3C)."""
from __future__ import annotations
from diag_logger import diag_log, log_suppressed

import json
import math
import os
import random
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QPushButton

from boss_catalog import MAP_ID_TO_NAME
from packet_decoder import _ITEM_ID_TO_NAME, encode_zigzag_varint


class FarmMixin:
    def _load_farm_routes(self) -> Dict[str, Dict[str, dict]]:
        from storage import safe_load_json
        data = safe_load_json(self._routes_path, default={}, tag="farm.routes")
        return data if isinstance(data, dict) else {}

    def _save_farm_routes(self) -> None:
        from storage import atomic_save_json
        atomic_save_json(self._routes_path, self._farm_routes, tag="farm.routes")


    def _route_char_key(self, slot_key: str) -> str:
        """Lấy khóa định danh nhân vật để lưu tuyến riêng (ưu tiên tên nhân vật để đổi tab không mất tuyến)."""
        parsed = self._parse_slot_key(slot_key)
        if parsed is not None:
            sl = self._get_slot_widget(parsed[0], parsed[1])
            if sl is not None:
                nm = (sl.display_name or "").strip()
                if nm and not nm.startswith("Nhóm "):
                    return nm
        ch = self._slot_char.get(slot_key)
        if ch is not None and (ch.name or "").strip():
            return ch.name.strip()
        return slot_key


    def _get_route_for_slot_map(self, slot_key: str, map_id: int) -> Optional[dict]:
        if map_id < 0:
            return None
        ck = self._route_char_key(slot_key)
        by_map = self._farm_routes.get(ck)
        if not isinstance(by_map, dict):
            return None
        rt = by_map.get(str(map_id))
        return rt if isinstance(rt, dict) else None


    def _refresh_route_char_combo(self) -> None:
        if not hasattr(self, "cmb_route_char"):
            return
        prev_sk = self.cmb_route_char.currentData()
        self.cmb_route_char.blockSignals(True)
        try:
            self.cmb_route_char.clear()
            groups = self.context.get_groups()
            for g_idx, g in enumerate(groups):
                for s_idx, sl in enumerate(g.slots):
                    sk = f"G{g_idx + 1}S{s_idx + 1}"
                    nm = (sl.display_name or "").strip() or sk
                    self.cmb_route_char.addItem(f"{sk} · {nm}", sk)
            idx = self.cmb_route_char.findData(prev_sk)
            if idx >= 0:
                self.cmb_route_char.setCurrentIndex(idx)
            elif self.cmb_route_char.count() > 0:
                self.cmb_route_char.setCurrentIndex(0)
        finally:
            self.cmb_route_char.blockSignals(False)
        self._refresh_route_copy_dst_combo()
        self._refresh_route_map_combo()


    def _on_route_char_changed(self) -> None:
        self._refresh_route_copy_dst_combo()
        self._refresh_route_map_combo()


    def _refresh_route_copy_dst_combo(self) -> None:
        if not hasattr(self, "cmb_route_copy_dst"):
            return
        src_sk = str(self.cmb_route_char.currentData() or "")
        prev_dst = self.cmb_route_copy_dst.currentData()
        self.cmb_route_copy_dst.blockSignals(True)
        try:
            self.cmb_route_copy_dst.clear()
            groups = self.context.get_groups()
            other_cnt = 0
            for g_idx, g in enumerate(groups):
                for s_idx, sl in enumerate(g.slots):
                    sk = f"G{g_idx + 1}S{s_idx + 1}"
                    if sk == src_sk:
                        continue
                    nm = (sl.display_name or "").strip() or sk
                    self.cmb_route_copy_dst.addItem(f"{sk} · {nm}", sk)
                    other_cnt += 1
            if other_cnt >= 2:
                self.cmb_route_copy_dst.addItem("👥 Tất cả nhân vật khác", "__ALL__")
            idx = self.cmb_route_copy_dst.findData(prev_dst)
            if idx >= 0:
                self.cmb_route_copy_dst.setCurrentIndex(idx)
            elif self.cmb_route_copy_dst.count() > 0:
                self.cmb_route_copy_dst.setCurrentIndex(0)
        finally:
            self.cmb_route_copy_dst.blockSignals(False)


    def _on_route_copy_to_char(self) -> None:
        """Sao chép lộ tuyến của 1 map đang chọn từ nhân vật nguồn sang nhân vật đích (hoặc tất cả nhân vật khác)."""
        src_sk = str(self.cmb_route_char.currentData() or "")
        dst_val = str(self.cmb_route_copy_dst.currentData() or "")
        mk = str(self.cmb_route_map.currentData() or "")
        if not src_sk or not dst_val or not mk:
            return
        src_ck = self._route_char_key(src_sk)
        src_rt = self._farm_routes.get(src_ck, {}).get(mk)
        if not isinstance(src_rt, dict) or not src_rt.get("points"):
            self._log_activity(src_ck, "⚠ Map đang chọn chưa có điểm nào để sao chép!")
            return

        if dst_val == "__ALL__":
            targets: List[str] = []
            for i in range(self.cmb_route_copy_dst.count()):
                v = str(self.cmb_route_copy_dst.itemData(i) or "")
                if v and v != "__ALL__" and v != src_sk:
                    targets.append(v)
        else:
            targets = [dst_val]

        copied_names: List[str] = []
        m_nm = str(src_rt.get("map_name") or mk)
        pts_cnt = len(src_rt.get("points", []))
        for t_sk in targets:
            t_ck = self._route_char_key(t_sk)
            if t_ck == src_ck:
                continue
            self._farm_routes.setdefault(t_ck, {})[mk] = {
                "map_name": m_nm,
                "fly_by": bool(src_rt.get("fly_by", False)),
                "leave_mobs": int(src_rt.get("leave_mobs", -1 if src_rt.get("fly_by", True) else 2)),
                "max_wait_sec": int(src_rt.get("max_wait_sec", 12)),
                "route_ver": int(src_rt.get("route_ver", 2)),
                "ping_pong": bool(src_rt.get("ping_pong", False)),
                "points": [{"x": int(p.get("x", 0)), "y": int(p.get("y", 0))} for p in src_rt.get("points", [])],
            }
            self._route_state.pop(t_sk, None)
            self._route_no_map_log_ts.pop(t_sk, None)
            copied_names.append(t_ck)

        if copied_names:
            self._save_farm_routes()
            self._log_activity(
                src_ck,
                f"📋 Đã chép tuyến '{m_nm}' ({pts_cnt} điểm) từ {src_ck} → {', '.join(copied_names)}!",
            )


    def _refresh_route_map_combo(self, select_map_key: Optional[str] = None) -> None:
        if not hasattr(self, "cmb_route_map"):
            return
        sk = str(self.cmb_route_char.currentData() or "")
        ck = self._route_char_key(sk) if sk else ""
        prev_mk = select_map_key if select_map_key is not None else self.cmb_route_map.currentData()
        self.cmb_route_map.blockSignals(True)
        try:
            self.cmb_route_map.clear()
            by_map = self._farm_routes.get(ck, {}) if ck else {}
            seen_keys: Set[str] = set()
            # Ưu tiên hiển thị map nhân vật đang đứng đầu tiên
            ch = self._slot_char.get(sk)
            if ch is not None and ch.map_id >= 0:
                mk_live = str(ch.map_id)
                m_nm = (ch.map_name or "").strip() or MAP_ID_TO_NAME.get(ch.map_id, f"Map #{ch.map_id}")
                pts_n = len(by_map.get(mk_live, {}).get("points", [])) if isinstance(by_map.get(mk_live), dict) else 0
                self.cmb_route_map.addItem(f"★ {m_nm} (#{ch.map_id}) · {pts_n} điểm", mk_live)
                seen_keys.add(mk_live)
            if isinstance(by_map, dict):
                for mk, rt in by_map.items():
                    if mk in seen_keys or not isinstance(rt, dict):
                        continue
                    m_nm = str(rt.get("map_name") or MAP_ID_TO_NAME.get(int(mk), f"Map #{mk}")) if mk.isdigit() else str(rt.get("map_name") or mk)
                    pts_n = len(rt.get("points", []))
                    self.cmb_route_map.addItem(f"{m_nm} (#{mk}) · {pts_n} điểm", mk)
                    seen_keys.add(mk)
            if self.cmb_route_map.count() == 0:
                self.cmb_route_map.addItem("(Chưa có map / chưa vào game)", "")
            idx = self.cmb_route_map.findData(prev_mk)
            if idx >= 0:
                self.cmb_route_map.setCurrentIndex(idx)
            elif self.cmb_route_map.count() > 0:
                self.cmb_route_map.setCurrentIndex(0)
        finally:
            self.cmb_route_map.blockSignals(False)
        self._render_route_points()


    def _render_route_points(self) -> None:
        if not hasattr(self, "route_points_list"):
            return
        sk = str(self.cmb_route_char.currentData() or "")
        ck = self._route_char_key(sk) if sk else ""
        mk = str(self.cmb_route_map.currentData() or "")
        rt = self._farm_routes.get(ck, {}).get(mk) if (ck and mk) else None
        self.route_points_list.clear()
        pts = rt.get("points", []) if isinstance(rt, dict) else []
        for i, pt in enumerate(pts):
            lbl = chr(65 + i) if i < 26 else f"P{i + 1}"
            self.route_points_list.addItem(f"Điểm {lbl}:  ({int(pt.get('x', 0))}, {int(pt.get('y', 0))})")
        if not pts:
            self.route_points_list.addItem("(Chưa có điểm — đứng tại bãi rồi bấm '📍 Lưu vị trí')")
        # Đồng bộ tùy chọn Rời bãi, Thời gian chờ & Đảo chiều của sơ đồ map đang chọn
        self.cmb_route_leave.blockSignals(True)
        self.spn_route_max_wait.blockSignals(True)
        self.chk_route_pingpong.blockSignals(True)
        try:
            if isinstance(rt, dict):
                lv = int(rt.get("leave_mobs", -1 if rt.get("fly_by", True) else 2))
                if int(rt.get("route_ver", 1)) < 2 and bool(rt.get("fly_by", False)):
                    lv = -1
                mw = int(rt.get("max_wait_sec", 12))
                pp = bool(rt.get("ping_pong", False))
            else:
                lv, mw, pp = -1, 12, False
            lidx = self.cmb_route_leave.findData(lv)
            self.cmb_route_leave.setCurrentIndex(lidx if lidx >= 0 else 0)
            self.spn_route_max_wait.setValue(max(5, min(30, mw)))
            self.spn_route_max_wait.setEnabled(lv >= 0)
            self.chk_route_pingpong.setChecked(pp)
        finally:
            self.cmb_route_leave.blockSignals(False)
            self.spn_route_max_wait.blockSignals(False)
            self.chk_route_pingpong.blockSignals(False)


    def _on_route_toggle_record(self) -> None:
        """Bật/tắt chế độ 🔴 Ghi tuyến 1 vòng mẫu (tự động lấy điểm mỗi ~320px từ bước chạy tay của bạn)."""
        if self._route_recording is not None:
            rec = self._route_recording
            self._route_recording = None
            self.btn_route_rec.setText("🔴 Ghi tuyến")
            self.btn_route_rec.setStyleSheet("background-color: #9e2a2b; color: white; font-weight: bold; font-size: 10px; padding: 3px 5px;")
            pts = rec.get("points") or []
            # Tự cắt bỏ phần đuôi chạy lố qua điểm A (P00) để vòng khép kín 100% không quay đầu 180°!
            if len(pts) >= 6:
                p0x, p0y = float(pts[0]["x"]), float(pts[0]["y"])
                close_i = min(
                    range(4, len(pts)),
                    key=lambda k: math.hypot(float(pts[k]["x"]) - p0x, float(pts[k]["y"]) - p0y),
                )
                if math.hypot(float(pts[close_i]["x"]) - p0x, float(pts[close_i]["y"]) - p0y) <= 420.0:
                    pts = pts[: close_i + 1]
                    if len(pts) >= 5 and math.hypot(float(pts[-1]["x"]) - p0x, float(pts[-1]["y"]) - p0y) < 180.0:
                        pts = pts[:-1]
            if len(pts) >= 2:
                ck = rec["char_key"]
                mk = str(rec["map_id"])
                m_nm = rec["map_name"]
                self._farm_routes.setdefault(ck, {})[mk] = {
                    "map_name": m_nm,
                    "fly_by": True,
                    "leave_mobs": -1,
                    "max_wait_sec": int(self.spn_route_max_wait.value()),
                    "route_ver": 2,
                    "ping_pong": bool(self.chk_route_pingpong.isChecked()),
                    "points": pts,
                }
                self._save_farm_routes()
                self._route_state.pop(rec["slot_key"], None)
                self._refresh_route_map_combo(select_map_key=mk)
                self._log_activity(ck, f"⏹ Đã lưu tuyến ghi tự động '{m_nm}' ({len(pts)} điểm · Lướt liên tục)!")
            else:
                self._log_activity(rec.get("char_key", ""), "⚠ Ghi tuyến đã dừng (cần chạy tạo ít nhất 2 điểm).")
            return

        sk = str(self.cmb_route_char.currentData() or "")
        ch = self._slot_char.get(sk) if sk else None
        pos = self._slot_pos.get(sk) if sk else None
        if not sk or ch is None or ch.map_id < 0 or pos is None or (pos[0] == 0 and pos[1] == 0):
            self._log_activity(sk or "Auto", "⚠ Nhân vật chưa vào game hoặc chưa có tọa độ để Ghi tuyến!")
            return
        ck = self._route_char_key(sk)
        m_nm = (ch.map_name or "").strip() or MAP_ID_TO_NAME.get(ch.map_id, f"Map #{ch.map_id}")
        px, py = int(round(pos[0])), int(round(pos[1]))
        self._route_recording = {
            "slot_key": sk,
            "char_key": ck,
            "map_id": int(ch.map_id),
            "map_name": m_nm,
            "points": [{"x": px, "y": py}],
            "last_x": float(px),
            "last_y": float(py),
        }
        self.btn_route_rec.setText("⏹ Dừng (1)")
        self.btn_route_rec.setStyleSheet("background-color: #da3633; color: white; font-weight: bold; font-size: 10px; padding: 3px 5px;")
        self._log_activity(ck, f"🔴 Đang ghi tuyến '{m_nm}' — hãy chạy tay 1 vòng mẫu rồi bấm ⏹ Dừng!")


    def _on_route_add_point(self) -> None:
        sk = str(self.cmb_route_char.currentData() or "")
        if not sk:
            return
        ch = self._slot_char.get(sk)
        pos = self._slot_pos.get(sk)
        if ch is None or ch.map_id < 0 or pos is None:
            self._log_activity(sk, "⚠ Nhân vật chưa vào game hoặc chưa có tọa độ để lưu điểm Chạy bãi!")
            return
        px = int(round(pos[0]))
        py = int(round(pos[1]))
        if px == 0 and py == 0:
            self._log_activity(sk, "⚠ Chưa nhận được tọa độ nhân vật (hãy bước nhẹ 1 bước rồi bấm Lưu vị trí).")
            return
        ck = self._route_char_key(sk)
        mk = str(ch.map_id)
        m_nm = (ch.map_name or "").strip() or MAP_ID_TO_NAME.get(ch.map_id, f"Map #{ch.map_id}")
        by_map = self._farm_routes.setdefault(ck, {})
        rt = by_map.get(mk)
        if not isinstance(rt, dict):
            lv_init = int(self.cmb_route_leave.currentData() if self.cmb_route_leave.currentData() is not None else -1)
            rt = {
                "map_name": m_nm,
                "fly_by": lv_init < 0,
                "leave_mobs": lv_init,
                "max_wait_sec": int(self.spn_route_max_wait.value()),
                "route_ver": 2,
                "ping_pong": bool(self.chk_route_pingpong.isChecked()),
                "points": [],
            }
            by_map[mk] = rt
        elif not rt.get("map_name"):
            rt["map_name"] = m_nm
        pts = rt.setdefault("points", [])
        pts.append({"x": px, "y": py})
        lbl = chr(65 + len(pts) - 1) if len(pts) <= 26 else f"P{len(pts)}"
        self._save_farm_routes()
        self._refresh_route_map_combo(select_map_key=mk)
        self._log_activity(ck, f"📍 Đã lưu Điểm {lbl} ({px}, {py}) cho tuyến '{m_nm}' ({len(pts)} điểm)")


    def _on_route_remove_point(self) -> None:
        sk = str(self.cmb_route_char.currentData() or "")
        ck = self._route_char_key(sk) if sk else ""
        mk = str(self.cmb_route_map.currentData() or "")
        if not ck or not mk:
            return
        rt = self._farm_routes.get(ck, {}).get(mk)
        if not isinstance(rt, dict):
            return
        pts = rt.get("points", [])
        row_i = self.route_points_list.currentRow()
        if 0 <= row_i < len(pts):
            pts.pop(row_i)
            if not pts:
                self._farm_routes.get(ck, {}).pop(mk, None)
            self._save_farm_routes()
            self._route_state.pop(sk, None)
            self._refresh_route_map_combo(select_map_key=mk)


    def _on_route_clear_map(self) -> None:
        sk = str(self.cmb_route_char.currentData() or "")
        ck = self._route_char_key(sk) if sk else ""
        mk = str(self.cmb_route_map.currentData() or "")
        if not ck or not mk:
            return
        by_map = self._farm_routes.get(ck)
        if isinstance(by_map, dict) and mk in by_map:
            m_nm = by_map[mk].get("map_name", mk)
            by_map.pop(mk, None)
            self._save_farm_routes()
            self._route_state.pop(sk, None)
            self._refresh_route_map_combo()
            self._log_activity(ck, f"🧹 Đã xóa toàn bộ tuyến Chạy bãi của map '{m_nm}'.")


    def _on_route_reverse(self) -> None:
        sk = str(self.cmb_route_char.currentData() or "")
        ck = self._route_char_key(sk) if sk else ""
        mk = str(self.cmb_route_map.currentData() or "")
        if not ck or not mk:
            return
        rt = self._farm_routes.get(ck, {}).get(mk)
        if not isinstance(rt, dict):
            return
        pts = rt.get("points", [])
        if len(pts) >= 2:
            pts.reverse()
            self._save_farm_routes()
            self._route_state.pop(sk, None)
            self._refresh_route_map_combo(select_map_key=mk)
            self._log_activity(ck, f"⇄ Đã đảo ngược chiều tuyến '{rt.get('map_name', mk)}' ({len(pts)} điểm)!")


    def _on_route_opts_changed(self) -> None:
        lv = self.cmb_route_leave.currentData()
        lv_int = int(lv) if lv is not None else -1
        if hasattr(self, "spn_route_max_wait"):
            self.spn_route_max_wait.setEnabled(lv_int >= 0)
        sk = str(self.cmb_route_char.currentData() or "")
        ck = self._route_char_key(sk) if sk else ""
        mk = str(self.cmb_route_map.currentData() or "")
        if not ck or not mk:
            return
        rt = self._farm_routes.get(ck, {}).get(mk)
        if isinstance(rt, dict):
            rt["leave_mobs"] = lv_int
            rt["fly_by"] = lv_int < 0
            rt["max_wait_sec"] = int(self.spn_route_max_wait.value())
            rt["route_ver"] = 2
            rt["ping_pong"] = bool(self.chk_route_pingpong.isChecked())
            self._save_farm_routes()


    def _on_route_auto_generate_menu(self, btn: QPushButton) -> None:
        """Mở menu chọn phạm vi tự vẽ vòng Chạy Bãi KPM2: Toàn bản đồ / Nửa trái / Nửa phải / Nửa map quanh nhân vật."""
        from PySide6.QtWidgets import QMenu
        menu = QMenu(btn)
        menu.setStyleSheet(
            "QMenu { background-color: #161b22; color: #e6edf3; border: 1px solid #30363d; font-size: 11px; }"
            "QMenu::item { padding: 5px 12px; }"
            "QMenu::item:selected { background-color: #1f6feb; color: #ffffff; }"
        )
        act_full = menu.addAction("🗺 Toàn Bản Đồ (Cả Map)")
        act_left = menu.addAction("🌗 Nửa Trái Map (1/2 Trái)")
        act_right = menu.addAction("🌓 Nửa Phải Map (1/2 Phải)")
        act_around = menu.addAction("🎯 Nửa Map Quanh Nhân Vật")
        chosen = menu.exec(btn.mapToGlobal(btn.rect().bottomLeft()))
        if chosen == act_full:
            self._on_route_auto_generate(scope="full")
        elif chosen == act_left:
            self._on_route_auto_generate(scope="left")
        elif chosen == act_right:
            self._on_route_auto_generate(scope="right")
        elif chosen == act_around:
            self._on_route_auto_generate(scope="around")


    def _on_route_auto_generate(self, scope: str = "full") -> None:
        """Giai Đoạn 4+: Tự sinh vòng Chạy Bãi KPM2 phủ Cả Map hoặc 1/2 Map bằng BFS toàn vùng đi được + 2-opt khép kín sạch tường & cổng."""
        from collections import deque

        sk = str(self.cmb_route_char.currentData() or "")
        if not sk:
            self.context.log("Chạy Bãi", "⚠ Chưa chọn nhân vật đang mở để tự vẽ tuyến KPM2!")
            return
        ch = self._slot_char.get(sk)
        pos = self._slot_pos.get(sk)
        if ch is None or ch.map_id < 0 or pos is None:
            self.context.log("Chạy Bãi", "⚠ Nhân vật chưa có tọa độ trong map — hãy di chuyển 1 bước rồi bấm lại!")
            return
        mid = int(ch.map_id)
        cx, cy = float(pos[0]), float(pos[1])
        portals = self._known_portals.get(mid) or []
        smap = self._nav_grid._static_maps.get(mid)

        pts: List[dict] = []
        if isinstance(smap, tuple) and len(smap) == 3:
            gw, gh, _bits = int(smap[0]), int(smap[1]), smap[2]
            st_x, st_y = int(cx) // 64, int(cy) // 64
            snapped = self._nav_grid._snap_to_walkable(mid, st_x, st_y, portals=portals, max_r=4)
            if snapped is not None:
                st_x, st_y = snapped
            # 1) BFS toàn bộ vùng đi được thông với nhân vật trên KPM2
            visited: Set[Tuple[int, int]] = {(st_x, st_y)}
            q = deque([(st_x, st_y)])
            while q:
                tx, ty = q.popleft()
                for ddx, ddy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, ny = tx + ddx, ty + ddy
                    if (nx, ny) in visited or nx < 1 or ny < 1 or nx >= gw - 1 or ny >= gh - 1:
                        continue
                    if not self._nav_grid._is_static_blocked(mid, nx, ny):
                        visited.add((nx, ny))
                        q.append((nx, ny))

            if visited:
                min_tx = min(t[0] for t in visited)
                max_tx = max(t[0] for t in visited)
                mid_tx = (min_tx + max_tx) / 2.0

                # 2) Lọc các ô thoáng (cách tường tĩnh >= 1 ô & cách cổng >= 220px) theo phạm vi scope
                candidates: List[Tuple[int, int, int]] = []  # (clearance_score, tx, ty)
                for tx, ty in visited:
                    if scope == "left" and tx > mid_tx + 2:
                        continue
                    elif scope == "right" and tx < mid_tx - 2:
                        continue
                    elif scope == "around" and math.hypot(tx * 64.0 + 32.0 - cx, ty * 64.0 + 32.0 - cy) > max(1800.0, (max_tx - min_tx) * 22.0):
                        continue
                    px_t, py_t = tx * 64.0 + 32.0, ty * 64.0 + 32.0
                    if portals and any(math.hypot(px_t - ptx, py_t - pty) < 220.0 for ptx, pty in portals):
                        continue
                    # Đếm số ô thông thoáng xung quanh (bán kính 2 ô) -> ưu tiên tâm phòng / lòng đường rộng!
                    wall_n1 = sum(
                        1 for ddx in (-1, 0, 1) for ddy in (-1, 0, 1)
                        if (ddx or ddy) and self._nav_grid._is_static_blocked(mid, tx + ddx, ty + ddy)
                    )
                    if wall_n1 > 1:
                        continue
                    wall_n2 = sum(
                        1 for ddx in (-2, 0, 2) for ddy in (-2, 0, 2)
                        if (ddx or ddy) and self._nav_grid._is_static_blocked(mid, tx + ddx, ty + ddy)
                    )
                    candidates.append((20 - wall_n1 * 6 - wall_n2, tx, ty))

                # 3) Lấy mẫu đều khắp khu vực chọn (farthest-point / grid-spaced sampling) để phủ trọn 1/2 hoặc cả map!
                candidates.sort(key=lambda c: (-c[0], c[1], c[2]))
                target_cnt = 18 if scope == "full" else 11
                span_px = max(1200.0, (max_tx - min_tx) * 64.0 * (1.0 if scope == "full" else 0.55))
                min_spacing = max(520.0, min(1150.0, span_px / (5.2 if scope == "full" else 3.6)))

                picked: List[Tuple[int, int]] = []
                for _sc, tx, ty in candidates:
                    px_t, py_t = tx * 64 + 32, ty * 64 + 32
                    if all(math.hypot(px_t - ox, py_t - oy) >= min_spacing for ox, oy in picked):
                        picked.append((px_t, py_t))
                        if len(picked) >= target_cnt:
                            break
                # Nếu map hẹp lấy được ít điểm -> nới khoảng cách xuống 65% để đủ vòng đẹp
                if len(picked) < 5:
                    picked.clear()
                    min_spacing *= 0.62
                    for _sc, tx, ty in candidates:
                        px_t, py_t = tx * 64 + 32, ty * 64 + 32
                        if all(math.hypot(px_t - ox, py_t - oy) >= min_spacing for ox, oy in picked):
                            picked.append((px_t, py_t))
                            if len(picked) >= target_cnt:
                                break

                # 4) Sắp xếp thành vòng khép kín mượt nhất (Nearest-Neighbor + 2-opt chống cắt chéo!)
                if len(picked) >= 3:
                    # Bắt đầu từ điểm gần nhân vật nhất
                    start_i = min(range(len(picked)), key=lambda i: math.hypot(picked[i][0] - cx, picked[i][1] - cy))
                    rem = list(picked)
                    tour = [rem.pop(start_i)]
                    while rem:
                        lx, ly = tour[-1]
                        ni = min(range(len(rem)), key=lambda i: math.hypot(rem[i][0] - lx, rem[i][1] - ly))
                        tour.append(rem.pop(ni))
                    # 2-opt loại bỏ các đoạn cắt chéo vòng
                    n_t = len(tour)
                    for _pass in range(4):
                        improved = False
                        for i in range(n_t - 1):
                            a, b = tour[i], tour[i + 1]
                            for j in range(i + 2, n_t):
                                c, d = tour[j], tour[(j + 1) % n_t]
                                if (math.hypot(a[0] - c[0], a[1] - c[1]) + math.hypot(b[0] - d[0], b[1] - d[1])) + 1.0 < (
                                    math.hypot(a[0] - b[0], a[1] - b[1]) + math.hypot(c[0] - d[0], c[1] - d[1])
                                ):
                                    tour[i + 1 : j + 1] = reversed(tour[i + 1 : j + 1])
                                    improved = True
                        if not improved:
                            break
                    pts = [{"x": int(px), "y": int(py)} for px, py in tour]

        if len(pts) < 3:
            self.context.log("Chạy Bãi", "⚠ Không đủ ô trống KPM2 để tự vẽ vòng ở phạm vi này — hãy thử phạm vi Toàn Bản Đồ!")
            return
        scope_lbl = {
            "full": "Toàn Bản Đồ",
            "left": "Nửa Trái Map",
            "right": "Nửa Phải Map",
            "around": "Nửa Map Quanh Đây",
        }.get(scope, scope)
        ck = self._route_char_key(sk)
        mk = str(mid)
        m_nm = ch.map_name or MAP_ID_TO_NAME.get(mid, f"Map #{mid}")
        by_map = self._farm_routes.setdefault(ck, {})
        by_map[mk] = {
            "map_name": m_nm,
            "points": pts,
            "leave_mobs": int(self.cmb_route_leave.currentData() if self.cmb_route_leave.currentData() is not None else -1),
            "fly_by": int(self.cmb_route_leave.currentData() if self.cmb_route_leave.currentData() is not None else -1) < 0,
            "max_wait_sec": int(self.spn_route_max_wait.value()),
            "pingpong": bool(self.chk_route_pingpong.isChecked()),
        }
        self._save_farm_routes()
        self._route_state.pop(sk, None)
        self._refresh_route_map_combo(select_map_key=mk)
        self._log_activity(ck, f"✨ Tự vẽ vòng Chạy Bãi KPM2 [{scope_lbl}] cho '{m_nm}' gồm {len(pts)} điểm khép kín sạch tường & cổng!")


    def handle_nearby_mobs(self, slot_key: str, mobs: List[dict]) -> None:
        """Nhận danh sách toàn bộ quái đang sống quanh nhân vật từ gói RECV 0x46 (10Hz) & cập nhật tọa độ 10Hz cho Boss thật."""
        now = time.monotonic()
        self._slot_nearby_mobs[slot_key] = (now, mobs)
        # Dạy NavGrid các ô đi được từ vị trí quái sống (mỗi 0.6s/slot -> 0 tải CPU)
        if mobs and (now - self._nav_mob_rec_ts.get(slot_key, 0.0)) >= 0.6:
            ch_nm = self._slot_char.get(slot_key)
            if ch_nm is not None and ch_nm.map_id > 0:
                self._nav_mob_rec_ts[slot_key] = now
                self._nav_grid.record_mobs(ch_nm.map_id, mobs)
        rt_map = self._realtime_bosses.get(slot_key)
        if rt_map and mobs:
            for m in mobs:
                eid = int(m.get("eid", 0) or 0)
                if eid in rt_map:
                    hp_v = int(m.get("hp", 0) or 0)
                    if hp_v <= 0:
                        dead_rec = rt_map.pop(eid, None)
                        # Kênh dự phòng 2: Boss thật trong 0x46 tụt HP <= 0 trong tầm 1400px -> bật ngay 12s spam nhặt đồ Boss & xóa vùng né cũ!
                        if dead_rec is not None:
                            pos_d = self._slot_pos.get(slot_key)
                            if pos_d is None or math.hypot(float(dead_rec.get("x", 0)) - pos_d[0], float(dead_rec.get("y", 0)) - pos_d[1]) <= 1400.0:
                                self._boss_kill_loot_until[slot_key] = max(self._boss_kill_loot_until.get(slot_key, 0.0), now + 12.0)
                                if not rt_map:
                                    self._boss_heavy_aoe.pop(slot_key, None)
                                    self._boss_safe_zones.pop(slot_key, None)
                    else:
                        rec = rt_map[eid]
                        rec["x"] = float(m.get("x", rec["x"]))
                        rec["y"] = float(m.get("y", rec["y"]))
                        rec["hp"] = hp_v
                        rec["ts"] = now
        # Cập nhật tọa độ & HP realtime 10Hz cho Linh Thú hoang dã đang theo dõi
        wb_map = self._wild_beasts.get(slot_key)
        if wb_map and mobs:
            for m in mobs:
                eid_w = int(m.get("eid", 0) or 0)
                if eid_w in wb_map:
                    wb_map[eid_w]["x"] = float(m.get("x", wb_map[eid_w]["x"]))
                    wb_map[eid_w]["y"] = float(m.get("y", wb_map[eid_w]["y"]))
                    hp_w = int(m.get("hp", -1) if m.get("hp") is not None else -1)
                    if hp_w >= 0:
                        wb_map[eid_w]["hp"] = hp_w
                        if hp_w > int(wb_map[eid_w].get("max_hp", 0) or 0):
                            wb_map[eid_w]["max_hp"] = hp_w
                    wb_map[eid_w]["ts"] = now


    def _is_farm_dash_safe(self, slot_key: str, fx: float, fy: float, ux: float, uy: float) -> bool:
        """Kiểm tra điểm đáp Shift Dash (~192px) khi Farm quái không lao vào gần cổng chuyển map."""
        ch = self._slot_char.get(slot_key)
        if ch is not None and ch.map_id >= 0:
            pts = self._known_portals.get(ch.map_id)
            if pts:
                lx = fx + ux * 192.0
                ly = fy + uy * 192.0
                mx_p = fx + ux * 96.0
                my_p = fy + uy * 96.0
                for ptx, pty in pts:
                    if math.hypot(lx - ptx, ly - pty) < 340.0 or math.hypot(mx_p - ptx, my_p - pty) < 260.0:
                        return False
        return True


    def handle_loot_drops_spawn(
        self,
        group_idx: int,
        slot_idx: int,
        slot_key: str,
        drops: List[dict],
        my_pid: int,
    ) -> None:
        now = time.monotonic()
        table = self._active_drops.setdefault(slot_key, {})
        bl = self._loot_blacklist.get(slot_key)
        eff_my_pid = my_pid if my_pid > 0 else self._slot_pids.get(slot_key, 0)
        rb = self._boss_reward_buf.get(slot_key)
        # Bảo hiểm kép: khi Boss vừa nổ >= 5 món đồ (hoặc >= 3 món có đồ Boss vô chủ owner_pid==0) trong cùng 1 gói -> bật ngay 12s spam nhặt & xóa vùng né/bám Boss cũ!
        has_public_boss_drop = any(int(d.get("owner_pid", -1)) == 0 for d in drops)
        if len(drops) >= 5 or (len(drops) >= 3 and has_public_boss_drop):
            pos_b = self._slot_pos.get(slot_key)
            if pos_b is None or any(
                math.hypot(float(d.get("x", 0)) - pos_b[0], float(d.get("y", 0)) - pos_b[1]) <= 1200.0
                for d in drops
            ):
                self._boss_kill_loot_until[slot_key] = max(self._boss_kill_loot_until.get(slot_key, 0.0), now + 12.0)
                self._boss_heavy_aoe.pop(slot_key, None)
                self._boss_safe_zones.pop(slot_key, None)
                self._recent_boss_pos.pop(slot_key, None)
                self._boss_auto_engaged.discard(slot_key)
        in_boss_burst = now < self._boss_kill_loot_until.get(slot_key, 0.0)
        for drop in drops:
            did = int(drop["drop_id"])
            iid = int(drop["item_id"])
            # Chỉ bỏ qua item_id <= 0; KHÔNG phân biệt chủ sở hữu (game đã bỏ rơi đồ người khác ngoài map Boss -> spam nhặt 100% mọi vật phẩm trên đất!)
            if iid <= 0:
                continue
            if bl is not None and now < bl.get(did, 0.0):
                continue
            own_pid = int(drop["owner_pid"])
            qty = int(drop["qty"])
            table[did] = {
                "drop_id": did,
                "item_id": iid,
                "qty": qty,
                "x": int(drop["x"]),
                "y": int(drop["y"]),
                "owner_pid": own_pid,
                "my_pid": eff_my_pid,
                "meta": str(drop.get("meta") or ""),
                "rarity": int(drop.get("rarity", -1)),
                "spawn_ts": now,
                "last_try_ts": 0.0,
            }
            # Nếu đang trong cửa sổ tổng kết thưởng Boss -> ghi nhận danh sách đồ rơi riêng (owner==my_pid) để báo chi tiết vào Tin Nhanh
            if rb is not None and eff_my_pid > 0 and own_pid == eff_my_pid:
                inm = _ITEM_ID_TO_NAME.get(iid, f"Vật phẩm #{iid}")
                rb["own_drops"][inm] = rb["own_drops"].get(inm, 0) + max(1, qty)
        self._try_pickup_nearby_drops(group_idx, slot_idx, slot_key, force_boss_burst=in_boss_burst)


    def handle_boss_loot_same_device(self, slot_key: str) -> None:
        """Nhận RECV 0x51 'Máy này đã nhận quà con boss này qua nhân vật khác: không nhặt được đồ của nó' -> xóa & blacklist 35s toàn bộ đồ Boss (owner_pid==0) quanh acc này để tránh đứng spam vô ích."""
        now = time.monotonic()
        bl = self._loot_blacklist.setdefault(slot_key, {})
        for old_id in [k for k, exp in bl.items() if now >= exp]:
            bl.pop(old_id, None)
        table = self._active_drops.get(slot_key)
        pos = self._slot_pos.get(slot_key)
        removed = 0
        if table:
            for did, d in list(table.items()):
                if int(d.get("owner_pid", 0)) == 0:
                    if pos is None or math.hypot(d["x"] - pos[0], d["y"] - pos[1]) <= 650.0:
                        bl[did] = now + 35.0
                        table.pop(did, None)
                        removed += 1
        if removed > 0:
            self._boss_kill_loot_until.pop(slot_key, None)
            diag_log("LOOT", f"[{slot_key}] Server báo cùng máy đã nhận quà Boss -> bỏ qua {removed} đồ Boss (owner=0) trong 35s")


    def handle_loot_other_owner(self, slot_key: str) -> None:
        """Nhận RECV 0x51 '... là chiến lợi phẩm của <Tên khác>' (chỉ dọn đúng drop cuối nếu là của người khác, không đụng đồ vô chủ hay đồ của mình)."""
        now = time.monotonic()
        bl = self._loot_blacklist.setdefault(slot_key, {})
        for old_id in [k for k, exp in bl.items() if now >= exp]:
            bl.pop(old_id, None)
        table = self._active_drops.get(slot_key)
        eff_pid = self._slot_pids.get(slot_key, 0)
        last_did = self._loot_last_sent_did.pop(slot_key, 0)
        if last_did > 0 and table is not None:
            last_rec = table.get(last_did)
            if last_rec is not None:
                last_own = int(last_rec.get("owner_pid", 0))
                if last_own > 0 and eff_pid > 0 and last_own != eff_pid:
                    bl[last_did] = now + 35.0
                    table.pop(last_did, None)


    def handle_loot_drops_remove(self, slot_key: str, drop_ids: List[int]) -> None:
        table = self._active_drops.get(slot_key)
        if table:
            for did in drop_ids:
                table.pop(did, None)


    def handle_bag_full(self, slot_key: str, label: str = "") -> None:
        """Nhận RECV 0x51 'Hành trang đã đầy' -> tạm nghỉ spam nhặt 10s để tránh ngập thông báo."""
        now = time.monotonic()
        self._bag_full_until[slot_key] = now + 10.0
        if now >= self._bag_full_notified_until.get(slot_key, 0.0):
            self._bag_full_notified_until[slot_key] = now + 20.0
            self._log_activity(label or slot_key, "🎒 Hành trang đã đầy — tạm nghỉ Tự nhặt 10 giây!")


    @staticmethod
    def _is_boss_loot_allowed(drop: dict) -> bool:
        """
        Bộ lọc Tự nhặt đồ Boss mặc định:
        - Bỏ qua: Linh thạch (6990), Quặng bậc 1..9 (5301..5309), Luyện Tinh Sa (8346), và Trang bị Trắng (rarity=0) / Xanh (rarity=1).
        - Nhặt: Trang bị Vàng/Hiếm (rarity >= 2) trở lên (kể cả Cực phẩm & Đồ Đỏ) + mọi nguyên liệu/vật phẩm khác.
        """
        iid = int(drop.get("item_id", 0) or 0)
        if iid <= 0:
            return False
        if iid == 6990 or (5301 <= iid <= 5309) or iid == 8346:
            return False
        if 20000 <= iid <= 29999:
            rar = int(drop.get("rarity", -1))
            if rar in (0, 1):
                return False
        return True

    _is_demo_boss_loot_allowed = _is_boss_loot_allowed

    def _try_pickup_nearby_drops(
        self, group_idx: int, slot_idx: int, slot_key: str, force_boss_burst: bool = False
    ) -> None:
        """Tự nhặt đồ Boss mặc định (12s ngay khi hạ Boss): bỏ qua Linh thạch / Quặng / Luyện Tinh Sa / Trang bị Trắng & Xanh."""
        now = time.monotonic()
        # Đang chạy Về Boss -> tạm khóa hoàn toàn nhặt đồ dọc đường để không bị khựng/kẹt nhịp!
        if slot_key in self._boss_return_state:
            return
        in_burst = force_boss_burst or (now < self._boss_kill_loot_until.get(slot_key, 0.0))
        if not in_burst:
            return
        if now < self._bag_full_until.get(slot_key, 0.0):
            return
        table = self._active_drops.get(slot_key)
        if not table:
            return
        slot = self._get_slot_widget(group_idx, slot_idx)
        if slot is None or not slot.is_open:
            return

        pos = self._slot_pos.get(slot_key)
        base_sched = max(now, self._loot_last_sched_ts.get(slot_key, now))
        label = slot.display_name

        # Dọn các drop quá cũ (> 90s)
        for did in [k for k, v in table.items() if now - v["spawn_ts"] > 90.0]:
            table.pop(did, None)

        eff_pid = self._slot_pids.get(slot_key, 0)
        bl = self._loot_blacklist.get(slot_key)
        retry_cd = 0.12 if in_burst else 0.22
        # Ưu tiên xếp lịch những món GẦN NHẤT trước & chặn hàng đợi không dồn trễ quá 95ms (tránh chạy qua rồi mới bắn 0x0c!)
        sorted_drops = list(table.items())
        if pos is not None:
            sorted_drops.sort(key=lambda kv: math.hypot(kv[1]["x"] - pos[0], kv[1]["y"] - pos[1]))
        for did, d in sorted_drops:
            if (base_sched - now) > 0.095:
                break
            if bl is not None and now < bl.get(did, 0.0):
                table.pop(did, None)
                continue
            # Spam nhặt 100% mọi đồ rơi từ Boss (trả lại chế độ spam toàn bộ theo yêu cầu v7.116)
            if now - d["last_try_ts"] < retry_cd:
                continue

            # Kiểm tra khoảng cách thật (nếu đã biết tọa độ nhân vật)
            dist = -1.0
            if pos is not None:
                dist = math.hypot(d["x"] - pos[0], d["y"] - pos[1])
                if dist > self.LOOT_PICKUP_RANGE:
                    continue

            d["last_try_ts"] = now
            gap = random.uniform(0.015, 0.032) if in_burst else random.uniform(0.025, 0.055)
            fire_at = base_sched + gap
            base_sched = fire_at
            self._loot_last_sched_ts[slot_key] = fire_at
            delay_ms = max(15, int((fire_at - now) * 1000))
            # Đuôi 0x02 là lệnh nhặt đồ hợp lệ của server (0x00 bị server bỏ qua!)
            pkt = b"\x0c" + encode_zigzag_varint(did) + b"\x02"

            def _do_pickup(g=group_idx, s=slot_idx, k=slot_key, d_id=did, raw_p=pkt) -> None:
                if d_id not in self._active_drops.get(k, {}):
                    return
                sl = self._get_slot_widget(g, s)
                if sl is not None:
                    self._loot_last_sent_did[k] = d_id
                    sl.send_ws_bytes(raw_p)

            QTimer.singleShot(delay_ms, _do_pickup)


    def _yield_farm_to_activity(self, slot_key: str, slot: Any, now: float, stop_gc: bool = False) -> None:
        """Nhường toàn bộ quyền cho hoạt động trong map (Vận/Boss/Sự kiện/Nhặt đồ), chặn Ground Click của Chạy bãi & đánh dấu tự quay lại khi xong."""
        self._route_interrupted[slot_key] = True
        self._farm_next_click_ts[slot_key] = max(self._farm_next_click_ts.get(slot_key, 0.0), now + 1.2)
        if stop_gc and now < self._farm_active_gc_until.get(slot_key, 0.0):
            self._farm_active_gc_until[slot_key] = 0.0
            try:
                slot.click_ground_offset_bg(0.0, 0.0)
            except Exception as _exc:
                log_suppressed('farm._yield_farm_to_activity', _exc)


    def handle_elite_spawns(self, group_idx: int, slot_idx: int, slot_key: str, elites: List[dict]) -> None:
        """v5.0: Đã gỡ bỏ hoàn toàn thông báo Quái Tinh Anh."""
        return


    def handle_entity_despawns(self, slot_key: str, eids: List[int]) -> None:
        """Xóa thực thể Boss đã rời tầm khỏi bộ 10Hz — nếu Boss CHƯA CHẾT (vừa bị đẩy ra ngoài tầm nhìn ~1050px khi né chiêu) thì lưu tọa độ cuối 25s để tự chạy quay lại!"""
        rt_map = self._realtime_bosses.get(slot_key)
        if rt_map:
            now = time.monotonic()
            in_kill = now < self._boss_kill_loot_until.get(slot_key, 0.0)
            for eid in eids:
                rec = rt_map.pop(int(eid), None)
                if rec is not None and (not in_kill) and int(rec.get("hp", 1) or 0) > 0:
                    rx_b = float(rec.get("x", 0.0))
                    ry_b = float(rec.get("y", 0.0))
                    if rx_b > 0.0 or ry_b > 0.0:
                        self._recent_boss_pos[slot_key] = (now + 25.0, rx_b, ry_b)


    def _tick_loot_slot(self, slot_key: str, slot: Any, fx: float, fy: float, now: float, want_loot: bool, in_boss_kill_burst_w: bool, in_boss_zone: bool, following_now: bool = False) -> bool:
        # --- Ưu tiên 2: TỰ CHẠY ÁP SÁT (<= 95px) NHẶT ĐỒ BOSS MẶC ĐỊNH (12s sau khi hạ Boss, lọc bỏ rác & trang bị Trắng/Xanh!) ---
        in_boss_kill_walk = (
            (not following_now)
            and (now < self._boss_kill_loot_until.get(slot_key, 0.0))
            and (now >= self._bag_full_until.get(slot_key, 0.0))
        )
        # Trong 12s ngay sau khi hạ Boss, nếu không còn Boss thật nào đang sống quanh người -> tắt in_boss_zone để không bị bản ghi 0x58 cũ cản đường nhặt đồ!
        if in_boss_kill_walk and not self._realtime_bosses.get(slot_key):
            in_boss_zone = False
        if in_boss_kill_walk:
            table = self._active_drops.get(slot_key)
            if table:
                best_drop = None
                best_score = 1e9
                has_close_drop = False
                if in_boss_kill_walk:
                    # Trong 12s ngay sau khi hạ Boss: mở rộng tầm chạy tới đống đồ Boss lên 950px để tập trung gom 100%!
                    loot_max_r = 950.0
                elif in_boss_zone:
                    # Khi đang bật Đánh Boss trong tầm Boss sống: vẫn cho bước nhặt đồ trong 380px miễn là điểm đồ AN TOÀN (không nằm trong AoE Boss)!
                    loot_max_r = 380.0
                elif slot_key in self._event_active_slots:
                    loot_max_r = 240.0
                else:
                    loot_max_r = self.LOOT_WALK_RANGE
                bl_l = self._loot_blacklist.get(slot_key)
                # Đánh xa khi Boss đang sống: tuyệt đối không bước vào vùng sát mặt Boss (< min_r) để nhặt đồ quái rơi cạnh Boss!
                _ranged_loot_boss_xy = None
                _ranged_loot_min_r = 0.0
                if in_boss_zone and (not in_boss_kill_walk):
                    rb_l = self._recent_boss_pos.get(slot_key)
                    if rb_l is not None and now < rb_l[0]:
                        _engl = self._last_boss_engaged.get(slot_key)
                        _btl = int(_engl[2]) if (_engl and now - _engl[0] <= 60.0) else 0
                        _wbl = self._get_slot_combat_band(slot_key, boss_id=_btl)
                        if _wbl["mode"] == "ranged":
                            _ranged_loot_boss_xy = (float(rb_l[1]), float(rb_l[2]))
                            _ranged_loot_min_r = float(_wbl["min_r"])
                for did_l, d in list(table.items()):
                    if bl_l is not None and now < bl_l.get(did_l, 0.0):
                        table.pop(did_l, None)
                        continue
                    if not self._is_boss_loot_allowed(d):
                        continue
                    # Khi đang đánh Boss sống: tuyệt đối không bước vào món đồ đang nằm trong vùng AoE Boss hoặc sát mặt Boss (với Đánh xa)!
                    if in_boss_zone and (not in_boss_kill_walk):
                        if self._point_boss_aoe_penalty(slot_key, float(d["x"]), float(d["y"]), now) > 0.0:
                            continue
                        if _ranged_loot_boss_xy is not None:
                            if math.hypot(float(d["x"]) - _ranged_loot_boss_xy[0], float(d["y"]) - _ranged_loot_boss_xy[1]) < _ranged_loot_min_r:
                                continue
                    owner = int(d.get("owner_pid", 0))
                    dist = math.hypot(d["x"] - fx, d["y"] - fy)
                    if dist <= self.LOOT_WALK_STOP:
                        has_close_drop = True
                    elif dist <= loot_max_r:
                        prio_pen = 0.0 if owner == 0 else 40.0
                        sc_d = dist + prio_pen
                        if sc_d < best_score:
                            best_score = sc_d
                            best_drop = d
                if best_drop is not None:
                    ch_lt_w = self._slot_char.get(slot_key)
                    lt_ax, lt_ay = float(best_drop["x"]), float(best_drop["y"])
                    if ch_lt_w is not None and ch_lt_w.map_id >= 0:
                        lt_ax, lt_ay = self._nav_step_target(
                            int(ch_lt_w.map_id), fx, fy, lt_ax, lt_ay, portals=self._known_portals.get(int(ch_lt_w.map_id)), min_dist=180.0
                        )
                    dx, dy = self._steer_avoid_portals(slot_key, fx, fy, lt_ax - fx, lt_ay - fy)
                    if in_boss_zone and (not in_boss_kill_walk):
                        dx, dy = self._steer_avoid_boss_aoe(slot_key, fx, fy, dx, dy, now)
                    dz = 20.0
                    if math.hypot(dx, dy) >= dz:
                        slot.set_move_keys_bg(up=(dy < -dz), down=(dy > dz), left=(dx < -dz), right=(dx > dz))
                        self._boss_moving[slot_key] = True
                        return True
                elif has_close_drop and (in_boss_kill_walk or not in_boss_zone):
                    # Đã áp sát <= 95px quanh món đồ -> ĐỨNG YÊN tại bãi đồ chờ 0x0c nhặt sạch, KHÔNG để Ưu tiên 3/4 kéo chạy vòng quanh!
                    if self._boss_moving.get(slot_key, False):
                        self._boss_moving[slot_key] = False
                        slot.release_all_move_keys()
                    return True
        return False

    def _tick_farm_slot(self, slot_key: str, sc: Dict[str, Any], slot: Any, fx: float, fy: float, now: float, want_farm: bool, in_boss_zone: bool = False, in_boss_kill_walk: bool = False, following_now: bool = False) -> bool:
        # --- Ưu tiên 4: 🌀 FARM QUÁI HỢP NHẤT (Tối ưu EXP/phút: xoay vòng pack -> pack thông minh & chống vướng tường bằng NavGrid A*) ---
        # Thứ tự ưu tiên cứng: Giao chiến Boss / Sự kiện / Nhặt đồ Boss > Farm Quái & Chạy bãi!
        if want_farm and (slot_key not in self._event_active_slots) and (not in_boss_zone) and (not in_boss_kill_walk):
            # Nếu đang chết (chờ hồi sinh) -> không giữ WASD
            if self._slot_dead.get(slot_key, False):
                if self._boss_moving.get(slot_key, False):
                    self._boss_moving[slot_key] = False
                    slot.release_all_move_keys()
                return True

            scan_range = 2200.0
            ch_f = self._slot_char.get(slot_key)
            mid_farm = int(ch_f.map_id) if (ch_f is not None and ch_f.map_id >= 0) else -1
            portals_f = self._known_portals.get(mid_farm) if mid_farm >= 0 else None
            nb_entry = self._slot_nearby_mobs.get(slot_key)
            # Bỏ qua Linh Thú hoang dưới bậc tối thiểu (lưu bền 5 phút kể cả sau khi wb_map hết hạn 6.5s) & thú đã blacklist (hụt 2/2)
            # để Farm Quái / Chạy Bãi KHÔNG BAO GIỜ dí theo đánh pet không cần bắt!
            min_btier_f = int(self.cfg.get("beast_min_tier", 0) or 0)
            skip_beast_eids: Set[int] = set()
            ign_b = getattr(self, "_ignored_beast_eids", {}).get(slot_key)
            if ign_b:
                for b_eid, b_exp in list(ign_b.items()):
                    if now < b_exp:
                        skip_beast_eids.add(int(b_eid))
                    else:
                        ign_b.pop(b_eid, None)
            bl_f = self._beast_blacklist.get(slot_key) or {}
            for b_eid, b_exp in bl_f.items():
                if now < b_exp:
                    skip_beast_eids.add(int(b_eid))
            if min_btier_f > 0:
                wb_f = self._wild_beasts.get(slot_key) or {}
                for b_eid, b_rec in wb_f.items():
                    bt_f = int(b_rec.get("tier", -1) if b_rec.get("tier") is not None else -1)
                    if bt_f < min_btier_f:
                        skip_beast_eids.add(int(b_eid))
            all_mobs: List[dict] = []
            if nb_entry is not None and (now - nb_entry[0]) <= 1.6:
                for m in nb_entry[1]:
                    if skip_beast_eids and int(m.get("eid", 0) or 0) in skip_beast_eids:
                        continue
                    mx, my = float(m["x"]), float(m["y"])
                    md = math.hypot(mx - fx, my - fy)
                    if md > scan_range:
                        continue
                    if portals_f and any(math.hypot(mx - ptx, my - pty) < 280.0 for ptx, pty in portals_f):
                        continue
                    all_mobs.append(m)

            # --- Nhánh 4A: 📍 CHẠY BÃI THEO TUYẾN (A -> B -> C -> D -> A) riêng từng nhân vật & map ---
            if sc.get("farm_mode", "free") == "route":
                rt = self._get_route_for_slot_map(slot_key, mid_farm) if mid_farm >= 0 else None
                rt_pts = rt.get("points", []) if isinstance(rt, dict) else []
                if len(rt_pts) >= 2:
                    st_r = self._route_state.get(slot_key)
                    was_interrupted = bool(self._route_interrupted.pop(slot_key, False))
                    if st_r is None or was_interrupted or st_r.get("map_id") != mid_farm or st_r.get("idx", 0) >= len(rt_pts):
                        # Khởi tạo (hoặc tự quay lại sau khi xong hoạt động trong map) tại điểm gần nhân vật nhất
                        best_i = min(
                            range(len(rt_pts)),
                            key=lambda i: math.hypot(float(rt_pts[i]["x"]) - fx, float(rt_pts[i]["y"]) - fy),
                        )
                        # Nếu có >= 2 acc cùng Chạy bãi trên 1 map & mới khởi động tuyến -> lệch điểm xuất phát để không nối đuôi nhau!
                        if (not was_interrupted) and len(rt_pts) >= 4 and self._desync_is_active(slot_key, mid_farm):
                            peers_rt = self._desync_peers_on_map(slot_key, mid_farm)
                            p_idx_rt = peers_rt.index(slot_key) if slot_key in peers_rt else 0
                            if p_idx_rt > 0:
                                best_i = (best_i + p_idx_rt * max(1, len(rt_pts) // len(peers_rt))) % len(rt_pts)
                        # Khi tuyến có >= 10 điểm (ghi bằng 🔴 Ghi tuyến): bám đúng tọa độ lòng đường (không jitter lệch vào tường!)
                        if len(rt_pts) >= 10:
                            jx_0, jy_0 = 0.0, 0.0
                        else:
                            jx_0, jy_0 = self._desync_offset(slot_key, mid_farm, f"rt_{best_i}", max_r=52.0)
                            if jx_0 == 0.0 and jy_0 == 0.0:
                                ang_j = random.uniform(0.0, math.tau)
                                rad_j = random.uniform(25.0, 48.0)
                                jx_0, jy_0 = math.cos(ang_j) * rad_j, math.sin(ang_j) * rad_j
                        st_r = {
                            "map_id": mid_farm,
                            "idx": best_i,
                            "step_dir": 1,
                            "phase": "moving",
                            "tx": float(rt_pts[best_i]["x"]) + jx_0,
                            "ty": float(rt_pts[best_i]["y"]) + jy_0,
                            "arrived_ts": 0.0,
                            "leave_after_ts": 0.0,
                            "move_start_ts": now,
                        }
                        self._route_state[slot_key] = st_r
                        self._farm_next_click_ts[slot_key] = 0.0
                        self._farm_stuck[slot_key] = (fx, fy, now)

                    cur_pt = rt_pts[st_r["idx"]]
                    pt_x, pt_y = float(cur_pt["x"]), float(cur_pt["y"])
                    tx_r, ty_r = float(st_r["tx"]), float(st_r["ty"])
                    rdx, rdy = tx_r - fx, ty_r - fy
                    rdist = math.hypot(rdx, rdy)

                    def _advance_route_point() -> None:
                        n_pts = len(rt_pts)
                        if bool(rt.get("ping_pong", False)) and n_pts >= 3:
                            nxt_i = st_r["idx"] + st_r["step_dir"]
                            if nxt_i >= n_pts:
                                st_r["step_dir"] = -1
                                nxt_i = n_pts - 2
                            elif nxt_i < 0:
                                st_r["step_dir"] = 1
                                nxt_i = 1
                        else:
                            nxt_i = (st_r["idx"] + 1) % n_pts
                        st_r["idx"] = nxt_i
                        st_r["phase"] = "moving"
                        st_r["arrived_ts"] = 0.0
                        st_r["leave_after_ts"] = 0.0
                        st_r["move_start_ts"] = now
                        if len(rt_pts) >= 10:
                            st_r["tx"] = float(rt_pts[nxt_i]["x"])
                            st_r["ty"] = float(rt_pts[nxt_i]["y"])
                        else:
                            ang_n = random.uniform(0.0, math.tau)
                            rad_n = random.uniform(25.0, 48.0)
                            st_r["tx"] = float(rt_pts[nxt_i]["x"]) + math.cos(ang_n) * rad_n
                            st_r["ty"] = float(rt_pts[nxt_i]["y"]) + math.sin(ang_n) * rad_n
                        self._farm_next_click_ts[slot_key] = 0.0
                        self._farm_stuck[slot_key] = (fx, fy, now)

                    leave_thr = int(rt.get("leave_mobs", -1 if rt.get("fly_by", True) else 2))
                    if int(rt.get("route_ver", 1)) < 2 and bool(rt.get("fly_by", False)):
                        leave_thr = -1
                    fly_by_mode = leave_thr < 0
                    max_wait_clr = float(max(5, min(30, int(rt.get("max_wait_sec", 12)))))
                    if self._desync_is_active(slot_key, mid_farm):
                        stay_jit = float(self._desync_preset().get("stay", 0.0))
                        if "stay_jit_val" not in st_r or st_r.get("stay_jit_idx") != st_r["idx"]:
                            st_r["stay_jit_idx"] = st_r["idx"]
                            st_r["stay_jit_val"] = random.uniform(-stay_jit * 0.5, stay_jit)
                        max_wait_clr = max(4.0, max_wait_clr + float(st_r["stay_jit_val"]))
                    if st_r["phase"] == "clearing" and (not fly_by_mode):
                        if self._boss_moving.get(slot_key, False):
                            self._boss_moving[slot_key] = False
                            slot.release_all_move_keys()
                        cnt_pt = sum(1 for m in all_mobs if math.hypot(float(m["x"]) - pt_x, float(m["y"]) - pt_y) <= 360.0)
                        cnt_me = sum(1 for m in all_mobs if math.hypot(float(m["x"]) - fx, float(m["y"]) - fy) <= 360.0)
                        local_cnt = max(cnt_pt, cnt_me)
                        elapsed_clr = now - float(st_r.get("arrived_ts", now))
                        should_leave = (elapsed_clr >= 0.55 and local_cnt <= leave_thr) or (elapsed_clr >= max_wait_clr)
                        if should_leave:
                            if st_r["leave_after_ts"] <= 0.0:
                                delay_lv = 0.15 if local_cnt == 0 else random.uniform(0.18, 0.45)
                                if self._desync_is_active(slot_key, mid_farm):
                                    p_r = self._desync_preset()
                                    delay_lv += random.uniform(float(p_r["react"][0]) * 0.6, float(p_r["react"][1]) * 0.7)
                                st_r["leave_after_ts"] = now + delay_lv
                            elif now >= st_r["leave_after_ts"]:
                                _advance_route_point()
                        else:
                            st_r["leave_after_ts"] = 0.0
                        return True

                    # Phase "moving": 100% PHÍM NỀN (WASD + Shift Dash liên tục) — KHÔNG click chuột nên 0% click nhầm UI/Truyền Tống Trận!
                    arrive_r = 220.0 if fly_by_mode else 190.0
                    if rdist <= arrive_r:
                        if fly_by_mode:
                            # Lướt liên tục: bo cua chuyển ngay sang điểm kế tiếp không dừng khựng!
                            _advance_route_point()
                            cur_pt = rt_pts[st_r["idx"]]
                            tx_r, ty_r = float(st_r["tx"]), float(st_r["ty"])
                            rdx, rdy = tx_r - fx, ty_r - fy
                            rdist = math.hypot(rdx, rdy)
                        else:
                            if self._boss_moving.get(slot_key, False):
                                self._boss_moving[slot_key] = False
                                slot.release_all_move_keys()
                            st_r["phase"] = "clearing"
                            st_r["arrived_ts"] = now
                            st_r["leave_after_ts"] = 0.0
                            self._farm_stuck[slot_key] = (fx, fy, now)
                            return True

                    stuck_r_sec = 0.45
                    fst_r = self._farm_stuck.get(slot_key)
                    if fst_r is None or math.hypot(fx - fst_r[0], fy - fst_r[1]) > 24.0:
                        self._farm_stuck[slot_key] = (fx, fy, now)
                        if now >= float(st_r.get("sidestep_until", 0.0)):
                            st_r["wall_strikes"] = 0
                    elif now - fst_r[2] >= stuck_r_sec:
                        # Chạm tường/vách -> ghi ngay vào NavGrid để các vòng sau tự né!
                        prev_h = self._farm_heading.get(slot_key)
                        if mid_farm > 0 and prev_h is not None:
                            self._nav_grid.record_wall_contact(
                                mid_farm, fst_r[0], fst_r[1], fx, fy, True, prev_h[0], prev_h[1]
                            )
                        strikes = int(st_r.get("wall_strikes", 0)) + 1
                        st_r["wall_strikes"] = strikes
                        st_r["wall_hit_ts"] = now
                        self._farm_stuck[slot_key] = (fx, fy, now)
                        if strikes >= 4:
                            # Kẹt vách sâu (vd sau khi bắt thú bị kẹt phía sau vách đá) -> tìm điểm tuyến gần nhất có đường thông thoáng!
                            best_los_i = None
                            best_los_d = 1e18
                            for cand_i, cpt in enumerate(rt_pts):
                                if cand_i == st_r["idx"]:
                                    continue
                                cd_i = math.hypot(float(cpt["x"]) - fx, float(cpt["y"]) - fy)
                                if mid_farm <= 0 or self._nav_grid.has_line_of_sight(mid_farm, fx, fy, float(cpt["x"]), float(cpt["y"]), portals_f):
                                    if cd_i < best_los_d:
                                        best_los_d = cd_i
                                        best_los_i = cand_i
                            if best_los_i is not None:
                                st_r["idx"] = best_los_i
                                st_r["tx"] = float(rt_pts[best_los_i]["x"])
                                st_r["ty"] = float(rt_pts[best_los_i]["y"])
                                st_r["wall_strikes"] = 0
                                st_r["sidestep_until"] = 0.0
                                st_r["move_start_ts"] = now
                            else:
                                _advance_route_point()
                            return True
                        # CHỈ đảo hướng lách khi ĐANG lách mà vẫn bị kẹt (không tự đảo liên tục gây giật trái-phải dọc tường!)
                        in_ss_now = now < float(st_r.get("sidestep_until", 0.0))
                        sdir_r = int(st_r.get("sidestep_dir", 1) or 1)
                        if in_ss_now:
                            sdir_r = -sdir_r
                        st_r["sidestep_dir"] = sdir_r
                        # Trượt hẳn dọc mép tường (±85° trong 1.6s) để đi vòng thoát hẳn đầu tường!
                        ang_ss_save = math.atan2(rdy, rdx) + sdir_r * (math.pi * 85.0 / 180.0)
                        st_r["sidestep_vec"] = (math.cos(ang_ss_save) * 260.0, math.sin(ang_ss_save) * 260.0)
                        st_r["sidestep_until"] = now + 1.60

                    if (now - float(st_r.get("move_start_ts", now))) >= 20.0:
                        _advance_route_point()
                        return True

                    in_sidestep_r = now < float(st_r.get("sidestep_until", 0.0))
                    if in_sidestep_r:
                        ss_vec = st_r.get("sidestep_vec")
                        if ss_vec is not None:
                            raw_rvx, raw_rvy = float(ss_vec[0]), float(ss_vec[1])
                        else:
                            sdir_r = int(st_r.get("sidestep_dir", 1) or 1)
                            ang_ss = math.atan2(rdy, rdx) + sdir_r * (math.pi * 85.0 / 180.0)
                            raw_rvx, raw_rvy = math.cos(ang_ss) * 260.0, math.sin(ang_ss) * 260.0
                    elif mid_farm > 0 and rdist > 140.0 and not self._nav_grid.has_line_of_sight(mid_farm, fx, fy, tx_r, ty_r, portals_f):
                        wp_r = self._nav_grid.find_next_waypoint(mid_farm, fx, fy, tx_r, ty_r, portals=portals_f, max_nodes=1500)
                        raw_rvx, raw_rvy = (wp_r[0] - fx, wp_r[1] - fy) if wp_r is not None else (rdx, rdy)
                    else:
                        # Pure Pursuit bo cua mượt: khi sắp tới điểm (<= 320px), trộn nhẹ 25% hướng điểm kế tiếp
                        if fly_by_mode and rdist <= 320.0 and len(rt_pts) >= 2:
                            nxt_preview = (st_r["idx"] + 1) % len(rt_pts)
                            nx_p = float(rt_pts[nxt_preview]["x"]) - fx
                            ny_p = float(rt_pts[nxt_preview]["y"]) - fy
                            nlen = max(1.0, math.hypot(nx_p, ny_p))
                            dlen = max(1.0, rdist)
                            raw_rvx = (rdx / dlen) * 0.75 + (nx_p / nlen) * 0.25
                            raw_rvy = (rdy / dlen) * 0.75 + (ny_p / nlen) * 0.25
                        else:
                            raw_rvx, raw_rvy = rdx, rdy

                    fvx_r, fvy_r = self._steer_avoid_portals(slot_key, fx, fy, raw_rvx, raw_rvy)
                    flen_r = max(1.0, math.hypot(fvx_r, fvy_r))
                    fux_r, fuy_r = fvx_r / flen_r, fvy_r / flen_r
                    self._farm_heading[slot_key] = (fux_r, fuy_r)

                    slot.set_move_keys_bg(
                        up=(fuy_r < -0.22),
                        down=(fuy_r > 0.22),
                        left=(fux_r < -0.22),
                        right=(fux_r > 0.22),
                    )
                    self._boss_moving[slot_key] = True

                    # Dash liên tục (nhịp 1.05..1.35s giống đánh tay ~44 lần/phút) khi đường thoáng & xa cổng/truyền tống trận!
                    dash_land_x = fx + fux_r * 192.0
                    dash_land_y = fy + fuy_r * 192.0
                    tele_d = self._map_tele_pads.get(mid_farm) if mid_farm > 0 else None
                    dash_near_tele = tele_d is not None and math.hypot(dash_land_x - tele_d[0], dash_land_y - tele_d[1]) <= 210.0
                    has_rdash_los = (mid_farm <= 0) or self._nav_grid.is_dash_path_clear(
                        mid_farm, fx, fy, fux_r, fuy_r, 200.0, portals=portals_f
                    )
                    recently_hit_wall = in_sidestep_r or ((now - float(st_r.get("wall_hit_ts", 0.0))) < 1.8)
                    if (
                        not recently_hit_wall
                        and not dash_near_tele
                        and rdist >= 200.0
                        and (now - self._farm_last_dash_ts.get(slot_key, 0.0)) >= 1.15
                        and self._is_farm_dash_safe(slot_key, fx, fy, fux_r, fuy_r)
                        and has_rdash_los
                    ):
                        self._farm_last_dash_ts[slot_key] = now
                        slot.tap_dash_bg()
                    return True
                else:
                    # Đang chọn chế độ 'Chạy bãi' nhưng map hiện tại CHƯA có sơ đồ (>= 2 điểm):
                    # TUYỆT ĐỐI không rơi xuống Farm quái tự do! Đứng yên chờ (vẫn giữ nút bật để về đúng map sẽ tự chạy lại).
                    if self._boss_moving.get(slot_key, False):
                        self._boss_moving[slot_key] = False
                        slot.release_all_move_keys()
                    if mid_farm >= 0 and (now - self._route_no_map_log_ts.get(slot_key, 0.0)) >= 60.0:
                        self._route_no_map_log_ts[slot_key] = now
                        m_nm_log = (ch_f.map_name if ch_f else "") or MAP_ID_TO_NAME.get(mid_farm, f"Map #{mid_farm}")
                        self._log_activity(
                            slot.display_name,
                            f"📍 '{m_nm_log}' chưa có sơ đồ Chạy bãi -> tạm chờ (tự chạy lại khi vào map đã lưu sơ đồ).",
                        )
                    return True

            if all_mobs:
                visited = self._farm_visited.setdefault(slot_key, {})
                for old_eid in [k for k, exp in visited.items() if now >= exp]:
                    visited.pop(old_eid, None)

                by_eid = {int(m["eid"]): m for m in all_mobs}
                cur_eid = self._farm_target_eid.get(slot_key, 0)

                mid_farm = int(ch_f.map_id) if (ch_f is not None and ch_f.map_id > 0) else -1
                # LOGIC XOAY VÒNG PACK TỐI ƯU EXP/PHÚT:
                # - Nếu quanh nhân vật (<= 360px) chỉ còn <= 2 con quái lẻ (dễ bị kẹt chờ bãi spawn lại):
                #   tìm ngay pack lớn (>= 4 quái trong cụm 280px) ở khoảng 360..1550px (ưu tiên mạnh đường thẳng thông thoáng!)
                #   để bỏ quái lẻ, chuyển thẳng sang pack lớn kế tiếp!
                pack_target_eid = 0
                local_360 = [m for m in all_mobs if math.hypot(float(m["x"]) - fx, float(m["y"]) - fy) <= 360.0]
                if len(local_360) <= 2:
                    cand_far = [
                        m for m in all_mobs
                        if int(m["eid"]) not in visited
                        and 360.0 < math.hypot(float(m["x"]) - fx, float(m["y"]) - fy) <= 1550.0
                    ]
                    if len(cand_far) >= 4:
                        best_pack_score = 1e9
                        for fm in cand_far:
                            fmx, fmy = float(fm["x"]), float(fm["y"])
                            p_cnt = sum(1 for om in all_mobs if math.hypot(float(om["x"]) - fmx, float(om["y"]) - fmy) <= 280.0)
                            if p_cnt >= 4:
                                p_dist = math.hypot(fmx - fx, fmy - fy)
                                has_los = (mid_farm <= 0) or self._nav_grid.has_line_of_sight(mid_farm, fx, fy, fmx, fmy, portals_f)
                                # Pack không có đường thẳng chỉ nhận khi tương đối gần (<= 1050px) để tránh chạy vòng tường quá xa!
                                if (not has_los) and p_dist > 1050.0:
                                    continue
                                los_bonus = 260.0 if has_los else 0.0
                                p_score = p_dist - p_cnt * 60.0 - los_bonus
                                if p_score < best_pack_score:
                                    best_pack_score = p_score
                                    pack_target_eid = int(fm["eid"])

                # Nếu đang bị giữ bởi 1-2 con quái lẻ (<= 360px) mà đã thấy pack lớn ngon kế bên -> bỏ quái lẻ lao sang pack ngay!
                if pack_target_eid > 0:
                    if cur_eid in by_eid:
                        cm_cur = by_eid[cur_eid]
                        if math.hypot(float(cm_cur["x"]) - fx, float(cm_cur["y"]) - fy) <= 360.0:
                            cur_eid = pack_target_eid
                            self._farm_target_eid[slot_key] = cur_eid
                    else:
                        cur_eid = pack_target_eid
                        self._farm_target_eid[slot_key] = cur_eid

                # Vừa chạm vào quái hiện tại (<= 95px) -> lập tức đánh dấu đã chạm và nối thẳng sang quái khác trong CÙNG tick (không khựng!)
                if cur_eid in by_eid:
                    cm = by_eid[cur_eid]
                    if math.hypot(float(cm["x"]) - fx, float(cm["y"]) - fy) <= 95.0:
                        visited[cur_eid] = now + 2.4
                        cur_eid = 0

                # Đánh dấu các quái vừa lướt sát (<= 72px) nếu còn quái khác để tiếp tục nối vòng mượt
                if len(all_mobs) >= 2:
                    for m in all_mobs:
                        meid = int(m["eid"])
                        if meid != cur_eid and math.hypot(float(m["x"]) - fx, float(m["y"]) - fy) <= 72.0:
                            visited[meid] = max(visited.get(meid, 0.0), now + 1.8)

                # ĐANG Ở TRONG BÃI QUÁI ĐÔNG (>= 3 quái trong 360px) & đang xả chiêu:
                # Nhả WASD để Tự đánh (H) xả combo clear bãi mượt mà, không kéo lệch khỏi tâm bãi!
                last_atk_f = self._farm_last_atk.get(slot_key)
                recently_attacking = (last_atk_f is not None) and ((now - float(last_atk_f[0])) <= 2.4)
                if len(local_360) >= 3 and recently_attacking:
                    if self._boss_moving.get(slot_key, False):
                        self._boss_moving[slot_key] = False
                        slot.release_all_move_keys()
                    self._farm_stuck[slot_key] = (fx, fy, now)
                    return True

                # Chống vướng tường bằng KPM2 NavGrid A* + WASD (0 click chuột!):
                fst = self._farm_stuck.get(slot_key)
                if fst is None or math.hypot(fx - fst[0], fy - fst[1]) > 16.0:
                    self._farm_stuck[slot_key] = (fx, fy, now)
                elif now - fst[2] >= 0.65:
                    if cur_eid:
                        visited[cur_eid] = now + 25.0
                        cur_eid = 0
                    self._farm_dir[slot_key] = -self._farm_dir.get(slot_key, 1)
                    self._farm_stuck[slot_key] = (fx, fy, now)

                # Nếu chưa có mục tiêu hoặc mục tiêu đã chết / vừa chạm -> chọn ngay mục tiêu kế tiếp
                if cur_eid not in by_eid or cur_eid in visited:
                    if pack_target_eid > 0 and pack_target_eid in by_eid and pack_target_eid not in visited:
                        cur_eid = pack_target_eid
                    else:
                        near_pool = [m for m in all_mobs if math.hypot(float(m["x"]) - fx, float(m["y"]) - fy) <= 640.0]
                        work_mobs = near_pool if near_pool else all_mobs
                        hux, huy = self._farm_heading.get(slot_key, (0.0, 0.0))
                        unvisited = [m for m in work_mobs if int(m["eid"]) not in visited]
                        pool = unvisited if unvisited else work_mobs
                        if unvisited:
                            def _mob_score(m: dict) -> float:
                                mx_s, my_s = float(m["x"]), float(m["y"])
                                dx_m = mx_s - fx
                                dy_m = my_s - fy
                                d_m = math.hypot(dx_m, dy_m)
                                # Thưởng cùng chiều (-38px) và thưởng mạnh (-240px) cho quái thông đường 100% (không sau tường!)
                                align = ((dx_m * hux + dy_m * huy) / max(1.0, d_m)) if (hux or huy) else 0.0
                                los_b = (
                                    240.0
                                    if (mid_farm <= 0 or d_m <= 130.0 or self._nav_grid.has_line_of_sight(mid_farm, fx, fy, mx_s, my_s, portals_f))
                                    else 0.0
                                )
                                return d_m - 38.0 * align - los_b
                            best_m = min(pool, key=_mob_score)
                        else:
                            best_m = min(pool, key=lambda m: visited.get(int(m["eid"]), 0.0))
                        cur_eid = int(best_m["eid"])
                    self._farm_target_eid[slot_key] = cur_eid

                tm = by_eid[cur_eid]
                tx_m, ty_m = float(tm["x"]), float(tm["y"])
                mdx, mdy = tx_m - fx, ty_m - fy
                mdist = math.hypot(mdx, mdy)
                live_mobs = all_mobs

                if len(live_mobs) == 1 and mdist < 115.0:
                    if now >= self._farm_next_flip.get(slot_key, 0.0):
                        self._farm_dir[slot_key] = -self._farm_dir.get(slot_key, 1)
                        self._farm_next_flip[slot_key] = now + random.uniform(1.2, 1.8)
                    fdir = self._farm_dir.get(slot_key, 1)
                    ux_m = mdx / max(1.0, mdist)
                    uy_m = mdy / max(1.0, mdist)
                    radial_pull = max(-0.65, min(0.75, (mdist - 105.0) / 50.0))
                    raw_vx = (-uy_m * fdir + ux_m * radial_pull) * 120.0
                    raw_vy = (ux_m * fdir + uy_m * radial_pull) * 120.0
                else:
                    # 100% KPM2 NavGrid Weighted A* + WASD (tuyệt đối KHÔNG dùng click chuột mặt đất!)
                    if mid_farm > 0 and mdist > 130.0:
                        wp_farm = self._nav_grid.find_next_waypoint(mid_farm, fx, fy, tx_m, ty_m, portals=portals_f, max_nodes=1400)
                        if wp_farm is None:
                            visited[cur_eid] = now + 25.0
                            self._farm_target_eid[slot_key] = 0
                            return True
                        raw_vx, raw_vy = wp_farm[0] - fx, wp_farm[1] - fy
                    else:
                        raw_vx, raw_vy = mdx, mdy

                fvx, fvy = self._steer_avoid_portals(slot_key, fx, fy, raw_vx, raw_vy)
                flen = max(1.0, math.hypot(fvx, fvy))
                fux, fuy = fvx / flen, fvy / flen
                self._farm_heading[slot_key] = (fux, fuy)

                # Đã tới sát bãi mới (<= 210px, >= 2 quái) -> nhả WASD để Tự đánh (H) xả combo mượt!
                if mdist <= 210.0 and len(local_360) >= 2:
                    if self._boss_moving.get(slot_key, False):
                        self._boss_moving[slot_key] = False
                        slot.release_all_move_keys()
                else:
                    slot.set_move_keys_bg(
                        up=(fuy < -0.22),
                        down=(fuy > 0.22),
                        left=(fux < -0.22),
                        right=(fux > 0.22),
                    )
                    self._boss_moving[slot_key] = True

                # Chỉ Dash khi đường thẳng 220px phía trước thông thoáng 100% theo KPM2 (không Dash đâm tường!)
                has_dash_los = (mid_farm <= 0) or self._nav_grid.is_dash_path_clear(
                    mid_farm, fx, fy, fux, fuy, 220.0, portals=portals_f
                )
                if (
                    mdist >= 150.0
                    and (now - self._farm_last_dash_ts.get(slot_key, 0.0)) >= 2.0
                    and self._is_farm_dash_safe(slot_key, fx, fy, fux, fuy)
                    and has_dash_los
                ):
                    self._farm_last_dash_ts[slot_key] = now
                    slot.tap_dash_bg()
                return True

            # Dự phòng (nếu chưa có gói 0x46): dao động ngay lập tức theo hướng đánh SEND 0x0a (không đợi 0.28s)
            atk = self._farm_last_atk.get(slot_key)
            if atk is not None and (now - atk[0]) <= 1.35:
                self._farm_engaged_until[slot_key] = now + 1.40
                if slot_key not in self._farm_anchor:
                    adx, ady = atk[3], atk[4]
                    alen = math.hypot(adx, ady)
                    if alen > 0.15:
                        self._farm_anchor[slot_key] = (fx + (adx / alen) * 95.0, fy + (ady / alen) * 95.0)
                    else:
                        self._farm_anchor[slot_key] = (fx + 80.0, fy)

                ax_m, ay_m = self._farm_anchor.get(slot_key, (fx + 80.0, fy))
                mdx = ax_m - fx
                mdy = ay_m - fy
                mdist = math.hypot(mdx, mdy)
                if mdist > 260.0:
                    self._farm_anchor[slot_key] = (fx + 80.0, fy)
                    ax_m, ay_m = fx + 80.0, fy
                    mdx, mdy, mdist = 80.0, 0.0, 80.0

                fst = self._farm_stuck.get(slot_key)
                if fst is None or math.hypot(fx - fst[0], fy - fst[1]) > 16.0:
                    self._farm_stuck[slot_key] = (fx, fy, now)
                elif now - fst[2] >= 0.35:
                    self._farm_dir[slot_key] = -self._farm_dir.get(slot_key, 1)
                    self._farm_stuck[slot_key] = (fx, fy, now)

                if now >= self._farm_next_flip.get(slot_key, 0.0):
                    self._farm_dir[slot_key] = -self._farm_dir.get(slot_key, 1)
                    self._farm_next_flip[slot_key] = now + random.uniform(0.95, 1.45)

                fdir = self._farm_dir.get(slot_key, 1)
                ux_m = mdx / max(1.0, mdist)
                uy_m = mdy / max(1.0, mdist)
                tx_m = -uy_m * fdir
                ty_m = ux_m * fdir
                radial_pull = max(-0.70, min(0.75, (mdist - 100.0) / 55.0))
                fvx, fvy = self._steer_avoid_portals(
                    slot_key, fx, fy, (tx_m + ux_m * radial_pull) * 110.0, (ty_m + uy_m * radial_pull) * 110.0
                )
                flen = max(1.0, math.hypot(fvx, fvy))
                fux, fuy = fvx / flen, fvy / flen
                slot.set_move_keys_bg(
                    up=(fuy < -0.25),
                    down=(fuy > 0.25),
                    left=(fux < -0.25),
                    right=(fux > 0.25),
                )
                self._boss_moving[slot_key] = True
                return True
            else:
                self._farm_engaged_until.pop(slot_key, None)
                self._farm_anchor.pop(slot_key, None)
                self._farm_still_ref.pop(slot_key, None)
                self._farm_target_eid.pop(slot_key, None)

        # Không còn mục tiêu né / sự kiện / nhặt / theo Boss / farm quái -> thả sạch phím nếu trước đó đang di chuyển
        if (not following_now) and self._boss_moving.get(slot_key, False):
            self._boss_moving[slot_key] = False
            slot.release_all_move_keys()
        return False
