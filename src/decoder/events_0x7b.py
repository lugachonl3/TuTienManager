"""PacketDecoder mixin: events_0x7b."""
from __future__ import annotations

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


class Events0x7bMixin:
    @staticmethod
    def _parse_loi_van_clouds_0x7b(sub: bytes) -> Optional[Dict[str, object]]:
        """Giải mã nhị phân gói 0x7b (3 varint + progress_str + 1 varint + reward_str + 6 varint + meta_str, 0 desync) -> Lôi Vân (0x09), Hư Không Liệt Phùng (0x0c), Nguyên Khí Triều (0x0d), Bia Truyền Thừa (0x0e) & Uyên Khích (0x16)."""
        if len(sub) < 16 or sub[0] != 0x7B:
            return None
        cnt_z, off = _read_varint(sub, 1)
        if cnt_z is None:
            return None
        cnt = _zigzag_decode(cnt_z)
        if not (0 <= cnt <= 64):
            return None

        loi_van: Dict[int, dict] = {}
        nguyen_khi: Dict[int, dict] = {}
        truyen_thua_bia: Dict[int, List[dict]] = {}
        uyen_khich: Dict[int, dict] = {}
        liet_phung: Dict[int, dict] = {}
        doat_xa_ta_tu: Dict[int, dict] = {}
        quy_khu_tide: Dict[int, dict] = {}
        khai_khau_rifts: Dict[int, List[dict]] = {}
        linh_thu_xuat_the: Dict[int, dict] = {}
        thuong_gioi_upcoming: List[dict] = []
        thuong_gioi_seen: List[dict] = []
        map_event_completed: List[dict] = []
        active_map_events_0x7b: List[dict] = []
        _tg_seen_codes: Set[int] = set()
        _completable_etypes = (0x09, 0x0C, 0x0D, 0x0E, 0x10, 0x11, 0x16)
        _tg_map_ids = {41, 42, 43, 44, 45, 46}
        _tg_etype_names = {
            0x01: "Khe Nứt Linh Vực",
            0x02: "Linh Mạch",
            0x03: "Đợt Yêu Thú",
            0x05: "Cổ Phủ",
            0x09: "Lôi Vân Tụ Đỉnh",
            0x0A: "Tinh Thạch",
            0x0C: "Hư Không Liệt Phùng",
            0x0D: "Nguyên Khí Triều",
            0x0E: "Bia Truyền Thừa",
            0x0F: "Linh Thú Xuất Thế",
            0x10: "Đoạt Xá Tà Tu",
            0x11: "Quy Khư Triều Tịch",
            0x12: "Lôi Kiếp Khích",
            0x13: "Huyết Hải Khích",
            0x14: "Hư Thiên Khích",
            0x15: "Vạn Yêu Khích",
            0x16: "Uyên Khích",
            0x1E: "Ngũ Hành Vực Môn (Diễm Vực)",
        }
        n = len(sub)
        for _ in range(cnt):
            eid_z, off = _read_varint(sub, off)
            if eid_z is None or off >= n:
                break
            etype = sub[off]
            off += 1
            mid_z, off = _read_varint(sub, off)
            ch_z, off = _read_varint(sub, off)
            if mid_z is None or ch_z is None or off >= n:
                break
            phase = sub[off]
            off += 1
            rem_z, off = _read_varint(sub, off)
            tx_z, off = _read_varint(sub, off)
            ty_z, off = _read_varint(sub, off)
            if rem_z is None or tx_z is None or ty_z is None or off >= n:
                break
            off += 1  # unk2 (số người trong vùng / flags)
            rad_z, off = _read_varint(sub, off)
            if rad_z is None or off >= n:
                break
            off += 1  # unk3

            # Đọc 3 chuỗi UTF-8: tên map, mô tả trạng thái, chủ/khai khẩu
            strs: List[str] = []
            ok_str = True
            for _s in range(3):
                slen, off = _read_varint(sub, off)
                if slen is None or slen > 256 or off + slen > n:
                    ok_str = False
                    break
                strs.append(sub[off : off + slen].decode("utf-8", errors="replace"))
                off += slen
            if not ok_str:
                break
            mname, status = strs[0], strs[1]

            # Cấu trúc chuẩn (xác minh 0 desync cả khi có reward_str):
            # 3 varint (ext1) + progress_str + 1 varint (has_reward) + reward_str + 6 varint (ext2; ext2[0] = điểm Nguyên Khí 0..120) + meta_str
            ext1: List[int] = []
            ok_ext = True
            for _k in range(3):
                ev, off = _read_varint(sub, off)
                if ev is None:
                    ok_ext = False
                    break
                ext1.append(_zigzag_decode(ev))
            if not ok_ext or off >= n:
                break
            plen, off = _read_varint(sub, off)
            if plen is None or plen > 512 or off + plen > n:
                break
            progress_str = sub[off : off + plen].decode("utf-8", errors="replace")
            off += plen

            _has_rew_z, off = _read_varint(sub, off)
            if _has_rew_z is None or off >= n:
                break
            has_rew_val = _zigzag_decode(_has_rew_z)
            rlen, off = _read_varint(sub, off)
            if rlen is None or rlen > 1024 or off + rlen > n:
                break
            reward_str = sub[off : off + rlen].decode("utf-8", errors="replace").strip()
            off += rlen  # reward_str (khi vừa nhận quà sự kiện)

            ext2: List[int] = []
            for _k in range(6):
                ev, off = _read_varint(sub, off)
                if ev is None:
                    ok_ext = False
                    break
                ext2.append(_zigzag_decode(ev))
            if not ok_ext or off >= n:
                break
            mlen, off = _read_varint(sub, off)
            if mlen is None or mlen > 512 or off + mlen > n:
                break
            meta = sub[off : off + mlen].decode("utf-8", errors="replace")
            off += mlen

            eid = _zigzag_decode(eid_z)
            map_id = _zigzag_decode(mid_z)
            ch_val = _zigzag_decode(ch_z)
            rem_sec = _zigzag_decode(rem_z)
            tx = _zigzag_decode(tx_z)
            ty = _zigzag_decode(ty_z)
            rad_t = _zigzag_decode(rad_z)

            if map_id > 0 and mname and map_id not in MAP_ID_TO_NAME:
                learn_map_name(map_id, mname)

            # Trong RECV 0x7b:
            # - Khai Khẩu (0x01/0x1A..0x1D), Lôi Vân (0x09)...: ch_val là 0-based (0=Khu 1, 1=Khu 2...), -1=Mọi khu.
            # - Các sự kiện có telemetry kênh cục bộ (0x0C Liệt Phùng, 0x0D Nguyên Khí, 0x0E Bia, 0x11 Quy Khư, 0x16 Uyên Khích):
            #   Xác thực từ capture 191711, 194245, 145917, 000553_p03, 000834_p04:
            #   Khi ĐÚNG map + ĐÚNG khu acc đang đứng, server gửi kèm chuỗi `meta` không rỗng (s=..., c=..., r=..., d=..., v=...).
            #   Khi SAI khu / map khác, server gửi `meta=""` và `ch_val=0` (ví dụ Nguyên Khí 0x0D ở Khu 1 khiến acc ở Khu 25 bị kéo đi nếu gán 0)!
            #   -> CHỈ đặt ev_channel=0 khi ch_val < 0 HOẶC có `meta` không rỗng; khi `meta == ""` khóa chặt về `ch_val + 1`!
            # - 4 Khích Thượng Giới (0x12 Lôi Kiếp, 0x13 Huyết Hải, 0x14 Hư Thiên, 0x15 Vạn Yêu):
            #   xác thực từ capture 155050_p02 (eid=984, 0x13 Huyết Hải Khích, ch_val=1 vẫn mở & vào thẳng từ Khu 1!) -> ev_channel=0 (Mọi khu)!
            _live_here_by_meta = etype in (0x0C, 0x0D, 0x0E, 0x11, 0x16) and bool((meta or "").strip())
            _tg_khich_multi = etype in (0x12, 0x13, 0x14, 0x15)
            ev_channel = 0 if (ch_val < 0 or _live_here_by_meta or _tg_khich_multi) else (int(ch_val) + 1)

            # Ghi nhận MỌI loại sự kiện Thượng Giới (map 41..46) & Ngũ Hành Vực Môn (0x1E) để tự thêm vào danh sách Cài đặt
            if (map_id in _tg_map_ids or etype == 0x1E) and etype > 0 and etype not in _tg_seen_codes:
                _tg_seen_codes.add(etype)
                thuong_gioi_seen.append(
                    {
                        "etype": int(etype),
                        "code": f"0x{etype:02x}",
                        "ev_name": _tg_etype_names.get(etype, f"Sự kiện Thượng Giới (0x{etype:02x})"),
                    }
                )

            # Bắt MỌI sự kiện Thượng Giới (map 41..46) sắp diễn ra (phase == 1)
            # VÀ Ngũ Hành Vực Môn / Diễm Vực (0x1E) ngay khi mở (phase == 1 hoặc 2) — chỉ thông báo, KHÔNG Khai Khẩu
            if eid > 0 and (
                (phase == 1 and map_id in _tg_map_ids)
                or (etype == 0x1E and phase in (1, 2))
            ):
                base_map_nm = MAP_ID_TO_NAME.get(map_id, f"Map #{map_id}")
                sub_nm = (mname or "").strip()
                if sub_nm == base_map_nm:
                    sub_nm = ""
                thuong_gioi_upcoming.append(
                    {
                        "eid": eid,
                        "etype": etype,
                        "phase": int(phase),
                        "ev_name": _tg_etype_names.get(etype, f"Sự kiện Thượng Giới (0x{etype:02x})"),
                        "map_id": map_id,
                        "map_name": base_map_nm,
                        "sub_name": sub_nm,
                        "channel": ev_channel,
                        "tx": int(tx),
                        "ty": int(ty),
                        "rem_sec": max(0, int(rem_sec)),
                        "status": (status or "").strip(),
                    }
                )

            st_low = status.lower()
            prog_low = (progress_str or "").lower()
            # Theo dõi hoàn thành sự kiện trong map (nhận quà / phase=3 / Nguyên Khí 120đ / Bia 5/5 / kết thúc)
            if eid > 0 and etype in _completable_etypes:
                ev_disp_nm = _tg_etype_names.get(etype, f"Sự kiện (0x{etype:02x})")
                ev_map_nm = MAP_ID_TO_NAME.get(map_id, mname or f"Map #{map_id}")
                comp_reason = ""
                has_rew_flag = bool(has_rew_val > 0 or reward_str)
                if has_rew_flag:
                    comp_reason = f"Nhận quà: {reward_str}" if reward_str else "Đã nhận quà"
                elif phase == 3:
                    comp_reason = "Hoàn thành"
                elif etype == 0x0D and phase == 2:
                    _nk_pts_chk = int(ext2[0]) if len(ext2) > 0 else 0
                    if not (0 <= _nk_pts_chk <= 120):
                        _m_nk = re.search(r"(\d{1,3})\s*/\s*120", status)
                        _nk_pts_chk = int(_m_nk.group(1)) if _m_nk else 0
                    if _nk_pts_chk >= 120:
                        comp_reason = "Đạt 120/120 điểm"
                elif etype == 0x0E and phase == 2:
                    _m_bia_c = re.search(r"(?:^|;)n=(\d+)", meta or "")
                    _bia_d_chk = int(_m_bia_c.group(1)) if _m_bia_c else 0
                    if _bia_d_chk == 0:
                        _m_bs = re.search(r"(\d+)\s*/\s*5", status)
                        _bia_d_chk = int(_m_bs.group(1)) if _m_bs else 0
                    if _bia_d_chk >= 5:
                        comp_reason = "Đạt 5/5 Bia"
                if not comp_reason and any(
                    kw in st_low or kw in prog_low
                    for kw in ("hoàn thành", "đã đóng", "đã ngã", "nhận thưởng", "nhận quà", "kết thúc")
                ):
                    # Với Hư Không Liệt Phùng (0x0c): "Ổn định khe: đã đóng · 98% · 59%" là mới đóng 1/3 khe -> CHƯA hoàn thành!
                    if not (etype == 0x0C and re.search(r"\d+\s*%", st_low)):
                        comp_reason = (status or progress_str or "Hoàn thành").strip()

                if comp_reason:
                    map_event_completed.append(
                        {
                            "eid": eid,
                            "etype": etype,
                            "ev_name": ev_disp_nm,
                            "map_id": map_id,
                            "map_name": ev_map_nm,
                            "channel": ev_channel,
                            "phase": int(phase),
                            "has_reward": has_rew_flag,
                            "reward_str": reward_str,
                            "status": (status or "").strip(),
                            "reason": comp_reason,
                        }
                    )
                elif phase == 2:
                    active_map_events_0x7b.append(
                        {
                            "eid": eid,
                            "etype": etype,
                            "ev_name": ev_disp_nm,
                            "map_id": map_id,
                            "map_name": ev_map_nm,
                            "channel": ev_channel,
                            "rem_sec": max(0, int(rem_sec)),
                        }
                    )

            if etype == 0x09 and phase == 2 and rad_t > 0 and ("đã ngã" not in st_low):
                loi_van[map_id] = {
                    "map_id": map_id,
                    "map_name": mname,
                    "channel": ev_channel,
                    "cx": float(tx) * 64.0,
                    "cy": float(ty) * 64.0,
                    "radius": float(rad_t) * 64.0,
                    "rem_sec": max(0, int(rem_sec)),
                    "status": status,
                    "etype": etype,
                }
            elif etype == 0x0C and phase == 2 and (tx > 0 or ty > 0):
                stabs: List[int] = []
                if meta:
                    ms_lp = re.search(r"(?:^|;)s=([0-9.]+)", meta)
                    if ms_lp:
                        stabs = [int(x) for x in ms_lp.group(1).split(".") if x.isdigit()]
                liet_phung[map_id] = {
                    "eid": eid,
                    "map_id": map_id,
                    "map_name": mname or MAP_ID_TO_NAME.get(map_id, f"Map #{map_id}"),
                    "channel": ev_channel,
                    "tx": int(tx),
                    "ty": int(ty),
                    "cx": float(tx) * 64.0 + 32.0,
                    "cy": float(ty) * 64.0 + 32.0,
                    "radius": max(256.0, float(rad_t) * 64.0),
                    "rem_sec": max(0, int(rem_sec)),
                    "stabilities": stabs,
                    "kills": int(ext1[0]) if len(ext1) > 0 else 0,
                    "sec_in_ring": int(ext1[1]) if len(ext1) > 1 else 0,
                    "status": status,
                    "meta": meta,
                    "etype": etype,
                }
            elif etype == 0x0D and phase == 2 and rad_t > 0:
                raw_pts = int(ext2[0]) if len(ext2) > 0 else 0
                if not (0 <= raw_pts <= 120):
                    m_pts = re.search(r"(\d{1,3})\s*/\s*120", status)
                    raw_pts = int(m_pts.group(1)) if m_pts else 0
                # Tận dụng tọa độ pixel siêu mịn c=X.Y (×4) trong chuỗi meta nếu có!
                cx_px = float(tx) * 64.0 + 32.0
                cy_px = float(ty) * 64.0 + 32.0
                if meta:
                    mc = re.search(r"(?:^|;)c=(\d+)\.(\d+)", meta)
                    if mc:
                        cx_px = float(int(mc.group(1)) * 4)
                        cy_px = float(int(mc.group(2)) * 4)
                nguyen_khi[map_id] = {
                    "map_id": map_id,
                    "map_name": mname,
                    "channel": ev_channel,
                    "cx": cx_px,
                    "cy": cy_px,
                    "radius": float(rad_t) * 64.0,
                    "rem_sec": max(0, int(rem_sec)),
                    "status": status,
                    "meta": meta,
                    "points": raw_pts if 0 <= raw_pts <= 120 else 0,
                    "etype": etype,
                }
            elif etype == 0x0E and phase in (1, 2):
                bia_vis = (tx > 0 or ty > 0) or ("v=1" in meta)
                bia_state = 0
                bia_done = 0
                bia_quiz: List[int] = []
                if meta:
                    ms = re.search(r"(?:^|;)s=(\d+)", meta)
                    if ms:
                        bia_state = int(ms.group(1))
                    mn = re.search(r"(?:^|;)n=(\d+)", meta)
                    if mn:
                        bia_done = int(mn.group(1))
                    mq = re.search(r"(?:^|;)q=([0-9.]+)", meta)
                    if mq:
                        bia_quiz = [int(x) for x in mq.group(1).split(".") if x.isdigit()]
                if bia_done == 0 and status:
                    m_st = re.search(r"(\d+)\s*/\s*5", status)
                    if m_st:
                        bia_done = int(m_st.group(1))
                truyen_thua_bia.setdefault(map_id, []).append(
                    {
                        "eid": eid,
                        "map_id": map_id,
                        "map_name": mname or MAP_ID_TO_NAME.get(map_id, f"Map #{map_id}"),
                        "channel": ev_channel,
                        "tx": int(tx),
                        "ty": int(ty),
                        "rem_sec": max(0, int(rem_sec)),
                        "status": status,
                        "meta": meta,
                        "visible": bia_vis,
                        "state": bia_state,
                        "done_cnt": bia_done,
                        "quiz": bia_quiz,
                        "phase": int(phase),
                        "etype": etype,
                    }
                )
            elif etype == 0x16 and phase in (1, 2):
                # Sự kiện Uyên Khích:
                # - Pha 1/2: meta="r=40.62.1|30.44.1|17.63.1;g=1;p=0"
                # - Pha 3 (Boss chết): meta="r=...;m=82.14.4;g=3;p=67;t=380;c=85.15;q=2"
                #   (m=tx.ty là CỔNG UYÊN MÔN, c=tx.ty là RƯƠNG UYÊN KHÍCH — tuyệt đối phân biệt 2 tọa độ này!)
                rifts: List[tuple] = []
                stage_g = 1
                uyen_ap_pct = 0
                chest_xy = None
                gate_xy = None
                if meta:
                    mr = re.search(r"(?:^|;)r=([0-9.|]+)", meta)
                    if mr:
                        for seg in mr.group(1).split("|"):
                            pts_r = seg.split(".")
                            if len(pts_r) >= 3 and all(p.isdigit() for p in pts_r[:3]):
                                rifts.append((int(pts_r[0]), int(pts_r[1]), int(pts_r[2])))
                    mg = re.search(r"(?:^|;)g=(\d+)", meta)
                    if mg:
                        stage_g = int(mg.group(1))
                    mc = re.search(r"(?:^|;)c=(\d+)\.(\d+)", meta)
                    if mc:
                        chest_xy = (int(mc.group(1)) * 64.0 + 32.0, int(mc.group(2)) * 64.0 + 32.0)
                    mm = re.search(r"(?:^|;)m=(\d+)\.(\d+)", meta)
                    if mm:
                        gate_xy = (int(mm.group(1)) * 64.0 + 32.0, int(mm.group(2)) * 64.0 + 32.0)
                m_ap = re.search(r"(\d{1,3})\s*%", status)
                if m_ap:
                    uyen_ap_pct = int(m_ap.group(1))
                uyen_khich[map_id] = {
                    "eid": eid,
                    "map_id": map_id,
                    "map_name": mname or MAP_ID_TO_NAME.get(map_id, f"Map #{map_id}"),
                    "channel": ev_channel,
                    "tx": int(tx),
                    "ty": int(ty),
                    "cx": float(tx) * 64.0 + 32.0,
                    "cy": float(ty) * 64.0 + 32.0,
                    "chest_xy": chest_xy,
                    "gate_xy": gate_xy,
                    "radius": max(256.0, float(rad_t) * 64.0),
                    "rem_sec": max(0, int(rem_sec)),
                    "phase": int(phase),
                    "status": status,
                    "progress_str": progress_str,
                    "meta": meta,
                    "rifts": rifts,
                    "stage_g": stage_g,
                    "uyen_ap_pct": uyen_ap_pct,
                    "etype": etype,
                }
            elif etype == 0x11 and phase in (1, 2):
                # Sự kiện Quy Khư Triều Tịch (etype=0x11): meta="d=4095" (bitmask 12 Khư Bảo lưới 4x3) / "d=0;r=1" (Triều sắp lên: rời bãi!)
                dig_mask = 0
                rising_warn = False
                if meta:
                    md = re.search(r"(?:^|;)d=(\d+)", meta)
                    if md:
                        dig_mask = int(md.group(1))
                    mr = re.search(r"(?:^|;)r=(\d+)", meta)
                    if mr and int(mr.group(1)) > 0:
                        rising_warn = True
                st_low = (status or "").lower()
                if "rời bãi" in st_low or "sắp lên" in st_low:
                    tide_phase = "leave"
                elif "triều lên" in st_low or "hải thú" in st_low:
                    tide_phase = "monsters"
                else:
                    tide_phase = "dig"
                if rising_warn and tide_phase == "dig":
                    tide_phase = "leave"
                quy_khu_tide[map_id] = {
                    "eid": eid,
                    "map_id": map_id,
                    "map_name": mname or MAP_ID_TO_NAME.get(map_id, f"Map #{map_id}"),
                    "channel": ev_channel,
                    "tx": int(tx),
                    "ty": int(ty),
                    "cx": float(tx) * 64.0 + 32.0,
                    "cy": float(ty) * 64.0 + 32.0,
                    "radius": max(832.0, float(rad_t) * 64.0),
                    "rem_sec": max(0, int(rem_sec)),
                    "phase": int(phase),
                    "tide_phase": tide_phase,
                    "dig_mask": dig_mask,
                    "rising_warn": rising_warn,
                    "status": status,
                    "meta": meta,
                    "etype": etype,
                }
            elif etype == 0x0F and phase in (1, 2) and (tx > 0 or ty > 0):
                # Sự kiện Linh Thú Xuất Thế (etype=0x0f — KHÔNG phải khe nứt Khai Khẩu!):
                # status mẫu: "Địa Hư Không Thú · 25% · hồn khiếu 2/3"
                hp_pct_lt = 100.0
                m_hp_lt = re.search(r"(\d{1,3})\s*%", status or "")
                if m_hp_lt:
                    hp_pct_lt = float(int(m_hp_lt.group(1)))
                tier_lt = -1
                st_strip = (status or "").strip()
                for t_idx, t_pref in enumerate(("Phàm ", "Linh ", "Huyền ", "Địa ", "Thiên ", "Thần ")):
                    if st_strip.startswith(t_pref):
                        tier_lt = t_idx
                        break
                linh_thu_xuat_the[map_id] = {
                    "eid": eid,
                    "etype": etype,
                    "phase": int(phase),
                    "map_id": map_id,
                    "map_name": mname or MAP_ID_TO_NAME.get(map_id, f"Map #{map_id}"),
                    "channel": ev_channel,
                    "tx": int(tx),
                    "ty": int(ty),
                    "cx": float(tx) * 64.0 + 32.0,
                    "cy": float(ty) * 64.0 + 32.0,
                    "rem_sec": max(0, int(rem_sec)),
                    "hp_pct": hp_pct_lt,
                    "tier": tier_lt,
                    "status": status,
                }
            elif etype == 0x10 and phase in (1, 2) and (tx > 0 or ty > 0):
                # Sự kiện Thượng Giới: Đoạt Xá Tà Tu (tách hoàn toàn khỏi Khai Khẩu!)
                hu_left_dx = 4
                m_hu = re.search(r"Hũ\s+(\d+)\s*/\s*(\d+)", status)
                if m_hu:
                    hu_left_dx = int(m_hu.group(1))
                is_leader_dx = "thủ lĩnh" in status.lower()
                leader_hp_dx = 100
                if is_leader_dx:
                    m_lhp = re.search(r"(\d+)\s*%", status)
                    if m_lhp:
                        leader_hp_dx = int(m_lhp.group(1))
                doat_xa_ta_tu[map_id] = {
                    "eid": eid,
                    "etype": etype,
                    "phase": int(phase),
                    "map_id": map_id,
                    "map_name": mname or MAP_ID_TO_NAME.get(map_id, f"Map #{map_id}"),
                    "channel": ev_channel,
                    "tx": int(tx),
                    "ty": int(ty),
                    "cx": float(tx) * 64.0 + 32.0,
                    "cy": float(ty) * 64.0 + 32.0,
                    "rem_sec": max(0, int(rem_sec)),
                    "status": status,
                    "hu_left": hu_left_dx,
                    "is_leader": is_leader_dx,
                    "leader_hp_pct": leader_hp_dx,
                }
            elif (
                # WHITELIST TUYỆT ĐỐI: CHỈ đúng 6 loại cổng khe nứt / bí cảnh có Khai Khẩu
                # (0x01 Kim Quang Linh Vực, 0x05 Cổ Phủ, 0x12 Lôi Kiếp, 0x13 Huyết Hải, 0x14 Hư Thiên, 0x15 Vạn Yêu)
                # -> Tuyệt đối KHÔNG BAO GIỜ nhầm Đoạt Xá Tà Tu (0x10), Dị Bảo (0x04), Linh Thú (0x0f)...!
                etype in (0x01, 0x05, 0x12, 0x13, 0x14, 0x15)
                and phase in (1, 2)
                and (tx > 0 or ty > 0)
            ):
                khai_khau_rifts.setdefault(map_id, []).append(
                    {
                        "eid": eid,
                        "portal_eid": 1_000_000 + eid,
                        "etype": etype,
                        "phase": int(phase),
                        "map_id": map_id,
                        "map_name": mname or MAP_ID_TO_NAME.get(map_id, f"Map #{map_id}"),
                        "channel": ev_channel,
                        "tx": int(tx),
                        "ty": int(ty),
                        "cx": float(tx) * 64.0 + 32.0,
                        "cy": float(ty) * 64.0 + 32.0,
                        "rem_sec": max(0, int(rem_sec)),
                        "status": status,
                        "owner": strs[2],
                    }
                )
        return {
            "loi_van": loi_van,
            "nguyen_khi": nguyen_khi,
            "truyen_thua_bia": truyen_thua_bia,
            "uyen_khich": uyen_khich,
            "liet_phung": liet_phung,
            "doat_xa_ta_tu": doat_xa_ta_tu,
            "quy_khu_tide": quy_khu_tide,
            "khai_khau_rifts": khai_khau_rifts,
            "linh_thu_xuat_the": linh_thu_xuat_the,
            "thuong_gioi_upcoming": thuong_gioi_upcoming,
            "thuong_gioi_seen": thuong_gioi_seen,
            "map_event_completed": map_event_completed,
            "active_map_events_0x7b": active_map_events_0x7b,
        }


    @staticmethod
    def _parse_dungeon_state_0x7f(sub: bytes) -> Optional[dict]:
        """
        Giải mã đầy đủ gói trạng thái Bí cảnh Linh Vực / Khe Nứt RECV 0x7F:
        - `map_id`: zigzag varint (>= 200)
        - `flags`: mảng byte trạng thái (Boss, 3 Trận Nhãn, các trụ Ngũ Hành / ô Ảo Trận / rương cơ quan)
        - `linh_khi`: điểm Linh Khí chính xác (`tail_vs[0]`, vd 0 -> 589)
        - `fox_xy`: tọa độ pixel sống của Linh Hồ (`(tail_vs[2]*4, tail_vs[3]*4)`) khi đang có Linh Hồ Dẫn Lộ!
        """
        if len(sub) < 16 or sub[0] != 0x7F:
            return None
        mid_z, off = _read_varint(sub, 1)
        if mid_z is None:
            return None
        map_id = _zigzag_decode(mid_z)
        if map_id < 100:
            return None
        cnt, off = _read_varint(sub, off)
        if cnt is None or off + cnt >= len(sub):
            return {"map_id": map_id, "linh_khi": 0, "flags": [], "fox_xy": None}
        flags = list(sub[off : off + cnt])
        off += cnt
        # Đọc 1 byte đánh dấu (vd 0x0b) rồi danh sách zigzag varint phần đuôi:
        # [linh_khi, unk, fox_x_div4, fox_y_div4, ...]
        linh_khi = 0
        fox_xy: Optional[Tuple[int, int]] = None
        if off < len(sub):
            _tag, off = _read_varint(sub, off)
            tvs: List[int] = []
            while off < len(sub) and len(tvs) < 6:
                vz, off = _read_varint(sub, off)
                if vz is None:
                    break
                tvs.append(_zigzag_decode(vz))
            if tvs and 0 <= tvs[0] <= 50000:
                linh_khi = int(tvs[0])
            if len(tvs) >= 4 and 50 <= tvs[2] <= 8000 and 50 <= tvs[3] <= 8000:
                fox_xy = (int(tvs[2]) * 4, int(tvs[3]) * 4)
        return {
            "map_id": map_id,
            "linh_khi": linh_khi,
            "flags": flags,
            "fox_xy": fox_xy,
        }


    @staticmethod
    def _parse_loi_van_bolt_0x61(sub: bytes) -> Optional[dict]:
        """Giải mã gói RECV 0x61 subtype 0x01: tia sét cảnh báo (mode=4) hoặc đã giáng (mode=5) của Lôi Vân Tụ Đỉnh."""
        if len(sub) < 24 or sub[0] != 0x61 or sub[1] != 0x01:
            return None
        pid_z, off = _read_varint(sub, 2)
        if pid_z is None or off + 4 >= len(sub):
            return None
        mode = sub[off]
        if mode not in (4, 5):
            return None
        off += 3  # [mode, wave_part, b_b]
        # Trường thứ 4 là sát thương (varint 1-2 byte khi trúng sét mode=5, 0x00 khi né/cảnh báo)
        _dmg_z, off = _read_varint(sub, off)
        if _dmg_z is None or off >= len(sub):
            return None
        x_z, off = _read_varint(sub, off)
        y_z, off = _read_varint(sub, off)
        if x_z is None or y_z is None or off + 8 > len(sub):
            return None
        x = _zigzag_decode(x_z)
        y = _zigzag_decode(y_z)
        if not (0 < x < 30000 and 0 < y < 30000):
            return None
        try:
            r, dur = struct.unpack_from("<ff", sub, off)
        except struct.error:
            return None
        if not (15.0 <= r <= 250.0 and 0.0 <= dur <= 10.0):
            return None
        return {
            "target_pid": _zigzag_decode(pid_z),
            "mode": mode,
            "x": float(x),
            "y": float(y),
            "r": float(r),
            "dur": float(dur),
        }


