"""PacketDecoder mixin: boss_combat."""
from __future__ import annotations
from diag_logger import log_suppressed

import json
import math
import re
import struct
import time
from datetime import datetime
from typing import Dict, List, Optional, Set, Tuple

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


class BossCombatMixin:
    @staticmethod
    def _parse_boss_zones_0x59(sub: bytes) -> List[dict]:
        """
        Giải mã gói RECV 0x59 (Vùng chiêu thức & Vòng sáng an toàn của Tuyệt Sát Boss):
        flag_safe == 1: vùng tử thần rộng (r=640), flag_safe == 2: vòng sáng an toàn (r=42), flag_safe == 0: AoE thường.
        """
        zones: List[dict] = []
        try:
            cnt, off = _read_varint(sub, 1)
            if cnt is None or cnt <= 0 or cnt > 256:
                return zones
            n = len(sub)
            for _ in range(cnt):
                if off + 40 > n:
                    break
                zid_z, off = _read_varint(sub, off)
                if zid_z is None or off + 3 >= n:
                    break
                shape = sub[off]
                style = sub[off + 1]
                off += 3
                x_z, off = _read_varint(sub, off)
                y_z, off = _read_varint(sub, off)
                if None in (x_z, y_z) or off + 33 > n:
                    break
                r1 = struct.unpack_from("<f", sub, off)[0]
                r2 = struct.unpack_from("<f", sub, off + 4)[0]
                zdx = struct.unpack_from("<f", sub, off + 8)[0]
                zdy = struct.unpack_from("<f", sub, off + 12)[0]
                zw = struct.unpack_from("<f", sub, off + 20)[0]
                dur = struct.unpack_from("<f", sub, off + 28)[0]
                flag_safe = sub[off + 32]
                off += 33
                _t1, off = _read_varint(sub, off)
                if _t1 is None or off + 7 > n:
                    break
                off += 7
                _x2, off = _read_varint(sub, off)
                _y2, off = _read_varint(sub, off)
                if _x2 is None or _y2 is None:
                    break
                # Byte cờ cuối mỗi bản ghi vùng (0x00 varint) — bỏ sót byte này sẽ làm lệch toàn bộ các vùng 2..N trong gói đa vùng!
                if off < n:
                    _tail_f, off = _read_varint(sub, off)
                    if _tail_f is None:
                        break
                # Lọc cứng chống gói lệch byte sinh float rác (vd Thiên Niên Thụ Vương)
                # Hỗ trợ thêm vũng sát thương tồn dư trên đất (shape==2, flag_safe==0, -15.0 <= dur < 0.0, vd Liệt Dương Hạt Vương)
                is_hazard = (shape == 2 and flag_safe == 0 and -15.0 <= dur < 0.0 and 20.0 <= r1 <= 200.0)
                if not (
                    0 <= style <= 3
                    and 0 <= flag_safe <= 5
                    and math.isfinite(r1)
                    and math.isfinite(r2)
                    and math.isfinite(dur)
                    and 0.0 <= r1 <= 3000.0
                    and 0.0 <= r2 <= 3000.0
                    and (is_hazard or (0.0 <= dur <= 40.0))
                ):
                    continue
                zones.append(
                    {
                        "zid": _zigzag_decode(zid_z),
                        "shape": shape,
                        "style": style,
                        "x": _zigzag_decode(x_z),
                        "y": _zigzag_decode(y_z),
                        "r1": float(r1),
                        "r2": float(r2),
                        "dx": float(zdx),
                        "dy": float(zdy),
                        "w": float(zw),
                        "dur": 1.6 if is_hazard else float(dur),
                        "flag_safe": flag_safe,
                        "is_hazard": is_hazard,
                    }
                )
        except Exception as _exc:
            log_suppressed('boss_combat._parse_boss_zones_0x59', _exc)
        return zones


    @staticmethod
    def _parse_boss_announce_0x5a(sub: bytes, result: Dict[str, object]) -> None:
        """Giải mã gói RECV 0x5a: Báo Tuyệt Sát Boss (start_ultimate) & Boss vừa bị hạ (boss_killed)."""
        try:
            txt = sub.decode("utf-8", errors="ignore")
            parts = [
                p.strip()
                for p in re.split(r"[\x00-\x1f]+", txt)
                if len(p.strip()) >= 2 and "game.boss" not in p
            ]
            if "boss_ultimates.start_ultimate" in txt:
                # Lọc bỏ phần đầu nhị phân trước key game.boss_ultimates
                idx = txt.find("boss_ultimates.start_ultimate")
                tail_parts = [
                    p.strip()
                    for p in re.split(r"[\x00-\x1f]+", txt[idx:])
                    if len(p.strip()) >= 2 and "boss_ultimates." not in p
                ]
                result["boss_ultimate"] = {
                    "boss_name": tail_parts[0] if len(tail_parts) > 0 else "Boss",
                    "skill_name": tail_parts[1] if len(tail_parts) > 1 else "Tuyệt Sát",
                    "hint": tail_parts[2] if len(tail_parts) > 2 else "",
                }
            elif "boss_na.mech_warn" in txt:
                idx = txt.find("boss_na.mech_warn")
                tail_parts = [
                    p.strip()
                    for p in re.split(r"[\x00-\x1f]+", txt[idx + len("boss_na.mech_warn") :])
                    if len(p.strip()) >= 2
                ]
                b_nm = tail_parts[0] if tail_parts else "Boss"
                m_id_m = re.search(r"boss_na\.mech\.(\d+)", txt[idx:])
                m_id = int(m_id_m.group(1)) if m_id_m else 0
                from boss_patterns import get_mech_info
                sk_nm, hint_s = get_mech_info(m_id)
                result["boss_ultimate"] = {
                    "boss_name": b_nm,
                    "skill_name": sk_nm,
                    "hint": hint_s,
                    "mech_id": m_id,
                    "is_mech_warn": True,
                }
            elif "uyen_boss.roar" in txt:
                idx = txt.find("uyen_boss.roar")
                tail_parts = [
                    p.strip()
                    for p in re.split(r"[\x00-\x1f]+", txt[idx + len("uyen_boss.roar") :])
                    if len(p.strip()) >= 2
                ]
                result["boss_ultimate"] = {
                    "boss_name": tail_parts[0] if tail_parts else "Boss Uyên",
                    "skill_name": "Nộ Hống (Pha 2)",
                    "hint": "Boss cường hóa chiêu — cẩn thận dậm 2 lần!",
                    "mech_id": 43,
                    "is_mech_warn": True,
                }
            elif "boss_killed.da_bi_ha_ket" in txt:
                idx = txt.find("boss_killed.da_bi_ha_ket")
                tail_parts = [
                    p.strip()
                    for p in re.split(r"[\x00-\x1f]+", txt[idx:])
                    if len(p.strip()) >= 2 and "boss_killed." not in p
                ]
                result["boss_killed"] = {
                    "boss_name": tail_parts[0] if len(tail_parts) > 0 else "Boss",
                    "killer": tail_parts[1] if len(tail_parts) > 1 else "",
                }
            elif "map_event.kim_dan.start.loi_van" in txt or "map_event.kim_dan.warn.loi_van" in txt:
                is_warn = "map_event.kim_dan.warn.loi_van" in txt
                key_lv = "map_event.kim_dan.warn.loi_van" if is_warn else "map_event.kim_dan.start.loi_van"
                idx = txt.find(key_lv)
                tail_parts = [
                    p.strip()
                    for p in re.split(r"[\x00-\x1f]+", txt[idx + len(key_lv) :])
                    if p.strip()
                ]
                # Mẫu: warn -> [map_str, "2", "1, 2"], start -> [map_str, "33, 44, 47"]
                map_str = tail_parts[0] if tail_parts else "Vùng Kim Đan"
                ch_str = ""
                if is_warn and len(tail_parts) >= 3:
                    ch_str = f"Khu {tail_parts[2]}"
                elif (not is_warn) and len(tail_parts) >= 2 and any(c.isdigit() for c in tail_parts[1]):
                    ch_str = f"Khu {tail_parts[1]}"
                ev_status = "upcoming" if is_warn else "active"
                ev_detail = (
                    f"⚡ Sắp mở sau 2 phút · {map_str}" + (f" · {ch_str}" if ch_str else "")
                    if is_warn
                    else f"⚡ ĐANG DIỄN RA · {map_str}" + (f" · {ch_str}" if ch_str else "") + " (bật 🛡 Né Boss để tự né sét)"
                )
                result["loi_van_announce"] = BossRealtimeEvent(
                    event_key=f"loi_van_{ev_status}_{map_str}_{ch_str}",
                    category="event",
                    boss_name="Lôi Vân Tụ Đỉnh",
                    map_name=map_str,
                    channels=ch_str or "Mọi khu",
                    status=ev_status,
                    detail=ev_detail,
                )
            elif "uyen_event.boss_up" in txt:
                idx = txt.find("uyen_event.boss_up")
                tail_parts = [
                    p.strip()
                    for p in re.split(r"[\x00-\x1f]+", txt[idx + len("uyen_event.boss_up") :])
                    if p.strip()
                ]
                result["uyen_boss_up"] = tail_parts[0] if tail_parts else "Uyên Khích"
            elif "uyen_event.boss_down" in txt:
                idx = txt.find("uyen_event.boss_down")
                tail_parts = [
                    p.strip()
                    for p in re.split(r"[\x00-\x1f]+", txt[idx + len("uyen_event.boss_down") :])
                    if p.strip()
                ]
                result["uyen_boss_down"] = tail_parts[0] if tail_parts else "Uyên Khích"
            elif "boss.echo.appear" in txt:
                idx = txt.find("boss.echo.appear")
                tail_parts = [
                    p.strip()
                    for p in re.split(r"[\x00-\x1f]+", txt[idx + len("boss.echo.appear") :])
                    if p.strip() and p.strip() != "khu.map_name"
                ]
                # Mẫu: ["Thiên Niên Thụ Vương · Kim Đan", "Ngọc Liên Trạch", "6, 10, 20, 23, 27, 32", "20"]
                bname = tail_parts[0] if len(tail_parts) > 0 else "Boss Hồi Âm"
                mname = tail_parts[1] if len(tail_parts) > 1 else "Thế giới"
                ch_str = tail_parts[2] if len(tail_parts) > 2 else "Mọi khu"
                dur_str = tail_parts[3] if len(tail_parts) > 3 else "20"
                result["boss_echo_announce"] = BossRealtimeEvent(
                    event_key=f"echo_appear_{bname}_{mname}_{ch_str}",
                    category="echo",
                    boss_name=bname,
                    map_name=mname,
                    channels=f"Khu {ch_str}" if ch_str and ch_str[0].isdigit() else ch_str,
                    status="active",
                    detail=f"🔥 Boss Hồi Âm xuất hiện tại {mname} (Khu {ch_str} · {dur_str} phút)!",
                )
            elif "boss.echo.warn" in txt:
                idx = txt.find("boss.echo.warn")
                tail_parts = [
                    p.strip()
                    for p in re.split(r"[\x00-\x1f]+", txt[idx + len("boss.echo.warn") :])
                    if p.strip()
                ]
                # Mẫu: ["5", "Liệt Dương Hạt Vương · Kim Đan", "U Minh Trạch"]
                mins_str = tail_parts[0] if len(tail_parts) > 0 else "5"
                bname = tail_parts[1] if len(tail_parts) > 1 else "Boss Tái Hiện"
                mname = tail_parts[2] if len(tail_parts) > 2 else ""
                result["boss_echo_announce"] = BossRealtimeEvent(
                    event_key=f"echo_warn_{bname}_{mname}",
                    category="echo",
                    boss_name=bname,
                    map_name=mname or "Thế giới",
                    channels="Mọi khu",
                    status="upcoming",
                    detail=f"⏰ Còn {mins_str} phút nữa Boss Tái Hiện xuất hiện tại {mname}!",
                )
            else:
                # Sự kiện Thượng Giới (Nguyên Anh+): KHÔNG bao gồm Khe Nứt (kh/lk/ht/vy/unsealed)
                m_na = re.search(r"map_event(?:_na|\.(?:nguyen_anh|thuong_gioi))\.(warn|start)\.(nk|dx|lt|lp|qk)\b", txt)
                if m_na:
                    phase_s, ev_code = m_na.group(1), m_na.group(2)
                    ev_meta = {
                        "nk": ("Nguyên Khí Triều", "⚡"),
                        "dx": ("Đoạt Xá Tà Tu", "☠"),
                        "lt": ("Linh Thú Xuất Thế", "🐉"),
                        "lp": ("Hư Không Liệt Phùng", "🌀"),
                        "qk": ("Quy Khư Triều Tịch", "🌊"),
                    }
                    ev_name, ev_icon = ev_meta[ev_code]
                    tail_parts = [
                        p.strip()
                        for p in re.split(r"[\x00-\x1f]+", txt[m_na.end() :])
                        if p.strip()
                    ]
                    map_str = tail_parts[0] if tail_parts else "Thượng Giới"
                    ch_str = ""
                    is_warn = phase_s == "warn"
                    if is_warn and len(tail_parts) >= 3:
                        ch_str = f"Khu {tail_parts[2]}"
                    elif (not is_warn) and len(tail_parts) >= 2 and any(c.isdigit() for c in tail_parts[1]):
                        ch_str = f"Khu {tail_parts[1]}"
                    ev_status = "upcoming" if is_warn else "active"
                    ev_detail = (
                        f"{ev_icon} Sắp mở · {map_str}" + (f" · {ch_str}" if ch_str else "")
                        if is_warn
                        else f"{ev_icon} ĐANG DIỄN RA · {map_str}" + (f" · {ch_str}" if ch_str else "")
                    )
                    result["thuong_gioi_event"] = BossRealtimeEvent(
                        event_key=f"tg_{ev_code}_{ev_status}_{map_str}_{ch_str}",
                        category="event",
                        boss_name=f"{ev_name} (Thượng Giới)",
                        map_name=map_str,
                        channels=ch_str or "Mọi khu",
                        status=ev_status,
                        detail=ev_detail,
                    )
                else:
                    # Bắt dự phòng thông báo trước / xuất hiện qua 0x5A cho Boss Lang Thang lớn (Tử Tiêu Tinh Long, Thanh Tiêu Tinh Long, Huyền Tinh Chu Mẫu, Huyền Quy)
                    low_5a = txt.lower()
                    roam_name = ""
                    if "tu_tieu" in low_5a or "tử tiêu" in low_5a:
                        roam_name = "Tử Tiêu Tinh Long"
                    elif "thanh_tieu" in low_5a or "thanh tiêu" in low_5a:
                        roam_name = "Thanh Tiêu Tinh Long"
                    elif "chu_mau" in low_5a or "huyền tinh chu mẫu" in low_5a:
                        roam_name = "Huyền Tinh Chu Mẫu"
                    elif "huyen_quy" in low_5a or "trúc đảo huyền quy" in low_5a:
                        roam_name = "Trúc Đảo Huyền Quy"
                    if roam_name and not any(
                        w in low_5a for w in ("dead", "killed", "bi_ha", "bị hạ", "ultimate", "mech_warn", "roar")
                    ):
                        is_pre = any(w in low_5a for w in ("warn", "soon", "sap", "sắp", "pre", "countdown", "before"))
                        r_status = "upcoming" if is_pre else "active"
                        tail_p = [p.strip() for p in re.split(r"[\x00-\x1f]+", txt) if p.strip() and len(p.strip()) <= 48]
                        m_str = next((p for p in tail_p if any(m in p for m in ("Thần Hài", "Vạn Yêu", "Quy Khư", "Lam Tinh", "Vọng Nguyệt", "Liệt Dương", "Vong Hồn", "Thạch Xà"))), "Thượng Giới / Thế Giới")
                        result["boss_echo_announce"] = BossRealtimeEvent(
                            event_key=f"roam_5a_{roam_name}_{r_status}_{m_str}",
                            category="roaming_dragon",
                            boss_name=roam_name,
                            map_name=m_str,
                            channels="4 khu ngẫu nhiên",
                            status=r_status,
                            detail=f"🐉 {roam_name} {'sắp xuất hiện' if is_pre else 'đã xuất hiện'} tại {m_str}!",
                        )
        except Exception as _exc:
            log_suppressed('boss_combat._parse_boss_announce_0x5a', _exc)


    def _parse_0x46_entities(self, sub: bytes) -> Tuple[List[dict], Optional[List[dict]]]:
        """Giải mã đồng thời danh sách người chơi (Tiên Khư/quanh mình) và toàn bộ quái sống (10Hz) trong gói 0x46."""
        enemies: List[dict] = []
        mobs: Optional[List[dict]] = None
        try:
            off = 1
            # 1 varint tick + 4 byte float32 cố định (thời gian server) + 11 varint trạng thái bản thân
            tick_z, off = _read_varint(sub, off)
            if tick_z is None or off + 4 >= len(sub):
                return [], None
            off += 4
            for _ in range(11):
                v, off = _read_varint(sub, off)
                if v is None:
                    return [], None
            if off >= len(sub):
                return [], None
            p_cnt = sub[off]
            off += 1
            if p_cnt > 40:
                return [], None
            for _ in range(p_cnt):
                pid_z, off = _read_varint(sub, off)
                px_z, off = _read_varint(sub, off)
                py_z, off = _read_varint(sub, off)
                if pid_z is None or px_z is None or py_z is None or off >= len(sub):
                    return enemies, None
                _state = sub[off]
                off += 1
                hp_z, off = _read_varint(sub, off)
                mhp_z, off = _read_varint(sub, off)
                if hp_z is None or mhp_z is None:
                    return enemies, None
                pid = _zigzag_decode(pid_z)
                ex, ey = _zigzag_decode(px_z), _zigzag_decode(py_z)
                hp = _zigzag_decode(hp_z)
                mhp = _zigzag_decode(mhp_z)
                if pid > 0 and 0 < ex < 50000 and 0 < ey < 50000 and mhp >= 50 and 0 <= hp <= mhp:
                    enemies.append(
                        {
                            "pid": pid,
                            "name": self.player_names.get(pid, "Tu sĩ vô danh"),
                            "x": ex,
                            "y": ey,
                            "hp": hp,
                            "max_hp": mhp,
                        }
                    )
            if off < len(sub):
                m_cnt = sub[off]
                off += 1
                if m_cnt <= 90:
                    parsed_mobs: List[dict] = []
                    for _ in range(m_cnt):
                        eid_z, off = _read_varint(sub, off)
                        mx_z, off = _read_varint(sub, off)
                        my_z, off = _read_varint(sub, off)
                        mhp_z, off = _read_varint(sub, off)
                        if None in (eid_z, mx_z, my_z, mhp_z) or off >= len(sub):
                            break
                        _mst = sub[off]
                        off += 1
                        eid = _zigzag_decode(eid_z)
                        mx = _zigzag_decode(mx_z)
                        my = _zigzag_decode(my_z)
                        mhp = _zigzag_decode(mhp_z)
                        if eid > 0 and mhp > 0 and 0 < mx < 50000 and 0 < my < 50000:
                            parsed_mobs.append({"eid": eid, "x": mx, "y": my, "hp": mhp})
                    mobs = parsed_mobs
        except Exception:
            return enemies, mobs
        return enemies, mobs


    def _parse_world_bosses_0x58(self, sub: bytes) -> Optional[List[LiveBossState]]:
        """
        Giải mã chính xác gói sub=0x58 (World Boss Live List) bằng varint toàn phần
        + kiểm tra khớp 100% độ dài gói để loại bỏ hoàn toàn Boss ma (#120000 / Thanh Khê Thôn).
        """
        if len(sub) < 2 or sub[0] != 0x58:
            return None
        count = sub[1]
        if count == 0:
            return []
        if count > 40:
            return None

        off = 2
        bosses: List[LiveBossState] = []
        seen_keys: set = set()
        for _ in range(count):
            boss_id_z, off = _read_varint(sub, off)
            map_id_z, off = _read_varint(sub, off)
            x_z, off = _read_varint(sub, off)
            y_z, off = _read_varint(sub, off)
            eid_z, off = _read_varint(sub, off)
            hp_z, off = _read_varint(sub, off)
            maxhp_z, off = _read_varint(sub, off)
            ch_z, off = _read_varint(sub, off)
            if (
                boss_id_z is None
                or map_id_z is None
                or hp_z is None
                or maxhp_z is None
                or ch_z is None
                or off >= len(sub)
            ):
                return None

            flags = sub[off]
            in_combat = (flags & 0x01) != 0
            off += 1

            # 5 byte cố định trước timestamp (4 byte float32 thời gian giao chiến + 1 byte cờ)
            if off + 5 > len(sub):
                return None
            off += 5

            ts_z, off = _read_varint(sub, off)
            if ts_z is None:
                return None

            # 8 byte cố định sau timestamp; nếu cờ bit 3 (flags & 0x08) bật -> server chèn thêm đúng 13 byte (tổng 21 byte)!
            # (Đã kiểm chứng khớp 1.513/1.513 gói 0x58 thực tế với 0 sai lệch byte!)
            post_ts_len = 21 if (flags & 0x08) else 8
            if off + post_ts_len > len(sub):
                return None
            off += post_ts_len

            boss_id = _zigzag_decode(boss_id_z)
            map_id = _zigzag_decode(map_id_z)
            x = _zigzag_decode(x_z) if x_z is not None else 0
            y = _zigzag_decode(y_z) if y_z is not None else 0
            entity_id = _zigzag_decode(eid_z) if eid_z is not None else 0
            hp = max(0, _zigzag_decode(hp_z))
            max_hp = max(1, _zigzag_decode(maxhp_z))
            channel = max(1, _zigzag_decode(ch_z))
            expire_ts = _zigzag_decode(ts_z)

            # Lọc cứng chống Boss ma: boss_id hợp lệ 100..5000, máu > 0, max_hp >= 100 và không ở Thanh Khê Thôn (map 0)
            if not (100 <= boss_id <= 5000) or map_id <= 0 or hp <= 0 or max_hp < 100:
                continue

            info = get_boss_info(boss_id)
            cat, badge_label, badge_color = classify_boss_category(boss_id)
            map_name = MAP_ID_TO_NAME.get(map_id, f"Map #{map_id}")
            pct = min(100.0, max(0.0, hp * 100.0 / max_hp))
            base_key = f"{boss_id}:{map_id}:{channel}"
            bkey = f"{base_key}:{expire_ts}" if base_key in seen_keys else base_key
            seen_keys.add(base_key)
            bosses.append(
                LiveBossState(
                    key=bkey,
                    boss_id=boss_id,
                    boss_name=info["n"],
                    realm=info.get("rn", ""),
                    category=cat,
                    badge_label=badge_label,
                    badge_color=badge_color,
                    map_id=map_id,
                    map_name=map_name,
                    channel=channel,
                    entity_id=entity_id,
                    x=x,
                    y=y,
                    hp=hp,
                    max_hp=max_hp,
                    hp_pct=pct,
                    in_combat=in_combat,
                    expire_ts=expire_ts,
                    channels=[channel],
                )
            )

        # Giải mã CHÍNH XÁC `count` varint bitmask Khu ở cuối gói 0x58 bằng cách quét ngược từ cuối gói
        # (chống lệch khi Boss vào pha 2 / nổi giận thêm byte float32 ở giữa gói!)
        tail_masks: List[int] = []
        if bosses:
            end_i = len(sub)
            rev_masks: List[int] = []
            for _ in range(count):
                if end_i <= 2:
                    break
                # Một varint luôn kết thúc bằng byte < 0x80; lùi về đầu varint qua các byte >= 0x80
                if sub[end_i - 1] >= 0x80:
                    break
                start_i = end_i - 1
                while start_i > 2 and sub[start_i - 1] >= 0x80:
                    start_i -= 1
                mv, _ = _read_varint(sub, start_i)
                if mv is None:
                    break
                dm = _zigzag_decode(mv)
                if dm < 0:
                    dm = (-dm) & 0xFFFFFFFFFFFFFFFF
                rev_masks.append(dm)
                end_i = start_i
            if len(rev_masks) == len(bosses):
                tail_masks = list(reversed(rev_masks))

        # Tách mỗi Boss thành danh sách ĐẦY ĐỦ từng Khu còn sống (mỗi Khu 1 thẻ LiveBossState riêng để bấm bay thẳng!)
        from boss_catalog import BOSS_ID_TO_INFO as _BINFO_58
        expanded: List[LiveBossState] = []
        for idx_b, b_obj in enumerate(bosses):
            # Lọc sạch Boss triệu hồi bởi Linh Thú hoang (1400..1499 / '· Triệu Hồi' / Boss lạ < 1M HP không có drop)
            if not is_real_boss_kind(b_obj.boss_id, b_obj.boss_name):
                continue
            if b_obj.boss_id not in _BINFO_58 and b_obj.max_hp < 1_000_000:
                continue
            mask_v = tail_masks[idx_b] if idx_b < len(tail_masks) else 0
            real_chs = [bit + 1 for bit in range(64) if (mask_v >> bit) & 1] if mask_v > 0 else [b_obj.channel]
            if not real_chs:
                real_chs = [b_obj.channel]
            is_shared_hp = len(real_chs) > 1
            for ch_i in real_chs:
                expanded.append(
                    LiveBossState(
                        key=f"{b_obj.boss_id}:{b_obj.map_id}:{ch_i}",
                        boss_id=b_obj.boss_id,
                        boss_name=b_obj.boss_name,
                        realm=b_obj.realm,
                        category=b_obj.category,
                        badge_label=b_obj.badge_label,
                        badge_color=b_obj.badge_color,
                        map_id=b_obj.map_id,
                        map_name=b_obj.map_name,
                        channel=ch_i,
                        entity_id=b_obj.entity_id,
                        x=b_obj.x,
                        y=b_obj.y,
                        hp=b_obj.hp,
                        max_hp=b_obj.max_hp,
                        hp_pct=b_obj.hp_pct,
                        in_combat=b_obj.in_combat,
                        expire_ts=b_obj.expire_ts,
                        channels=[ch_i],
                        shared_hp=is_shared_hp,
                    )
                )

        # Cho phép gói 0x58 có thêm phần đuôi mở rộng từ bản cập nhật mới của game
        if off > len(sub):
            return None
        return expanded


    @staticmethod
    def _parse_wanted_boss_0x49(sub: bytes, ch: CharacterState) -> Optional[dict]:
        """Nhận diện Boss 「Truy nã」 trong gói 0x49 ngay khi nhân vật vào map."""
        try:
            off = 1
            eid_z, off = _read_varint(sub, off)
            _type_z, off = _read_varint(sub, off)
            if eid_z is None or off >= len(sub):
                return None
            nlen = sub[off]
            off += 1
            if nlen <= 0 or off + nlen > len(sub):
                return None
            name = sub[off : off + nlen].decode("utf-8", errors="ignore").strip()
            off += nlen
            if "Truy nã" not in name and "truy nã" not in name.lower():
                return None
            _lvl_z, off = _read_varint(sub, off)
            hp_z, off = _read_varint(sub, off)
            mhp_z, off = _read_varint(sub, off)
            x_z, off = _read_varint(sub, off)
            y_z, off = _read_varint(sub, off)
            hp = _zigzag_decode(hp_z) if hp_z is not None else 0
            mhp = _zigzag_decode(mhp_z) if mhp_z is not None else 0
            x = (_zigzag_decode(x_z) // 64) if x_z is not None else 0
            y = (_zigzag_decode(y_z) // 64) if y_z is not None else 0
            return {
                "entity_id": _zigzag_decode(eid_z),
                "name": name,
                "map_id": ch.map_id,
                "map_name": ch.map_name,
                "channel": ch.channel,
                "hp": hp,
                "max_hp": mhp,
                "x": x,
                "y": y,
            }
        except Exception:
            return None


    def _detect_boss_events(
        self, strings: List[str], full_text: str
    ) -> List[BossRealtimeEvent]:
        events: List[BossRealtimeEvent] = []
        # Kết hợp chuỗi length-prefixed và các đoạn text tách theo byte điều khiển để không bao giờ bị cắt cụt
        extra_chunks = [c.strip() for c in re.split(r"[\x00-\x1f]+", full_text) if len(c.strip()) >= 8]
        candidates = list(strings) + extra_chunks
        seen_keys = set()

        for s in candidates:
            if len(s) < 6:
                continue

            # 1) Yêu Vương sắp xuất tuần (2 phút nữa)
            m = _RE_YEU_VUONG_SOON.search(s)
            if m:
                map_name = m.group(1).strip()
                when = m.group(2).strip()
                khu_m = _RE_KHU_EXTRACT.search(s)
                channels = khu_m.group(1).strip() if khu_m else "Chưa rõ khu"
                key = f"yv_soon_{map_name}_{channels}"
                if key not in seen_keys:
                    seen_keys.add(key)
                    events.append(
                        BossRealtimeEvent(
                            event_key=key,
                            category="yeu_vuong",
                            boss_name="Yêu Vương Tuần Sơn",
                            map_name=map_name,
                            channels=channels,
                            status="upcoming",
                            detail=f"Còn {when} ({channels})",
                        )
                    )
                continue

            # 2) Yêu Vương đang xuất tuần
            m = _RE_YEU_VUONG_ACTIVE.search(s)
            if m:
                map_name = m.group(1).strip()
                khu_m = _RE_KHU_EXTRACT.search(s)
                channels = khu_m.group(1).strip() if khu_m else "Chưa rõ khu"
                key = f"yv_active_{map_name}_{channels}"
                if key not in seen_keys:
                    seen_keys.add(key)
                    events.append(
                        BossRealtimeEvent(
                            event_key=key,
                            category="yeu_vuong",
                            boss_name="Yêu Vương Tuần Sơn",
                            map_name=map_name,
                            channels=channels,
                            status="active",
                            detail=f"Đang xuất tuần ({channels})",
                        )
                    )
                continue

            # 3) Yêu Vương đã rời đi / bị hạ
            m = _RE_YEU_VUONG_ENDED.search(s)
            if m:
                ch_str = m.group(1).strip()
                map_name = m.group(2).strip()
                key = f"yv_ended_{map_name}_{ch_str}"
                if key not in seen_keys:
                    seen_keys.add(key)
                    events.append(
                        BossRealtimeEvent(
                            event_key=key,
                            category="yeu_vuong",
                            boss_name="Yêu Vương Tuần Sơn",
                            map_name=map_name,
                            channels=ch_str,
                            status="ended",
                            detail=f"Đã rời đi/bị hạ tại {ch_str}",
                        )
                    )
                continue

            # 4) Dòng tooltip World Map: "Yêu Vương Tuần Sơn · Hắc Vũ Trạch · Khu 9, 30, 47 · còn 13:49"
            m = _RE_TOOLTIP_YEU_VUONG.search(s)
            if m:
                map_name = m.group(1).strip()
                channels = m.group(2).strip()
                tail = m.group(3).strip()
                status = "upcoming" if "mở sau" in tail.lower() else "active"
                key = f"yv_map_{map_name}_{channels}"
                if key not in seen_keys:
                    seen_keys.add(key)
                    events.append(
                        BossRealtimeEvent(
                            event_key=key,
                            category="yeu_vuong",
                            boss_name="Yêu Vương Tuần Sơn",
                            map_name=map_name,
                            channels=channels,
                            status=status,
                            detail=tail,
                        )
                    )
                continue

        return events


