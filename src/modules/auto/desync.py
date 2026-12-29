"""Centralized Desync Engine mixin for AutoHelperModule (Giai Đoạn 3A)."""
from __future__ import annotations

import math
import random
import time
from typing import Any, Callable, Dict, List, Optional, Tuple


class DesyncMixin:
    _DESYNC_PRESETS: Dict[str, Dict[str, Any]] = {
        "off": {"react": (0.0, 0.0), "off": (0.0, 0.0), "dash": (0.0, 0.0), "stay": 0.0, "scan": (0.0, 0.0)},
        "light": {"react": (0.18, 0.65), "off": (25.0, 55.0), "dash": (0.15, 0.55), "stay": 1.2, "scan": (2.0, 4.5)},
        "medium": {"react": (0.30, 1.35), "off": (38.0, 88.0), "dash": (0.25, 1.05), "stay": 2.5, "scan": (3.0, 7.0)},
        "strong": {"react": (0.55, 2.10), "off": (55.0, 125.0), "dash": (0.45, 1.65), "stay": 3.8, "scan": (4.5, 9.5)},
    }


    def _desync_preset(self) -> Dict[str, Any]:
        lvl = str(self.cfg.get("desync_level", "medium") or "medium")
        return self._DESYNC_PRESETS.get(lvl, self._DESYNC_PRESETS["medium"])


    def _desync_peers_on_map(self, slot_key: str, map_id: int) -> List[str]:
        """Danh sách các acc đang cùng đứng trên `map_id` (và cùng kênh nếu đã biết kênh)."""
        mid = int(map_id)
        if mid < 0:
            return [slot_key]
        ch_me = self._slot_char.get(slot_key)
        my_ch = int(ch_me.channel) if ch_me is not None else 0
        peers: List[str] = []
        for sk, ch in list(self._slot_char.items()):
            if ch is None or int(ch.map_id) != mid:
                continue
            if my_ch > 0 and int(ch.channel) > 0 and int(ch.channel) != my_ch:
                continue
            peers.append(sk)
        if slot_key not in peers:
            peers.append(slot_key)
        peers.sort()
        return peers


    def _desync_is_active(self, slot_key: str, map_id: int) -> bool:
        if str(self.cfg.get("desync_level", "medium") or "medium") == "off":
            return False
        return len(self._desync_peers_on_map(slot_key, map_id)) >= 2


    def _desync_offset(self, slot_key: str, map_id: int, scope: str, max_r: float = 0.0) -> Tuple[float, float]:
        """Tản vị trí đứng riêng `(ox, oy)` theo từng acc & góc phần tư để không bao giờ đứng chồng khít 1 pixel."""
        if not self._desync_is_active(slot_key, map_id):
            return 0.0, 0.0
        now = time.monotonic()
        k = (slot_key, scope)
        cur = self._desync_offsets.get(k)
        if cur is not None and now < cur[2]:
            return cur[0], cur[1]
        p = self._desync_preset()
        r_min, r_max = float(p["off"][0]), float(p["off"][1])
        if max_r > 0.0:
            r_max = min(r_max, float(max_r))
            r_min = min(r_min, r_max * 0.6)
        if r_max <= 1.0:
            return 0.0, 0.0
        peers = self._desync_peers_on_map(slot_key, map_id)
        p_idx = peers.index(slot_key) if slot_key in peers else 0
        sector = (math.tau / max(2, len(peers))) * p_idx
        ang = sector + random.uniform(-0.55, 0.55)
        rad = random.uniform(r_min, r_max)
        ox, oy = math.cos(ang) * rad, math.sin(ang) * rad
        self._desync_offsets[k] = (ox, oy, now + random.uniform(18.0, 34.0))
        return ox, oy


    def _desync_reaction_ready(self, slot_key: str, map_id: int, target_sig: Any) -> bool:
        """Độ trễ phản xạ tự nhiên riêng từng acc khi xuất hiện mục tiêu/pha mới (Đội trưởng phản xạ ngay 0ms)."""
        if not self._desync_is_active(slot_key, map_id):
            return True
        if slot_key == self.get_leader_slot_key():
            return True
        now = time.monotonic()
        prev = self._desync_reactions.get(slot_key)
        if prev is None or prev[0] != target_sig:
            p = self._desync_preset()
            delay = random.uniform(float(p["react"][0]), float(p["react"][1]))
            self._desync_reactions[slot_key] = (target_sig, now + delay)
            return delay <= 0.0
        return now >= prev[1]


    def _desync_dash_ready(self, slot_key: str, map_id: int, base_cd: float = 1.45) -> bool:
        now = time.monotonic()
        if (now - self._boss_last_dash_ts.get(slot_key, 0.0)) < base_cd:
            return False
        if not self._desync_is_active(slot_key, map_id):
            return True
        return now >= self._desync_dash_next.get(slot_key, 0.0)


    def _desync_mark_dashed(self, slot_key: str, map_id: int, base_cd: float = 1.45) -> None:
        now = time.monotonic()
        self._boss_last_dash_ts[slot_key] = now
        if self._desync_is_active(slot_key, map_id):
            p = self._desync_preset()
            jitter = random.uniform(float(p["dash"][0]), float(p["dash"][1]))
            self._desync_dash_next[slot_key] = now + base_cd + jitter
        else:
            self._desync_dash_next[slot_key] = now + base_cd


    def _desync_claim_target(
        self,
        slot_key: str,
        map_id: int,
        scope: str,
        candidates: List[Any],
        key_fn: Callable[[Any], Any],
        ttl_sec: float = 12.0,
    ) -> Any:
        """Phân chia mục tiêu thông minh giữa các acc cùng map để không cùng lao vào 1 điểm giống bot."""
        if not candidates:
            return None
        if not self._desync_is_active(slot_key, map_id) or len(candidates) == 1:
            return candidates[0]
        now = time.monotonic()
        ck = (int(map_id), scope)
        claims = self._desync_claims.setdefault(ck, {})
        for old_sk in [k for k, (_, exp) in claims.items() if now >= exp]:
            claims.pop(old_sk, None)
        taken_by_others = {val for sk, (val, _) in claims.items() if sk != slot_key}
        chosen = None
        for cand in candidates:
            if key_fn(cand) not in taken_by_others:
                chosen = cand
                break
        if chosen is None:
            chosen = candidates[0]
        claims[slot_key] = (key_fn(chosen), now + ttl_sec)
        return chosen

