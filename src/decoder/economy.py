"""PacketDecoder mixin: economy."""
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


class EconomyMixin:
    @staticmethod
    def _parse_loot_drop_0x4e(sub: bytes) -> Optional[dict]:
        """
        Giải mã gói RECV 0x4e (đồ rơi ra đất / rương / trang bị Boss có metadata):
        drop_id, item_id, qty, x, y, owner_pid (0 = vô chủ), owner_lock_sec.
        """
        try:
            off = 1
            did_z, off = _read_varint(sub, off)
            iid_z, off = _read_varint(sub, off)
            qty_z, off = _read_varint(sub, off)
            f3, off = _read_varint(sub, off)
            if None in (did_z, iid_z, qty_z, f3) or off >= len(sub):
                return None
            # Trang bị Boss có chuỗi metadata đặt ngay sau f3 (meta_len > 0), còn đồ thường/rương là 0x00 0x00
            b_next = sub[off]
            off += 1
            meta_str = ""
            rarity = -1
            if b_next == 0:
                if off < len(sub) and sub[off] == 0:
                    off += 1
            else:
                if off + b_next + 1 > len(sub):
                    return None
                meta_str = sub[off : off + b_next].decode("utf-8", errors="ignore")
                off += b_next + 1  # chuỗi metadata chỉ số trang bị + byte phân cách 0x00
                # Rarity từ chuỗi B...~<enhance>.<rarity> (0=Trắng, 1=Xanh, 2=Vàng/Hiếm, 3=Thượng/Tím, 4=Cực phẩm/Cam; U...~B...=Đỏ)
                if meta_str.startswith("U") and "~B" in meta_str:
                    rarity = 5
                elif "~" in meta_str:
                    er = meta_str.split("~", 1)[1].split("..", 1)[0].split(".")
                    if len(er) >= 2 and er[1].isdigit():
                        rarity = int(er[1])
            x_z, off = _read_varint(sub, off)
            y_z, off = _read_varint(sub, off)
            sx_z, off = _read_varint(sub, off)
            sy_z, off = _read_varint(sub, off)
            own_z, off = _read_varint(sub, off)
            if None in (x_z, y_z, sx_z, sy_z, own_z):
                return None
            owner_pid = _zigzag_decode(own_z)
            owner_lock_sec = 0.0
            if owner_pid > 0:
                owner_lock_sec = 30.0
                if len(sub) - off >= 15:
                    try:
                        val = struct.unpack_from("<f", sub, len(sub) - 9)[0]
                        if 0.0 <= val <= 60.0:
                            owner_lock_sec = float(val)
                    except Exception as _exc:
                        log_suppressed('economy._parse_loot_drop_0x4e', _exc)
            return {
                "drop_id": _zigzag_decode(did_z),
                "item_id": _zigzag_decode(iid_z),
                "qty": _zigzag_decode(qty_z),
                "x": _zigzag_decode(x_z),
                "y": _zigzag_decode(y_z),
                "owner_pid": owner_pid,
                "owner_lock_sec": owner_lock_sec,
                "meta": meta_str,
                "rarity": rarity,
            }
        except Exception:
            return None


    @staticmethod
    def _rebuild_specialty_inventory(ch: CharacterState) -> None:
        """Hợp nhất dữ liệu kho phụ dùng chung tài khoản từ 0xce (theo tab) và 0xcf, chống trùng lặp theo (item_id, bound)."""
        dedup: Dict[Tuple[int, bool], int] = {}
        covered_ids = set()
        for tab_items in ch.specialty_tabs.values():
            for it in tab_items:
                iid = int(it["item_id"])
                bnd = bool(it.get("bound", False))
                qty = int(it["qty"])
                if iid > 0 and qty > 0:
                    covered_ids.add(iid)
                    key = (iid, bnd)
                    if qty > dedup.get(key, 0):
                        dedup[key] = qty
        for iid, qty in ch.specialty_cf_map.items():
            if iid not in covered_ids and qty > 0:
                key = (int(iid), False)
                if qty > dedup.get(key, 0):
                    dedup[key] = int(qty)
        ch.specialty_inventory = [
            {"item_id": iid, "qty": qty, "slot": -1, "bound": bnd, "shared": True}
            for (iid, bnd), qty in sorted(dedup.items())
        ]


    def _parse_specialty_bag_0xcf(self, sub: bytes, ch: CharacterState, result: Dict[str, object]) -> None:
        """Giải mã RECV 0xcf: danh sách tổng hợp vật phẩm giao dịch được ở các túi phụ ('5301:95,5302:14,...')."""
        try:
            txt = sub[1:].decode("utf-8", errors="ignore")
            cf_map: Dict[int, int] = {}
            for m in re.finditer(r"\b(\d{3,6}):(\d+)\b", txt):
                iid = int(m.group(1))
                qty = int(m.group(2))
                if iid > 0 and qty > 0:
                    cf_map[iid] = qty
            if cf_map:
                ch.specialty_cf_map = cf_map
                self._rebuild_specialty_inventory(ch)
                ch.last_updated = datetime.now().strftime("%H:%M:%S")
                result["char_updated"] = True
        except Exception as _exc:
            log_suppressed('economy._parse_specialty_bag_0xcf', _exc)


    def _parse_specialty_tab_0xce(self, sub: bytes, ch: CharacterState, result: Dict[str, object]) -> None:
        """Giải mã RECV 0xce: chi tiết 1 tab túi phụ ('6911:249:237:4,b6911:35,...')."""
        try:
            if len(sub) < 4:
                return
            tab_id = int(sub[1])
            txt = sub[2:].decode("utf-8", errors="ignore")
            tradeable_map: Dict[int, int] = {}
            bound_map: Dict[int, int] = {}
            for tok in re.split(r"[,;\x00-\x1f]+", txt):
                tok = tok.strip()
                if not tok or ":" not in tok:
                    continue
                if tok.startswith("b") and tok[1:2].isdigit():
                    parts = tok[1:].split(":")
                    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                        iid, bq = int(parts[0]), int(parts[1])
                        if iid > 0 and bq > 0:
                            bound_map[iid] = max(bound_map.get(iid, 0), bq)
                elif tok[0].isdigit():
                    parts = tok.split(":")
                    if len(parts) >= 3 and parts[0].isdigit() and parts[1].isdigit() and parts[2].isdigit():
                        iid = int(parts[0])
                        total_q = int(parts[1])
                        trade_q = int(parts[2])
                        if iid > 0:
                            if trade_q > 0:
                                tradeable_map[iid] = trade_q
                            if total_q > trade_q:
                                bound_map[iid] = max(bound_map.get(iid, 0), total_q - trade_q)
            tab_items: List[dict] = []
            for iid in sorted(set(tradeable_map.keys()) | set(bound_map.keys())):
                if tradeable_map.get(iid, 0) > 0:
                    tab_items.append({"item_id": iid, "qty": tradeable_map[iid], "slot": -1, "bound": False})
                if bound_map.get(iid, 0) > 0:
                    tab_items.append({"item_id": iid, "qty": bound_map[iid], "slot": -1, "bound": True})
            if tab_items:
                ch.specialty_tabs[tab_id] = tab_items
                self._rebuild_specialty_inventory(ch)
                ch.last_updated = datetime.now().strftime("%H:%M:%S")
                result["char_updated"] = True
        except Exception as _exc:
            log_suppressed('economy._parse_specialty_tab_0xce', _exc)


    @staticmethod
    def _parse_stall_listings_0x81(sub: bytes) -> Optional[List[dict]]:
        """Giải mã RECV 0x81 01 (Sạp cá nhân Hoán Bảo Đài: Linh Văn Đỏ, Trang bị, Ấn, Pháp Bảo)."""
        if len(sub) < 5 or sub[0] != 0x81 or sub[1] != 0x01:
            return None
        try:
            o = 2
            _tot, o = _read_varint(sub, o)
            _pg, o = _read_varint(sub, o)
            cnt, o = _read_varint(sub, o)
            if cnt is None or cnt < 0 or cnt > 200:
                return None
            items: List[dict] = []
            for _ in range(cnt):
                lid_z, o = _read_varint(sub, o)
                iid_z, o = _read_varint(sub, o)
                if lid_z is None or iid_z is None or o >= len(sub):
                    break
                ml = sub[o]
                o += 1
                if o + ml > len(sub):
                    break
                meta = sub[o : o + ml].decode("utf-8", errors="ignore")
                o += ml
                pr_z, o = _read_varint(sub, o)
                _f1, o = _read_varint(sub, o)
                _ts1, o = _read_varint(sub, o)
                _ts2, o = _read_varint(sub, o)
                if pr_z is None:
                    break
                flag_val = int(_f1) if _f1 is not None else -1
                items.append(
                    {
                        "listing_id": _zigzag_decode(lid_z),
                        "item_id": _zigzag_decode(iid_z),
                        "price": _zigzag_decode(pr_z),
                        "flag": flag_val,
                        "currency": "LT" if flag_val == 0 else ("TT" if flag_val > 0 else "UNKNOWN"),
                        "meta": meta,
                    }
                )
            return items
        except Exception:
            return None

    @staticmethod
    def _parse_my_stall_listings_0x81(sub: bytes) -> Optional[List[dict]]:
        """Giải mã RECV 0x81 02 (Danh sách sạp cá nhân đang treo / đã bán / hết hạn của chính nhân vật)."""
        if len(sub) < 6 or sub[0] != 0x81 or sub[1] != 0x02:
            return None
        try:
            o = 2
            _max_slots, o = _read_varint(sub, o)
            _v1, o = _read_varint(sub, o)
            _v2, o = _read_varint(sub, o)
            cnt, o = _read_varint(sub, o)
            if cnt is None or cnt < 0 or cnt > 100:
                return None
            items: List[dict] = []
            for _ in range(cnt):
                lid_z, o = _read_varint(sub, o)
                iid_z, o = _read_varint(sub, o)
                mlen, o = _read_varint(sub, o)
                if None in (lid_z, iid_z, mlen) or mlen < 0 or o + mlen > len(sub):
                    break
                meta = sub[o : o + mlen].decode("utf-8", errors="ignore")
                o += mlen
                pr_z, o = _read_varint(sub, o)
                if pr_z is None or o >= len(sub):
                    break
                flag_val = int(sub[o])
                o += 1
                _t1, o = _read_varint(sub, o)
                _t2, o = _read_varint(sub, o)
                if _t1 is None or _t2 is None or o >= len(sub):
                    break
                status = int(sub[o])  # 0=đang bán, 1=đã bán, 2=hết hạn
                o += 1
                fee_z, o = _read_varint(sub, o)
                if fee_z is None:
                    break
                tail_vals: List[int] = []
                for _ in range(6):
                    tv, o = _read_varint(sub, o)
                    if tv is None:
                        break
                    tail_vals.append(_zigzag_decode(tv))
                if len(tail_vals) < 6:
                    break
                iid = _zigzag_decode(iid_z)
                claimed_lt = max(0, tail_vals[0])
                tax_lt = max(0, tail_vals[5])
                items.append(
                    {
                        "listing_id": _zigzag_decode(lid_z),
                        "item_id": iid,
                        "name": resolve_market_item_name(iid, meta),
                        "price": max(0, _zigzag_decode(pr_z)),
                        "flag": flag_val,
                        "currency": "LT" if flag_val == 0 else "TT",
                        "status": status,
                        "fee": max(0, _zigzag_decode(fee_z)),
                        "claimed_lt": claimed_lt,
                        "tax_lt": tax_lt,
                        "sold_ts": max(0, tail_vals[2]),
                        "unclaimed": (status == 1 and claimed_lt <= tax_lt),
                        "meta": meta,
                    }
                )
            return items
        except Exception:
            return None

    @staticmethod
    def _parse_market_history_0x73_05(sub: bytes) -> Optional[List[dict]]:
        """Giải mã gói RECV 0x73 05: Lịch sử giao dịch Hoán Bảo Đài của chính nhân vật (tối đa 100 giao dịch gần nhất)."""
        if len(sub) < 6 or sub[0] != 0x73 or sub[1] != 0x05:
            return None
        try:
            o = 2
            cnt, o = _read_varint(sub, o)
            if cnt is None or cnt < 0 or cnt > 250:
                return None
            out: List[dict] = []
            for _ in range(cnt):
                vals: List[int] = []
                raw_vals: List[int] = []
                for _k in range(10):
                    rv, o = _read_varint(sub, o)
                    if rv is None:
                        break
                    raw_vals.append(rv)
                    vals.append(_zigzag_decode(rv))
                if len(vals) < 10:
                    break
                ts = max(0, vals[0])
                side_raw = raw_vals[1]
                cur_raw = raw_vals[2]
                iid = max(0, vals[3])
                qty = max(1, vals[5])
                total_price = max(0, vals[6])
                fee = max(0, vals[8])
                if ts <= 0 or iid <= 0:
                    continue
                out.append(
                    {
                        "ts": ts,
                        "side": "sell" if side_raw == 0 else "buy",
                        "currency": "LT" if cur_raw == 0 else "TT",
                        "item_id": iid,
                        "name": resolve_market_item_name(iid),
                        "qty": qty,
                        "total_price": total_price,
                        "fee": fee,
                    }
                )
            return out
        except Exception:
            return None


    @staticmethod
    def _parse_market_summary_0x73(sub: bytes) -> List[dict]:
        """Giải mã gói RECV 0x73 04: toàn bộ bảng tổng hợp Chợ (giá bán, giá mua, SL, giá TB, Vol)."""
        items: List[dict] = []
        try:
            off = 2
            cnt, off = _read_varint(sub, off)
            if cnt is None or cnt <= 0 or cnt > 2000:
                return items
            for _ in range(cnt):
                iz, off = _read_varint(sub, off)
                aq, off = _read_varint(sub, off)
                ap, off = _read_varint(sub, off)
                bp, off = _read_varint(sub, off)
                bq, off = _read_varint(sub, off)
                if None in (iz, aq, ap, bp, bq) or off + 4 > len(sub):
                    break
                avg_price = struct.unpack_from("<f", sub, off)[0]
                off += 4
                vz, off = _read_varint(sub, off)
                if vz is None:
                    break
                items.append(
                    {
                        "item_id": _zigzag_decode(iz),
                        "ask_qty": _zigzag_decode(aq),
                        "ask_price": _zigzag_decode(ap),
                        "bid_price": _zigzag_decode(bp),
                        "bid_qty": _zigzag_decode(bq),
                        "avg_price": round(float(avg_price), 1),
                        "vol": _zigzag_decode(vz),
                    }
                )
        except Exception as _exc:
            log_suppressed('economy._parse_market_summary_0x73', _exc)
        return items


    @staticmethod
    def _parse_bazaar_0x9b(sub: bytes) -> Optional[Tuple[str, object]]:
        """
        Giải mã gói Chợ Trời (Tứ Hải Phường Thị, map_id=82) RECV 0x9B (0 desync):
        - 0x9B 0x00: Danh sách tất cả sạp đang mở trên map [{stall_id, pid, seller, title, icon_count}]
        - 0x9B 0x01: Chi tiết toàn bộ mặt hàng & giá trong 1 sạp {stall_id, pid, seller, title, items: [...]}
        """
        if len(sub) < 4 or sub[0] != 0x9B:
            return None
        kind = sub[1]
        n = len(sub)
        if kind == 0x00:
            cnt, off = _read_varint(sub, 2)
            if cnt is None or not (0 <= cnt <= 128):
                return None
            stalls: List[dict] = []
            for _ in range(cnt):
                if off >= n:
                    break
                sid = int(sub[off])
                off += 1
                pid_z, off = _read_varint(sub, off)
                if pid_z is None:
                    break
                pid = _zigzag_decode(pid_z)
                if pid == 0:
                    continue
                nlen, off = _read_varint(sub, off)
                if nlen is None or nlen > 128 or off + nlen > n:
                    break
                seller = sub[off : off + nlen].decode("utf-8", errors="replace")
                off += nlen
                tlen, off = _read_varint(sub, off)
                if tlen is None or tlen > 256 or off + tlen > n:
                    break
                title = sub[off : off + tlen].decode("utf-8", errors="replace")
                off += tlen
                if off + 2 > n:
                    break
                off += 1  # flag
                icnt = int(sub[off])
                off += 1
                icons: List[str] = []
                for _i in range(icnt):
                    ilen, off = _read_varint(sub, off)
                    if ilen is None or off + ilen > n:
                        break
                    ic_s = sub[off : off + ilen].decode("utf-8", errors="ignore").strip()
                    if ic_s:
                        icons.append(ic_s)
                    off += ilen
                stalls.append(
                    {
                        "stall_id": sid,
                        "pid": pid,
                        "seller": seller,
                        "title": title,
                        "icon_count": icnt,
                        "icons": icons,
                    }
                )
            return ("list", stalls) if stalls else None
        if kind == 0x01:
            sid_z, off = _read_varint(sub, 2)
            pid_z, off = _read_varint(sub, off)
            if sid_z is None or pid_z is None or off >= n:
                return None
            nlen, off = _read_varint(sub, off)
            if nlen is None or nlen > 128 or off + nlen > n:
                return None
            seller = sub[off : off + nlen].decode("utf-8", errors="replace")
            off += nlen
            tlen, off = _read_varint(sub, off)
            if tlen is None or tlen > 256 or off + tlen > n:
                return None
            title = sub[off : off + tlen].decode("utf-8", errors="replace")
            off += tlen
            if off >= n:
                return None
            off += 1  # flag
            icnt, off = _read_varint(sub, off)
            if icnt is None or not (0 <= icnt <= 64):
                return None
            items: List[dict] = []
            for _ in range(icnt):
                lid_z, off = _read_varint(sub, off)
                iid_z, off = _read_varint(sub, off)
                qty_z, off = _read_varint(sub, off)
                if None in (lid_z, iid_z, qty_z) or off >= n:
                    break
                slen, off = _read_varint(sub, off)
                if slen is None or slen > 512 or off + slen > n:
                    break
                extra = sub[off : off + slen].decode("utf-8", errors="replace")
                off += slen
                if off >= n:
                    break
                off += 1  # flag2
                pr_z, off = _read_varint(sub, off)
                if pr_z is None:
                    break
                iid = _zigzag_decode(iid_z)
                items.append(
                    {
                        "lid": _zigzag_decode(lid_z),
                        "item_id": iid,
                        "name": _ITEM_ID_TO_NAME.get(iid, f"Vật phẩm #{iid}"),
                        "qty": max(1, _zigzag_decode(qty_z)),
                        "price": max(0, _zigzag_decode(pr_z)),
                        "extra": extra,
                    }
                )
            return (
                "detail",
                {
                    "stall_id": _zigzag_decode(sid_z),
                    "pid": _zigzag_decode(pid_z),
                    "seller": seller,
                    "title": title,
                    "items": items,
                },
            )
        return None


