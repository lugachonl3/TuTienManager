from diag_logger import log_suppressed
import base64
import heapq
import json
import math
import os
import threading
import time
import zlib
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from compute_worker import get_compute_worker

TILE_SIZE = 64
_BLOCKED_CONFIRM = 2  # số lần chạm tường tối thiểu để xác nhận ô vật cản
_MAX_BLOCKED_CONF = 8
_PORTAL_AVOID_R = 145.0  # (~2.2 ô, đủ né hitbox cổng ~90px mà không bít lối đi hẹp nhờ đã có KPM2)
_SAVE_INTERVAL_SEC = 35.0
_MAX_WALKABLE_PER_MAP = 8000
_MAX_BLOCKED_PER_MAP = 2500

# 8 hướng láng giềng A* (dx, dy, cost)
_DIRS_8 = (
    (1, 0, 1.0),
    (-1, 0, 1.0),
    (0, 1, 1.0),
    (0, -1, 1.0),
    (1, 1, 1.4142),
    (1, -1, 1.4142),
    (-1, 1, 1.4142),
    (-1, -1, 1.4142),
)


class NavGridManager:
    """
    Bản đồ lưới tự học (64x64px) theo từng map_id:
    - Tự học ô thông thoáng (walkable) từ tọa độ nhân vật & quái sống (RECV 0x46).
    - Tự học ô vật cản/tường (blocked) khi nhân vật trượt viền hoặc bị kẹp trục khi đang di chuyển.
    - Chiếu tia đường thẳng (Line-of-Sight) + tìm đường A* siêu nhẹ (<0.5ms) có kéo thẳng dây (string-pulling)
      và đẩy nhẹ cách tường 1 ô để Farm Quái / Farm Pack không còn cạ sườn hay đâm tường!
    """

    def __init__(self, storage_path: Optional[Path] = None) -> None:
        if storage_path is None:
            storage_path = Path(__file__).resolve().parent.parent / "memory" / "nav_grid.json"
        self._path = storage_path
        self._walkable: Dict[int, Set[Tuple[int, int]]] = {}
        self._blocked: Dict[int, Dict[Tuple[int, int], int]] = {}
        self._static_maps: Dict[int, Tuple[int, int, bytes]] = {}  # map_id -> (w, h, wall_bitmask_bytes)
        self._path_cache: Dict[Tuple[int, Tuple[int, int], Tuple[int, int], int], Tuple[float, Optional[List[Tuple[int, int]]], Optional[float]]] = {}
        self._lock = threading.RLock()
        self._dirty: bool = False
        self._last_save_ts: float = time.monotonic()
        self._load()
        self.reload_static_maps()

    def reload_static_maps(self) -> int:
        """Nạp lưới tường tĩnh KPM2 từ memory/knowledge/static_maps.json (<15ms cho toàn bộ 95+ map)."""
        smap_path = self._path.parent / "knowledge" / "static_maps.json"
        if not smap_path.is_file():
            return 0
        try:
            raw = json.loads(smap_path.read_text(encoding="utf-8"))
            maps = raw.get("maps") if isinstance(raw, dict) else None
            if not isinstance(maps, dict):
                return 0
            loaded: Dict[int, Tuple[int, int, bytes]] = {}
            for k_mid, rec in maps.items():
                if not isinstance(rec, dict):
                    continue
                mid = int(k_mid)
                w = int(rec.get("w", 0) or 0)
                h = int(rec.get("h", 0) or 0)
                z64 = str(rec.get("walls_z64") or "")
                if w > 0 and h > 0 and z64:
                    bits = zlib.decompress(base64.b64decode(z64))
                    loaded[mid] = (w, h, bits)
            self._static_maps = loaded
            return len(loaded)
        except Exception:
            return 0

    def _is_static_blocked(self, map_id: int, tx: int, ty: int) -> bool:
        sm = self._static_maps.get(map_id)
        if sm is None:
            return False
        w, h, bits = sm
        if tx < 0 or ty < 0 or tx >= w or ty >= h:
            return True
        idx = ty * w + tx
        byte_i = idx >> 3
        if byte_i >= len(bits):
            return False
        return bool((bits[byte_i] >> (idx & 7)) & 1)

    def _load(self) -> None:
        try:
            if not self._path.is_file():
                return
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return
            for k_mid, rec in raw.items():
                if not isinstance(rec, dict):
                    continue
                mid = int(k_mid)
                wset: Set[Tuple[int, int]] = set()
                for pt in rec.get("w") or []:
                    if isinstance(pt, (list, tuple)) and len(pt) == 2:
                        wset.add((int(pt[0]), int(pt[1])))
                bmap: Dict[Tuple[int, int], int] = {}
                for pt in rec.get("b") or []:
                    if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                        c = int(pt[2]) if len(pt) >= 3 else _BLOCKED_CONFIRM
                        bmap[(int(pt[0]), int(pt[1]))] = max(1, min(_MAX_BLOCKED_CONF, c))
                if wset:
                    self._walkable[mid] = wset
                if bmap:
                    self._blocked[mid] = bmap
        except Exception as _exc:
            log_suppressed('nav_grid._load', _exc)

    def save(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and (not self._dirty or (now - self._last_save_ts) < _SAVE_INTERVAL_SEC):
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            out: Dict[str, dict] = {}
            all_mids = set(self._walkable.keys()) | set(self._blocked.keys())
            for mid in sorted(all_mids):
                wset = self._walkable.get(mid) or set()
                bmap = self._blocked.get(mid) or {}
                # Chỉ lưu các ô blocked đã xác nhận (>= _BLOCKED_CONFIRM)
                b_list = [
                    [tx, ty, c]
                    for (tx, ty), c in list(bmap.items())[:_MAX_BLOCKED_PER_MAP]
                    if c >= _BLOCKED_CONFIRM
                ]
                w_list = [[tx, ty] for tx, ty in list(wset)[:_MAX_WALKABLE_PER_MAP]]
                if w_list or b_list:
                    out[str(mid)] = {"w": w_list, "b": b_list}
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
            os.replace(str(tmp), str(self._path))
            self._dirty = False
            self._last_save_ts = now
        except Exception as _exc:
            log_suppressed('nav_grid.save', _exc)

    @staticmethod
    def _to_tile(x: float, y: float) -> Tuple[int, int]:
        return int(x) // TILE_SIZE, int(y) // TILE_SIZE

    @staticmethod
    def _tile_center(tx: int, ty: int) -> Tuple[float, float]:
        return tx * TILE_SIZE + 32.0, ty * TILE_SIZE + 32.0

    def record_walk(self, map_id: int, px: float, py: float) -> None:
        """Ghi nhận nhân vật vừa đi thực tế lên tọa độ (px, py) -> chắc chắn đi được."""
        if map_id <= 0 or (px <= 0 and py <= 0):
            return
        tile = self._to_tile(px, py)
        wset = self._walkable.setdefault(map_id, set())
        if tile not in wset:
            if len(wset) < _MAX_WALKABLE_PER_MAP:
                wset.add(tile)
                self._dirty = True
        bmap = self._blocked.get(map_id)
        if bmap and tile in bmap:
            # Nhân vật đã bước thực tế lên ô này -> giảm/gỡ đánh dấu vật cản!
            if bmap[tile] <= 2:
                bmap.pop(tile, None)
            else:
                bmap[tile] -= 1
            self._dirty = True
        self.save(force=False)

    def record_mobs(self, map_id: int, mobs: List[dict]) -> None:
        """Ghi nhận các ô có quái sống đang đứng (RECV 0x46) -> chắc chắn là ô đi được."""
        if map_id <= 0 or not mobs:
            return
        wset = self._walkable.setdefault(map_id, set())
        if len(wset) >= _MAX_WALKABLE_PER_MAP:
            return
        bmap = self._blocked.get(map_id)
        added = False
        for m in mobs:
            mx = float(m.get("x", 0.0) or 0.0)
            my = float(m.get("y", 0.0) or 0.0)
            if mx <= 0.0 and my <= 0.0:
                continue
            tile = self._to_tile(mx, my)
            if tile not in wset:
                wset.add(tile)
                added = True
            if bmap and tile in bmap and bmap[tile] <= 2:
                bmap.pop(tile, None)
                added = True
        if added:
            self._dirty = True

    def record_wall_contact(
        self,
        map_id: int,
        prev_x: float,
        prev_y: float,
        cur_x: float,
        cur_y: float,
        moving: bool,
        cmd_ux: float,
        cmd_uy: float,
    ) -> None:
        """
        Phát hiện va chạm tường/đá theo thời gian thực:
        Khi đang ra lệnh chạy theo hướng (cmd_ux, cmd_uy) và moving=True nhưng 1 trục bị kẹp cứng (<= 2px),
        đánh dấu ô kề ngay trước mặt theo trục bị kẹp là ô vật cản (blocked).
        """
        if map_id <= 0 or not moving or (cur_x <= 0 and cur_y <= 0):
            return
        dx = abs(cur_x - prev_x)
        dy = abs(cur_y - prev_y)
        cur_tile = self._to_tile(cur_x, cur_y)
        wset = self._walkable.get(map_id) or set()
        bmap = self._blocked.setdefault(map_id, {})

        def _mark_blk(tx: int, ty: int) -> None:
            t = (tx, ty)
            if t == cur_tile:
                return
            if len(bmap) >= _MAX_BLOCKED_PER_MAP and t not in bmap:
                return
            new_c = min(_MAX_BLOCKED_CONF, bmap.get(t, 0) + 1)
            # Nếu ô từng nằm trong wset (do quái/người sượt mép ô 64px) nhưng bị kẹp tường >= 3 lần -> vẫn xác nhận là tường & gỡ khỏi wset!
            if t in wset:
                if new_c >= 3:
                    wset.discard(t)
                    bmap[t] = new_c
                    self._dirty = True
                else:
                    bmap[t] = new_c
                return
            bmap[t] = new_c
            self._dirty = True

        # Bị kẹp trục X (tường dọc bên trái/phải)
        if abs(cmd_ux) >= 0.38 and dx <= 2.0:
            bx = cur_x + (38.0 if cmd_ux > 0 else -38.0)
            _mark_blk(*self._to_tile(bx, cur_y))
        # Bị kẹp trục Y (tường ngang bên trên/dưới)
        if abs(cmd_uy) >= 0.38 and dy <= 2.0:
            by = cur_y + (38.0 if cmd_uy > 0 else -38.0)
            _mark_blk(*self._to_tile(cur_x, by))

    def is_tile_blocked(
        self,
        map_id: int,
        tx: int,
        ty: int,
        portals: Optional[List[Tuple[int, int]]] = None,
    ) -> bool:
        if map_id in self._static_maps:
            if self._is_static_blocked(map_id, tx, ty):
                return True
        else:
            bmap = self._blocked.get(map_id)
            if bmap and bmap.get((tx, ty), 0) >= _BLOCKED_CONFIRM:
                return True
        if portals:
            cx, cy = self._tile_center(tx, ty)
            for px, py in portals:
                if (cx - px) * (cx - px) + (cy - py) * (cy - py) <= (_PORTAL_AVOID_R * _PORTAL_AVOID_R):
                    return True
        return False

    def _snap_to_walkable(
        self,
        map_id: int,
        tx: int,
        ty: int,
        portals: Optional[List[Tuple[int, int]]] = None,
        max_r: int = 3,
    ) -> Optional[Tuple[int, int]]:
        """Nếu ô đích nằm trên mép tường/vật cản, tự tìm ô đi được gần nhất trong bán kính 1..max_r ô."""
        if not self.is_tile_blocked(map_id, tx, ty, portals):
            return (tx, ty)
        for r in range(1, max_r + 1):
            best: Optional[Tuple[int, int]] = None
            best_d2 = 1e9
            for dx in range(-r, r + 1):
                for dy in range(-r, r + 1):
                    if max(abs(dx), abs(dy)) != r:
                        continue
                    nx, ny = tx + dx, ty + dy
                    if not self.is_tile_blocked(map_id, nx, ny, portals):
                        d2 = dx * dx + dy * dy
                        if d2 < best_d2:
                            best_d2 = d2
                            best = (nx, ny)
            if best is not None:
                return best
        return None

    def has_line_of_sight(
        self,
        map_id: int,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        portals: Optional[List[Tuple[int, int]]] = None,
        clearance_px: float = 0.0,
    ) -> bool:
        """Chiếu tia đường thẳng từ (x0, y0) -> (x1, y1) bước 32px: trả False nếu vướng ô tường hoặc vùng cấm Cổng.
        Nếu clearance_px > 0 (dùng khi kéo thẳng dây A*), kiểm tra thêm ±clearance_px hai bên để không cắt cạ góc tường."""
        dist = math.hypot(x1 - x0, y1 - y0)
        if dist <= 48.0:
            return True
        bmap = self._blocked.get(map_id)
        if not bmap and not portals and (map_id not in self._static_maps):
            return True
        steps = max(2, int(dist // 32.0))
        start_tile = self._to_tile(x0, y0)
        end_tile = self._to_tile(x1, y1)
        px_off = -(y1 - y0) / dist * clearance_px if clearance_px > 0.0 else 0.0
        py_off = (x1 - x0) / dist * clearance_px if clearance_px > 0.0 else 0.0
        for i in range(1, steps):
            f = i / float(steps)
            sx = x0 + (x1 - x0) * f
            sy = y0 + (y1 - y0) * f
            st = self._to_tile(sx, sy)
            if st != start_tile and st != end_tile:
                if self.is_tile_blocked(map_id, st[0], st[1], portals):
                    return False
            if clearance_px > 0.0:
                for sgn in (1.0, -1.0):
                    st2 = self._to_tile(sx + px_off * sgn, sy + py_off * sgn)
                    if st2 != start_tile and st2 != end_tile:
                        if self.is_tile_blocked(map_id, st2[0], st2[1], portals):
                            return False
        return True

    def is_dash_path_clear(
        self,
        map_id: int,
        fx: float,
        fy: float,
        ux: float,
        uy: float,
        dist: float = 220.0,
        portals: Optional[List[Tuple[int, int]]] = None,
    ) -> bool:
        """Kiểm tra tia Dash (220px có đệm an toàn ngoài tầm lướt 192px) không đâm vào ô vật cản hay Cổng dịch chuyển."""
        return self.has_line_of_sight(map_id, fx, fy, fx + ux * dist, fy + uy * dist, portals=portals)

    def _plan_path_tiles(
        self,
        map_id: int,
        s_tile: Tuple[int, int],
        g_tile: Tuple[int, int],
        portals: Optional[List[Tuple[int, int]]] = None,
        max_nodes: int = 4500,
    ) -> Tuple[Optional[List[Tuple[int, int]]], Optional[float]]:
        """Weighted A* 8 hướng trên lưới 64x64px có cache 0.45s: trả (path_tiles, path_dist_px) hoặc (None, None) nếu không thể tới."""
        now = time.monotonic()
        p_cnt = len(portals) if portals else 0
        ckey = (map_id, s_tile, g_tile, p_cnt)
        with self._lock:
            cached = self._path_cache.get(ckey)
        if cached is not None and (now - cached[0]) <= 0.45:
            return cached[1], cached[2]

        # Nếu ô đích nằm trên tường/mép nước -> tự dịch sang ô đi được gần nhất (<= 3 ô)
        eff_goal = self._snap_to_walkable(map_id, g_tile[0], g_tile[1], portals=portals, max_r=3)
        if eff_goal is None:
            with self._lock:
                self._path_cache[ckey] = (now, None, None)
            return None, None
        if s_tile == eff_goal:
            return [eff_goal], 0.0

        has_static = map_id in self._static_maps
        bmap = None if has_static else (self._blocked.get(map_id) or {})
        wset = None if has_static else (self._walkable.get(map_id) or set())

        def _h(a: Tuple[int, int], b: Tuple[int, int]) -> float:
            dx = abs(a[0] - b[0])
            dy = abs(a[1] - b[1])
            return (dx + dy) + (1.4142 - 2.0) * min(dx, dy)

        open_heap: List[Tuple[float, float, Tuple[int, int]]] = []
        heapq.heappush(open_heap, (_h(s_tile, eff_goal) * 1.25, 0.0, s_tile))
        g_score: Dict[Tuple[int, int], float] = {s_tile: 0.0}
        came_from: Dict[Tuple[int, int], Tuple[int, int]] = {}
        closed: Set[Tuple[int, int]] = set()
        expanded = 0
        reached = False

        while open_heap and expanded < max_nodes:
            _, cur_g, cur = heapq.heappop(open_heap)
            if cur in closed:
                continue
            closed.add(cur)
            expanded += 1
            if cur == eff_goal:
                reached = True
                break

            cx_t, cy_t = cur
            for ddx, ddy, base_c in _DIRS_8:
                nt = (cx_t + ddx, cy_t + ddy)
                if nt in closed:
                    continue
                if nt != eff_goal and self.is_tile_blocked(map_id, nt[0], nt[1], portals):
                    continue
                if ddx != 0 and ddy != 0:
                    if (
                        self.is_tile_blocked(map_id, cx_t + ddx, cy_t, portals)
                        or self.is_tile_blocked(map_id, cx_t, cy_t + ddy, portals)
                    ):
                        continue
                if has_static:
                    step_c = base_c
                    if (
                        self._is_static_blocked(map_id, nt[0] + 1, nt[1])
                        or self._is_static_blocked(map_id, nt[0] - 1, nt[1])
                        or self._is_static_blocked(map_id, nt[0], nt[1] + 1)
                        or self._is_static_blocked(map_id, nt[0], nt[1] - 1)
                    ):
                        step_c += 0.35
                else:
                    step_c = base_c if (wset and nt in wset) else (base_c * 1.15)
                    if bmap and (
                        bmap.get((nt[0] + 1, nt[1]), 0) >= _BLOCKED_CONFIRM
                        or bmap.get((nt[0] - 1, nt[1]), 0) >= _BLOCKED_CONFIRM
                        or bmap.get((nt[0], nt[1] + 1), 0) >= _BLOCKED_CONFIRM
                        or bmap.get((nt[0], nt[1] - 1), 0) >= _BLOCKED_CONFIRM
                    ):
                        step_c += 0.45
                ng = cur_g + step_c
                if ng < g_score.get(nt, 1e18):
                    g_score[nt] = ng
                    came_from[nt] = cur
                    heapq.heappush(open_heap, (ng + _h(nt, eff_goal) * 1.25, ng, nt))

        with self._lock:
            if len(self._path_cache) > 256:
                self._path_cache.clear()

        if not reached:
            with self._lock:
                self._path_cache[ckey] = (now, None, None)
            return None, None

        path: List[Tuple[int, int]] = []
        node = eff_goal
        while node != s_tile and node in came_from:
            path.append(node)
            node = came_from[node]
        if not path:
            with self._lock:
                self._path_cache[ckey] = (now, None, None)
            return None, None
        path.reverse()
        # Tính tổng chiều dài thực tế theo pixel
        dist_px = 0.0
        px0, py0 = s_tile
        for px1, py1 in path:
            dist_px += (90.51 if (px1 != px0 and py1 != py0) else 64.0)
            px0, py0 = px1, py1
        with self._lock:
            self._path_cache[ckey] = (now, path, dist_px)
        return path, dist_px

    def prefetch_path_async(
        self,
        map_id: int,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        portals: Optional[List[Tuple[int, int]]] = None,
        max_nodes: int = 4500,
    ) -> bool:
        """Tính trước tuyến A* trên luồng nền (ComputeWorker) để cập nhật _path_cache mà không chặn UI Main Thread."""
        if self.has_line_of_sight(map_id, x0, y0, x1, y1, portals=portals, clearance_px=14.0):
            return False
        s_tile = self._to_tile(x0, y0)
        g_tile = self._to_tile(x1, y1)
        if s_tile == g_tile:
            return False
        p_copy = list(portals) if portals else None
        p_cnt = len(p_copy) if p_copy else 0
        ckey = (map_id, s_tile, g_tile, p_cnt)
        now = time.monotonic()
        with self._lock:
            cached = self._path_cache.get(ckey)
        if cached is not None and (now - cached[0]) <= 0.35:
            return False
        return get_compute_worker().submit_coalesced(
            f"nav_{map_id}",
            f"astar_{s_tile[0]}_{s_tile[1]}_{g_tile[0]}_{g_tile[1]}",
            self._plan_path_tiles,
            map_id,
            s_tile,
            g_tile,
            p_copy,
            max_nodes,
        )

    def estimate_path_cost(
        self,
        map_id: int,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        portals: Optional[List[Tuple[int, int]]] = None,
        max_nodes: int = 4500,
    ) -> Optional[float]:
        """Trả chiều dài đường đi thực tế (px) theo KPM2 A*, hoặc None nếu mục tiêu bị tường kín chặn không đi tới được."""
        if self.has_line_of_sight(map_id, x0, y0, x1, y1, portals=portals, clearance_px=14.0):
            return math.hypot(x1 - x0, y1 - y0)
        s_tile = self._to_tile(x0, y0)
        g_tile = self._to_tile(x1, y1)
        if s_tile == g_tile:
            return math.hypot(x1 - x0, y1 - y0)
        _, dist_px = self._plan_path_tiles(map_id, s_tile, g_tile, portals=portals, max_nodes=max_nodes)
        return dist_px

    def find_next_waypoint(
        self,
        map_id: int,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        portals: Optional[List[Tuple[int, int]]] = None,
        max_nodes: int = 4500,
    ) -> Optional[Tuple[float, float]]:
        """
        Tìm điểm rẽ (waypoint) mượt nhất từ (x0, y0) -> (x1, y1) bằng Weighted A* 8 hướng trên lưới 64x64px:
        - Nếu đường thẳng đã thông (có đệm ±14px tránh cạ góc tường) -> trả thẳng (x1, y1) (~0.02ms).
        - Nếu vướng tường/cổng -> chạy Weighted A* (cache 0.45s, max_nodes=4500) vòng qua góc tường,
          kéo thẳng dây (string-pulling) có đệm góc ±14px để không bao giờ cạ góc tường.
        - Trả None nếu mục tiêu bị bao kín hoàn toàn không có đường vòng.
        """
        if self.has_line_of_sight(map_id, x0, y0, x1, y1, portals=portals, clearance_px=14.0):
            return (x1, y1)

        s_tile = self._to_tile(x0, y0)
        g_tile = self._to_tile(x1, y1)
        if s_tile == g_tile:
            return (x1, y1)

        path, _ = self._plan_path_tiles(map_id, s_tile, g_tile, portals=portals, max_nodes=max_nodes)
        if not path:
            return None

        # Kéo thẳng dây (string-pulling) có đệm ±14px để tuyệt đối không cắt cạ góc tường!
        for pt in reversed(path):
            wx, wy = self._tile_center(pt[0], pt[1])
            if self.has_line_of_sight(map_id, x0, y0, wx, wy, portals=portals, clearance_px=14.0):
                return (wx, wy)
        return self._tile_center(path[0][0], path[0][1])

    def get_map_stats(self, map_id: int) -> Tuple[int, int]:
        w = len(self._walkable.get(map_id) or ())
        b = sum(1 for c in (self._blocked.get(map_id) or {}).values() if c >= _BLOCKED_CONFIRM)
        return w, b
