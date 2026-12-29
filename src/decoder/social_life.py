"""PacketDecoder mixin: social_life."""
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


class SocialLifeMixin:
    @staticmethod
    def _check_toast_51_flags(text: str, result: Dict[str, object]) -> None:
        low = text.lower()
        if "còn 0 lượt tầm kinh" in low or "hết lượt tầm kinh" in low:
            result["ruins_exhausted"] = True
            result["ruins_left"] = 0
        else:
            m_rk = re.search(r"còn\s+(\d+)\s+lượt\s+tầm\s+kinh", low)
            if m_rk:
                result["ruins_left"] = int(m_rk.group(1))
        if "lại gần sạp hơn" in low:
            result["bazaar_too_far"] = True
        if "không có linh thảo ở đây" in low:
            result["gather_empty"] = True
        if "dừng mở rương uyên" in low:
            result["uyen_map_chest_interrupt"] = "hit" if "đánh trúng" in low else "moved"
        elif "lại gần rương uyên" in low:
            result["uyen_map_chest_interrupt"] = "too_far"
        elif "rương uyên không còn ở đây" in low:
            result["uyen_map_chest_interrupt"] = "gone"
        if "thoát chiến 5 giây" in low or "vừa giao chiến" in low:
            result["combat_ch_blocked"] = True
        if "vừa về làng" in low:
            result["unstuck_cd"] = True
        if "10 giây" in low and ("pk" in low or "giao chiến" in low or "chiến đấu" in low):
            result["pk_blocked"] = True
        if "gửi lời mời chậm thôi" in low:
            result["party_invite_cd"] = True
        if "đồ boss chưa nhặt được" in low:
            m_blk = re.search(r"còn\s+(\d+)\s*giây", low)
            result["boss_loot_lock_sec"] = int(m_blk.group(1)) if m_blk else 5
        if "đã có tổ đội" in low or "đang trong tổ đội" in low or "đã ở trong tổ đội" in low:
            result["party_invite_busy"] = True
        if "không còn đan hồi" in low:
            if "linh lực" in low:
                result["out_of_potion"] = "Hết đan hồi linh lực!"
            elif "sinh lực" in low or "máu" in low:
                result["out_of_potion"] = "Hết đan hồi sinh lực!"
            else:
                result["out_of_potion"] = "Hết đan hồi phục!"
        if (
            ("không đủ linh thạch" in low or "hết linh thạch" in low or "thiếu linh thạch" in low)
            and ("hồi sinh" in low or "hoàn hồn" in low or "tại chỗ" in low or "phù" in low or len(low) <= 65)
        ):
            result["revive_no_stones"] = True
        if "hành trang đã đầy" in low or "túi đã đầy" in low:
            result["bag_full"] = True
        if "là chiến lợi phẩm của " in low:
            result["loot_other_owner"] = True
        if "đã nhận quà con boss này qua nhân vật khác" in low or "không nhặt được đồ của nó" in low:
            result["boss_loot_same_device"] = True
        if "bi văn:" in low:
            m_bv = re.search(r'bi\s+văn\s*:\s*["“]([^"”]{4,80})["”]', text, re.IGNORECASE)
            if m_bv:
                q_txt = m_bv.group(1).strip()
                ans_el = SocialLifeMixin._solve_tan_van_riddle(q_txt)
                if ans_el:
                    result["tan_van_riddle"] = {"question": q_txt, "answer": ans_el}
        if "phù văn " in low:
            clean_tv = _RE_COLOR_TAG.sub("", text)
            m_tvr = re.search(r"(Phù văn [^\x00-\x1f]{4,140})", clean_tv)
            tvr_txt = m_tvr.group(1).strip() if m_tvr else clean_tv.strip()[:120]
            if "sáng rực" in low or "bia lộ" in low or "đúng" in low:
                result["tan_van_result"] = {"ok": True, "text": tvr_txt}
            elif "sai" in low or "tắt" in low or "thất bại" in low:
                result["tan_van_result"] = {"ok": False, "text": tvr_txt}
        if "linh văn" in low or "đã mua" in low or "mua thành công" in low:
            clean_mb = _RE_COLOR_TAG.sub("", text).strip()
            if clean_mb:
                result["stall_buy_toast"] = clean_mb[:180]
        # Bắt kết quả Khế Ước Linh Thú từ RECV 0x51 (kể cả luật mới Patch 26/12/2026: <=25% HP & tối đa 2 lần/con)
        if "khế ước" in low or "linh thú" in low or "túi thú" in low or "phù khế" in low:
            clean_bc = _RE_COLOR_TAG.sub("", text).strip()
            if "hụt 2 lần" in low or "không khế ước nó được nữa" in low:
                result["beast_capture_msg"] = {"kind": "max_attempts", "text": clean_bc[:140]}
            elif "hồi lên trên 25%" in low or ("khế ước đứt" in low and "không mất phù" in low) or "còn trên 25%" in low:
                result["beast_capture_msg"] = {"kind": "hp_above_25", "text": clean_bc[:140]}
            elif "người khác khế ước" in low or "đã chạy" in low or "biến mất" in low:
                result["beast_capture_msg"] = {"kind": "gone", "text": clean_bc[:140]}
            elif "khế ước đủ" in low or ("đủ 3 linh thú" in low) or ("mai hãy bắt" in low):
                result["beast_capture_msg"] = {"kind": "daily_limit", "text": clean_bc[:140]}
            elif (
                "không đủ phù" in low
                or "hết phù" in low
                or "không có phù" in low
                or "chưa có phù" in low
                or "thiếu phù" in low
                or "không đủ vật phẩm" in low
                or "không có vật phẩm" in low
            ) and ("khế" in low or "thú" in low or "phù" in low):
                result["beast_capture_msg"] = {"kind": "no_talisman", "text": clean_bc[:140]}
            elif ("túi thú" in low or "ô linh thú" in low or "linh thú đã đầy" in low or "đầy chỗ" in low) and ("đầy" in low or "hết chỗ" in low or "giới hạn" in low):
                result["beast_capture_msg"] = {"kind": "bag_full", "text": clean_bc[:140]}
            elif ("thành công" in low or "thu phục" in low) and ("khế ước" in low or "linh thú" in low):
                result["beast_capture_msg"] = {"kind": "ok", "text": clean_bc[:140]}
        if "lò đan:" in low and "đã xong" in low:
            result["alchemy_done"] = True
        # Nhận diện đầy đủ các mốc tiến độ Bí Cảnh (RECV 0x51 — kết hợp với RECV 0x7F trên map >= 200, tuyệt đối không nhầm Dị Hỏa!)
        if any(
            k in low
            for k in (
                "trận nhãn vỡ",
                "linh khí đạt bảo phẩm",
                "linh khí đạt linh phẩm",
                "rương cơ duyên",
                "cổng ra đã mở",
                "đã giải:",
                "ngươi đã mở một rương của",
                "bước qua cổng ra",
            )
        ):
            clean_dg = _RE_COLOR_TAG.sub("", text).strip()[:160]
            dg_ev: Optional[dict] = None
            if "rương cơ duyên bảo phẩm" in low or "rương cơ duyên linh phẩm" in low or "rương cơ duyên phàm phẩm" in low:
                dg_ev = {"kind": "final_chest_opened", "text": clean_dg}
            elif "bước qua cổng ra" in low:
                dg_ev = {"kind": "exited", "text": clean_dg}
            elif "rương cơ duyên hiện ra" in low or "cổng ra đã mở" in low:
                dg_ev = {"kind": "boss_down", "text": clean_dg}
            elif "linh khí đạt bảo phẩm" in low:
                dg_ev = {"kind": "tier_bao", "text": clean_dg}
            elif "linh khí đạt linh phẩm" in low:
                dg_ev = {"kind": "tier_linh", "text": clean_dg}
            elif "trận nhãn vỡ" in low:
                m_eb = re.search(r"\((\d+)\s*/\s*(\d+)\)", clean_dg)
                dg_ev = {
                    "kind": "eye_broken",
                    "cur": int(m_eb.group(1)) if m_eb else 0,
                    "tot": int(m_eb.group(2)) if m_eb else 3,
                    "text": clean_dg,
                }
            elif "ngươi đã mở một rương của" in low:
                dg_ev = {"kind": "minigame_chest_limit", "text": clean_dg}
            elif "đã giải:" in low and any(
                g in low for g in ("ngũ hành trận", "linh hồ dẫn lộ", "ảo trận mê lộ", "ký ức thạch trận")
            ):
                gname = "minigame"
                for gk in ("Ngũ Hành Trận", "Linh Hồ Dẫn Lộ", "Ảo Trận Mê Lộ", "Ký Ức Thạch Trận"):
                    if gk.lower() in low:
                        gname = gk
                        break
                dg_ev = {"kind": "minigame_solved", "game": gname, "text": clean_dg}
            if dg_ev is not None:
                result["dungeon_event"] = dg_ev
                ev_list = result.get("dungeon_events")
                if isinstance(ev_list, list):
                    ev_list.append(dg_ev)
                else:
                    result["dungeon_events"] = [dg_ev]
        if "khai lô:" in low:
            clean_al = _RE_COLOR_TAG.sub("", text)
            m_al = re.search(r"Khai lô:\s*([^,\(\x00-\x1f]{2,48})", clean_al)
            pill_nm = m_al.group(1).strip() if m_al else "Đan dược"
            wait_sec = 0
            m_hr = re.search(r"(\d+)\s*giờ", low)
            m_mn = re.search(r"(\d+)\s*phút", low)
            m_sc = re.search(r"(\d+)\s*giây", low)
            if m_hr:
                wait_sec += int(m_hr.group(1)) * 3600
            if m_mn:
                wait_sec += int(m_mn.group(1)) * 60
            if m_sc:
                wait_sec += int(m_sc.group(1))
            result["alchemy_started_info"] = {
                "pill_name": pill_nm,
                "wait_sec": wait_sec,
            }

        # Bắt kết quả câu cá từ RECV 0x51 (Câu được ..., Vớt được ..., Hụt / đứt dây, Hết mồi) — chống lặp trong cùng gói 0xde
        if "câu được " in low or "vớt được " in low:
            clean_f = _RE_COLOR_TAG.sub("", text)
            m_f = re.search(r"((?:Câu được|Vớt được) [^\x00-\x1f]{3,160})", clean_f)
            if m_f:
                ev_f = {"type": "caught", "text": m_f.group(1).strip()}
                result["fishing_event"] = ev_f
                if ev_f not in result["fishing_events"]:
                    result["fishing_events"].append(ev_f)
        elif (
            "hụt, cá đã nhả mồi" in low
            or "đã nhả mồi" in low
            or "đứt dây" in low
            or "cá đã chạy thoát" in low
            or "cá đã tuột" in low
            or "thử thách thất bại" in low
            or "bóng cá biến mất" in low
        ):
            clean_f = _RE_COLOR_TAG.sub("", text)
            m_f = re.search(r"((?:Hụt|Đứt dây|Cá đã|Thử thách|Bóng cá)[^\x00-\x1f]{4,120})", clean_f)
            ev_f = {"type": "missed", "text": m_f.group(1).strip() if m_f else "Hụt cá."}
            result["fishing_event"] = ev_f
            if ev_f not in result["fishing_events"]:
                result["fishing_events"].append(ev_f)
        elif (("không có mồi" in low or "hết mồi" in low or "không còn mồi" in low) and "câu" in low) or "không đủ mồi" in low:
            ev_f = {"type": "no_bait", "text": "Hết mồi câu!"}
            result["fishing_event"] = ev_f
            if ev_f not in result["fishing_events"]:
                result["fishing_events"].append(ev_f)

        # Bắt điểm Thiện duyên hiện tại (X/300) từ RECV 0x51
        if "thiện duyên" in low:
            m_td = re.search(r"thiện\s+duyên\s*\(\s*(\d+)\s*/\s*300\s*\)", low)
            if m_td:
                result["thien_duyen"] = int(m_td.group(1))

        # Bắt thông báo Hộ đạo / Thiện duyên từ RECV 0x51 để đưa vào ô Tin Nhanh của từng nhân vật
        if "hộ đạo" in low or ("thiện duyên" in low and ("hôm nay" in low or "tích lũy" in low or "môn công" in low)):
            clean_hd = _RE_COLOR_TAG.sub("", text)
            m_hd = re.search(r"((?:Hộ đạo|\+\d+\s+Thiện duyên)[^\x00-\x1f]{4,220})", clean_hd, re.IGNORECASE)
            msg_hd = m_hd.group(1).strip() if m_hd else ""
            hd_list = result.get("ho_dao_msgs")
            if msg_hd and isinstance(hd_list, list) and msg_hd not in hd_list:
                hd_list.append(msg_hd)

        # Bắt các tin riêng hữu ích từ RECV 0x51 để đưa thẳng vào ô Tin Nhanh của từng nhân vật
        p_list = result.get("personal_notices")
        if isinstance(p_list, list):
            seen_p_msgs = {str(x.get("msg", "")) for x in p_list if isinstance(x, dict)}

            def _add_p(cat: str, msg_txt: str) -> None:
                m_clean = msg_txt.strip().rstrip("Q").strip()
                if m_clean and m_clean not in seen_p_msgs:
                    seen_p_msgs.add(m_clean)
                    p_list.append({"category": cat, "msg": m_clean})

            clean_p = _RE_COLOR_TAG.sub("", text)
            clean_parts = [s.strip() for s in re.split(r"[\x00-\x1f]+", clean_p) if len(s.strip()) >= 2]
            raw_parts = [s.strip() for s in re.split(r"[\x00-\x1f]+", clean_p) if s.strip()]
            if "tranh_phong.dong" in low:
                idx_tp = next((i for i, s in enumerate(clean_parts) if "tranh_phong.dong" in s.lower()), -1)
                if idx_tp >= 0 and idx_tp + 2 < len(clean_parts):
                    b_nm = clean_parts[idx_tp + 1]
                    dmg_s = clean_parts[idx_tp + 2]
                    # Đây là tổng sát thương CẢ BANG (Bang hội Tranh Phong), KHÔNG phải sát thương riêng từng acc!
                    result["guild_boss_dmg"] = f"⚔ Bang Tranh Phong [{b_nm}]: {dmg_s}"
            if "quà hạ " in low:
                m_qh = re.search(r"(Quà hạ [^\x00-\x1f]{6,260})", clean_p)
                if m_qh:
                    _add_p("boss_reward", f"🎁 {m_qh.group(1).strip()}")
                    # Kênh dự phòng khi server chỉ gửi 0x51 'Quà hạ <Boss>:' mà không gửi 0x5a (vd Tử Tiêu Tinh Long)
                    if result.get("boss_killed") is None:
                        m_bn = re.search(r"Quà hạ\s+([^:]{2,60}):", m_qh.group(1))
                        result["boss_killed"] = {
                            "boss_name": m_bn.group(1).strip() if m_bn else "Boss",
                            "killer": "",
                        }
            if "đánh vượt cảnh giới" in low:
                m_vcg = re.search(r"(Đánh vượt cảnh giới[^\x00-\x1f]{6,220})", clean_p)
                if m_vcg:
                    _add_p("boss_quota", f"⚠ {m_vcg.group(1).strip()}")
            if "auto_renew.da_tu_gia_han" in low:
                idx_ar = next((i for i, s in enumerate(raw_parts) if "auto_renew.da_tu_gia_han" in s.lower()), -1)
                if idx_ar >= 0 and idx_ar + 3 < len(raw_parts):
                    it_ar = raw_parts[idx_ar + 2]
                    pr_ar_raw = raw_parts[idx_ar + 3]
                    pr_ar = f"{int(pr_ar_raw):,}".replace(",", ".") if pr_ar_raw.isdigit() else pr_ar_raw
                    _add_p("market", f"🔄 Chợ tự gia hạn: {it_ar} ({pr_ar} LT)")
            if "exchange_service.filled" in low or "hoan_bao_dai_doi" in low:
                idx_ex = next(
                    (
                        i
                        for i, s in enumerate(raw_parts)
                        if ("exchange_service.filled" in s.lower() or "hoan_bao_dai_doi" in s.lower())
                    ),
                    -1,
                )
                if idx_ex >= 0 and idx_ex + 3 < len(raw_parts):
                    q_ex = raw_parts[idx_ex + 1]
                    it_ex = (
                        raw_parts[idx_ex + 2]
                        .replace("exchange.name_of.linh_thach", "Linh thạch")
                        .replace("exchange.name_of.tien_thach", "Tiên thạch")
                        .replace("exchange.name_of.", "")
                    )
                    pr_ex_raw = raw_parts[idx_ex + 3]
                    pr_ex = f"{int(pr_ex_raw):,}".replace(",", ".") if pr_ex_raw.isdigit() else pr_ex_raw
                    _add_p("market", f"💰 Chợ khớp lệnh: ×{q_ex} {it_ex} · {pr_ex} LT")
            if "lôi vân tụ đỉnh qua:" in low or "lôi vân tụ đỉnh (" in low:
                m_lv = re.search(r"(Lôi Vân Tụ Đỉnh[^\x00-\x1f]{6,260})", clean_p)
                if m_lv:
                    _add_p("event", f"⚡ {m_lv.group(1).strip()}")
            if "rương uyên khích:" in low:
                result["uyen_chest_opened"] = True
                m_uk = re.search(r"(Rương Uyên Khích:[^\x00-\x1f]{4,260})", clean_p)
                if m_uk:
                    _add_p("event", f"🎁 {m_uk.group(1).strip()}")
            if "nhận cơ duyên uyên khích" in low:
                m_uk2 = re.search(r"(Nhận cơ duyên Uyên Khích[^\x00-\x1f]{2,180})", clean_p)
                if m_uk2:
                    _add_p("event", f"🌀 {m_uk2.group(1).strip()}")
            if "nhận quà hư không liệt phùng" in low:
                clean_lp = re.sub(r"</?link[^>]*>", "", clean_p)
                m_lp = re.search(r"((?:Đủ góp sức:\s*)?nhận quà Hư Không Liệt Phùng[^\x00-\x1f]{4,260})", clean_lp, re.IGNORECASE)
                if m_lp:
                    _add_p("event", f"🌀 {m_lp.group(1).strip()}")
            if "nhận quà linh thú xuất thế" in low:
                clean_lt = re.sub(r"</?link[^>]*>", "", clean_p)
                m_lt = re.search(r"((?:Đủ góp sức:\s*)?nhận quà Linh Thú Xuất Thế[^\x00-\x1f]{4,260})", clean_lt, re.IGNORECASE)
                if m_lt:
                    _add_p("event", f"🐾 {m_lt.group(1).strip()}")
            if "dị bảo xuất thế (" in low:
                m_db = re.search(r"(Dị Bảo Xuất Thế[^\x00-\x1f]{6,260})", clean_p)
                if m_db:
                    _add_p("event", f"💎 {m_db.group(1).strip()}")
            if "rương uyên khích:" in low:
                m_ruk = re.search(r"(Rương Uyên Khích:[^\x00-\x1f]{4,220})", clean_p)
                if m_ruk:
                    _add_p("event", f"🌀 {m_ruk.group(1).strip()}")
            if "cơ duyên uyên khích" in low:
                m_cduk = re.search(r"((?:Nhận )?cơ duyên Uyên Khích[^\x00-\x1f]{4,180})", clean_p)
                if m_cduk:
                    _add_p("event", f"🌀 {m_cduk.group(1).strip()}")
            if "tự ghép:" in low:
                m_tg = re.search(r"(Tự ghép:[^\x00-\x1f]{3,140})", clean_p)
                if m_tg:
                    _add_p("craft", f"✨ {m_tg.group(1).strip()}")
            if "quẻ xăm:" in low or "rút được quẻ" in low:
                m_qx = re.search(r"((?:Quẻ xăm:|Rút được quẻ)[^\x00-\x1f]{4,160})", clean_p)
                if m_qx:
                    _add_p("luck", f"🎋 {m_qx.group(1).strip()}")
            if "khế ước được thú bạn góp sức" in low:
                m_th = re.search(r"(Đạo hữu khế ước[^\x00-\x1f]{6,180})", clean_p)
                if m_th:
                    _add_p("ho_dao", f"🐾 {m_th.group(1).strip()}")

        # Bắt thời gian hồi chiêu thật của Thần Thức Tảo ('Thần Thức Tảo hồi còn X giây.') để đồng bộ đồng hồ chuẩn server
        if "thần thức tảo" in low and "hồi còn" in low:
            m_tt = re.search(r"hồi còn\s*(\d+)\s*giây", low)
            if m_tt:
                result["than_thuc_cd_sec"] = int(m_tt.group(1))

        # Bắt thông báo Thiên Cơ Chỉ Lộ từ RECV 0x51 (biến mất rất nhanh trên màn hình game)
        if "thiên cơ chỉ lộ" in low:
            clean_tc = _RE_COLOR_TAG.sub("", text)
            m_tc = re.search(r"(Thiên Cơ Chỉ Lộ[^\x00-\x1f]{6,260})", clean_tc)
            msg_tc = m_tc.group(1).strip() if m_tc else ""
            tc_list = result.get("thien_co_msgs")
            if msg_tc and isinstance(tc_list, list) and msg_tc not in tc_list:
                tc_list.append(msg_tc)

        # Bắt kết quả & phần thưởng Ngộ Đạo Bia Truyền Thừa từ RECV 0x51 (tách riêng khỏi boss_reward_msgs!)
        if "ngộ đạo thành" in low or "ngộ đạo thất bại" in low or ("ngộ đạo" in low and ("hết lượt" in low or "đã ngộ đạo" in low)):
            clean_bia = re.sub(r"<[^>]+>", "", text)
            clean_bia = re.sub(r"\s+", " ", clean_bia).strip()
            bia_res_list = result.get("bia_result_msgs")
            if isinstance(bia_res_list, list):
                m_ok = re.search(r"(Ngộ đạo thành![^\x00-\x1f]{0,260})", clean_bia, re.IGNORECASE)
                if m_ok:
                    msg_ok = m_ok.group(1).strip()
                    if not any(x.get("text") == msg_ok for x in bia_res_list):
                        bia_res_list.append({"ok": True, "text": msg_ok})
                else:
                    m_fl = re.search(r"((?:Ngộ đạo thất bại|Đã ngộ đạo|Hết lượt)[^\x00-\x1f]{0,200})", clean_bia, re.IGNORECASE)
                    msg_fl = m_fl.group(1).strip() if m_fl else clean_bia[:180]
                    if msg_fl and not any(x.get("text") == msg_fl for x in bia_res_list):
                        bia_res_list.append({"ok": False, "text": msg_fl})

        # Bắt bộ đếm sự kiện hàng ngày từ server (d=20809;c=0.5.6.0.0.0.0.1.2.0) nếu có trong gói
        if "d=" in text and ";c=" in text:
            m_dc = re.search(r"d=(\d+);c=([0-9]+(?:\.[0-9]+){3,})", text)
            if m_dc:
                result["daily_event_counters"] = {
                    "day": int(m_dc.group(1)),
                    "counts": [int(x) for x in m_dc.group(2).split(".") if x.isdigit()],
                }

        # Bắt phần thưởng trực tiếp từ Boss & đồ vừa nhặt từ 0x51 để gom chi tiết vào Tin Nhanh của từng nhân vật
        rew_list = result.get("boss_reward_msgs")
        dir_list = result.get("boss_direct_msgs")
        pick_list = result.get("boss_picked_msgs")
        if ("ngộ đạo thành" not in low) and isinstance(rew_list, list) and isinstance(dir_list, list) and isinstance(pick_list, list):
            clean_r = _RE_COLOR_TAG.sub("", text)
            if "từ boss" in low or ("hồn điểm" in low and "nhận" in low):
                m_tb = re.search(r"(Nhận [^\x00-\x1f]{3,140}?(?:từ boss|Hồn Điểm[^\x00-\x1f]{0,80})\.?)", clean_r, re.IGNORECASE)
                if m_tb:
                    s_tb = m_tb.group(1).strip().rstrip("Q").strip()
                    if s_tb not in rew_list:
                        rew_list.append(s_tb)
                    if s_tb not in dir_list:
                        dir_list.append(s_tb)
            if "góp sức" in low and "nhận" in low and "hạ " in low:
                m_gs = re.search(r"(Góp sức \d+% hạ [^\x00-\x1f]{4,140}\.?)", clean_r, re.IGNORECASE)
                if m_gs:
                    s_gs = m_gs.group(1).strip().rstrip("Q").strip()
                    if s_gs not in rew_list:
                        rew_list.append(s_gs)
                    if s_gs not in dir_list:
                        dir_list.append(s_gs)
            if "tự ghép:" in low:
                m_tg2 = re.search(r"(Tự ghép:[^\x00-\x1f]{3,100})", clean_r)
                if m_tg2:
                    s_tg2 = m_tg2.group(1).strip().rstrip("Q").strip()
                    if s_tg2 not in dir_list:
                        dir_list.append(s_tg2)
            if "+" in clean_r:
                for m_lt in re.finditer(r"(\+[\d\.,]+\s+(?:tu vi|kinh nghiệm|linh thạch|thiện duyên(?:\s*\(\d+/300\))?))", clean_r, re.IGNORECASE):
                    tok = m_lt.group(1).strip()
                    if tok not in rew_list:
                        rew_list.append(tok)
                    low_tok = tok.lower()
                    if "tu vi" in low_tok or "kinh nghiệm" in low_tok:
                        digits = re.sub(r"[^\d]", "", tok)
                        if digits.isdigit():
                            result["tu_vi_gain"] = int(result.get("tu_vi_gain", 0) or 0) + int(digits)
                    elif "thiện duyên" in low_tok:
                        if tok not in dir_list:
                            dir_list.append(tok)
                    elif "linh thạch" in low_tok:
                        if tok not in pick_list:
                            pick_list.append(tok)
                for m_it in _RE_GAIN_ITEM.finditer(clean_r):
                    qty_s = m_it.group(1)
                    nm_s = m_it.group(2).strip().rstrip("Q").strip()
                    nm_low = nm_s.lower()
                    if nm_s and "tu vi" not in nm_low and "linh thạch" not in nm_low and "thiện duyên" not in nm_low and "khí vận" not in nm_low:
                        tok = f"+{qty_s} {nm_s}"
                        if tok not in rew_list:
                            rew_list.append(tok)
                        if tok not in pick_list:
                            pick_list.append(tok)
                        if _is_breakthrough_or_fragment(nm_low):
                            pn_bt = result.get("personal_notices")
                            if isinstance(pn_bt, list):
                                bt_msg = f"✨ Đột phá / Mảnh: {tok}"
                                if not any(x.get("msg") == bt_msg for x in pn_bt):
                                    pn_bt.append({"category": "ho_dao", "msg": bt_msg})

        # Bắt thông báo nhỏ sau khi hạ Boss (đủ số lần nhận quà đầy đủ trong ngày, chỉ rơi Mảnh/linh thạch...)
        if "hôm nay" in low and (
            ("đã hạ" in low and "lần" in low)
            or ("nhận đủ" in low and "quà" in low)
            or ("từ lần sau" in low and "chỉ rơi" in low)
        ):
            clean_q = _RE_COLOR_TAG.sub("", text)
            m_q = re.search(
                r"((?:Đã hạ|Hôm nay đã nhận đủ)[^\x00-\x1f]{10,220}?(?:lúc 0:00|linh thạch\.?))",
                clean_q,
            )
            msg_q = m_q.group(1).strip() if m_q else ""
            q_list = result.get("boss_quota_msgs")
            if msg_q and isinstance(q_list, list) and msg_q not in q_list:
                q_list.append(msg_q)

        # Bắt Nổ Hũ nguyên liệu đột phá / đồ quý từ gói 0x51 (hỗ trợ nhiều món & bọc thẻ <color=...>)
        if "+" in text:
            clean = _RE_COLOR_TAG.sub("", text)
            rare_list = result.get("rare_drops")
            if isinstance(rare_list, list):
                seen_rare = {(str(x.get("name", "")).lower(), int(x.get("qty", 0))) for x in rare_list if isinstance(x, dict)}
                for m in _RE_GAIN_ITEM.finditer(clean):
                    qty = int(m.group(1))
                    # Cắt 'Q' (opcode 0x51 kế tiếp trong gói 0xde dính vào cuối chuỗi)
                    item_name = m.group(2).strip().rstrip(").!Q").strip()
                    nm_low = item_name.lower()
                    if not item_name or "linh thạch" in nm_low or "tu vi" in nm_low or "khư ngọc" in nm_low:
                        continue
                    is_fragment = nm_low.startswith("mảnh ")
                    tier = ""
                    if any(kw in nm_low for kw in _JACKPOT_TIER_S_KEYWORDS):
                        tier = "A" if is_fragment else "S"
                    elif "bách niên" in nm_low:
                        tier = "A"
                    if tier and (nm_low, qty) not in seen_rare:
                        seen_rare.add((nm_low, qty))
                        rare_list.append(
                            {
                                "item_id": _ITEM_NAME_TO_ID.get(nm_low, 0),
                                "name": item_name,
                                "qty": qty,
                                "tier": tier,
                            }
                        )


    @staticmethod
    def _solve_tan_van_riddle(question: str) -> Optional[str]:
        """Giải câu hỏi Ngũ Hành của Cổ Bi Tàn Văn (4 dạng: ... sinh X / X sinh ... / ... khắc X / X khắc ...)."""
        gen_next = {"mộc": "Hỏa", "hỏa": "Thổ", "thổ": "Kim", "kim": "Thủy", "thủy": "Mộc"}
        gen_prev = {"hỏa": "Mộc", "thổ": "Hỏa", "kim": "Thổ", "thủy": "Kim", "mộc": "Thủy"}
        ctr_next = {"mộc": "Thổ", "thổ": "Thủy", "thủy": "Hỏa", "hỏa": "Kim", "kim": "Mộc"}
        ctr_prev = {"thổ": "Mộc", "thủy": "Thổ", "hỏa": "Thủy", "kim": "Hỏa", "mộc": "Kim"}

        q = question.lower().replace("hoả", "hỏa").replace("thuỷ", "thủy")
        elems = ("mộc", "hỏa", "thổ", "kim", "thủy")

        # Dạng 1: "... sinh X?"
        m = re.search(r"(?:\.{2,}|…|_|\?)\s*sinh\s+(mộc|hỏa|thổ|kim|thủy)", q)
        if m:
            return gen_prev.get(m.group(1))
        # Dạng 2: "X sinh ...?"
        m = re.search(r"(mộc|hỏa|thổ|kim|thủy)\s+sinh\s*(?:\.{2,}|…|_|\?)", q)
        if m:
            return gen_next.get(m.group(1))
        # Dạng 3: "... khắc X?"
        m = re.search(r"(?:\.{2,}|…|_|\?)\s*khắc\s+(mộc|hỏa|thổ|kim|thủy)", q)
        if m:
            return ctr_prev.get(m.group(1))
        # Dạng 4: "X khắc ...?"
        m = re.search(r"(mộc|hỏa|thổ|kim|thủy)\s+khắc\s*(?:\.{2,}|…|_|\?)", q)
        if m:
            return ctr_next.get(m.group(1))
        # Fallback nếu dấu ... bị thiếu khoảng trắng
        for el in elems:
            if f"sinh {el}" in q:
                return gen_prev.get(el)
            if f"{el} sinh" in q:
                return gen_next.get(el)
            if f"khắc {el}" in q:
                return ctr_prev.get(el)
            if f"{el} khắc" in q:
                return ctr_next.get(el)
        return None


    @staticmethod
    def _parse_dong_phu_0xa3(sub: bytes, ch: CharacterState) -> Optional[dict]:
        """Giải mã gói RECV 0xa3 (Động Phủ): chỉ lấy Dược viên (STR2 -> SEC 1) khi đúng chủ phủ của nhân vật."""
        try:
            if not sub or sub[0] != 0xA3 or len(sub) < 20:
                return None
            off = 1
            pid_z, off = _read_varint(sub, off)
            if pid_z is None or off >= len(sub):
                return None
            owner_pid = _zigzag_decode(pid_z)
            l1, off = _read_varint(sub, off)
            if l1 is None or l1 < 4 or off + l1 > len(sub):
                return None
            str1 = sub[off : off + l1].decode("utf-8", errors="replace")
            off += l1
            if off >= len(sub):
                return None
            l2, off = _read_varint(sub, off)
            if l2 is None or l2 <= 0 or off + l2 > len(sub):
                return None
            str2 = sub[off : off + l2].decode("utf-8", errors="replace")

            p1 = str1.split(":")
            owner_name = p1[1].strip() if len(p1) >= 2 else ""
            # Bỏ qua nếu đang đi ghé thăm Động phủ của đạo hữu khác
            if ch.name and owner_name and ch.name.strip().lower() != owner_name.strip().lower():
                return None

            secs = str2.split(";")
            plots: List[dict] = []
            if len(secs) >= 2 and secs[1].strip():
                for raw_plot in secs[1].split(","):
                    f = raw_plot.strip().split(":")
                    if len(f) < 2 or not f[0].isdigit() or not f[1].isdigit():
                        continue
                    iid = int(f[0])
                    planted_ts = int(f[1])
                    if iid <= 0 or planted_ts < 1_500_000_000:
                        continue
                    dry_ts = int(f[2]) if len(f) >= 3 and f[2].isdigit() else 0
                    state = int(f[4]) if len(f) >= 5 and f[4].isdigit() else 0
                    # Luống thường chín sau đúng 4 giờ (14400s) theo luật Động phủ
                    plots.append(
                        {
                            "item_id": iid,
                            "name": _ITEM_ID_TO_NAME.get(iid, f"Thảo dược #{iid}"),
                            "planted_ts": planted_ts,
                            "dry_ts": dry_ts,
                            "ripe_ts": planted_ts + 14400,
                            "state": state,
                        }
                    )
            # Đọc thêm các lò đan đang luyện từ STR1 field [11]: slot.recipe.start_ts.finish_ts.flag~...
            furnaces: List[dict] = []
            if len(p1) > 11 and p1[11].strip():
                for raw_f in p1[11].strip().split("~"):
                    ff = raw_f.strip().split(".")
                    if len(ff) >= 4 and all(x.isdigit() for x in ff[:4]):
                        f_slot = int(ff[0])
                        f_rec = int(ff[1])
                        f_start = int(ff[2])
                        f_end = int(ff[3])
                        if f_end > 1_500_000_000:
                            furnaces.append(
                                {
                                    "slot": f_slot,
                                    "recipe_id": f_rec,
                                    "start_ts": f_start,
                                    "finish_ts": f_end,
                                }
                            )
            return {
                "owner_pid": owner_pid,
                "owner_name": owner_name or ch.name,
                "plots": plots,
                "furnaces": furnaces,
            }
        except Exception:
            return None


    @staticmethod
    def _parse_world_notice_0x5b(sub: bytes) -> str:
        """Giải mã gói RECV 0x5b: thông báo thế giới (vd Thiên địa linh khí dao động...)."""
        try:
            strings = extract_utf8_strings(sub)
            for s in strings:
                clean = _RE_COLOR_TAG.sub("", s).strip()
                if len(clean) >= 10:
                    return clean
            txt = _RE_COLOR_TAG.sub("", sub[1:].decode("utf-8", errors="ignore"))
            parts = [p.strip() for p in re.split(r"[\x00-\x1f]+", txt) if len(p.strip()) >= 10]
            return parts[0] if parts else ""
        except Exception:
            return ""


    @staticmethod
    def _parse_than_thuc_0xf5(sub: bytes) -> Optional[dict]:
        """Giải mã RECV 0xf5: kết quả quét Thần Thức Tảo (pid, radius_hint, x, y, range_px, 5 byte đếm mục tiêu)."""
        try:
            off = 1
            pid_z, off = _read_varint(sub, off)
            hint_z, off = _read_varint(sub, off)
            x_z, off = _read_varint(sub, off)
            y_z, off = _read_varint(sub, off)
            rng_z, off = _read_varint(sub, off)
            if None in (pid_z, hint_z, x_z, y_z, rng_z):
                return None
            tail = list(sub[off : off + 5])
            while len(tail) < 5:
                tail.append(0)
            return {
                "pid": _zigzag_decode(pid_z),
                "hint": _zigzag_decode(hint_z),
                "x": _zigzag_decode(x_z),
                "y": _zigzag_decode(y_z),
                "range_px": _zigzag_decode(rng_z),
                "counts": tail,
                "total": sum(tail),
            }
        except Exception:
            return None


    @staticmethod
    def _parse_boss_daily_kills_blob(ch: CharacterState, text: str, result: Dict[str, object]) -> None:
        """Giải mã chuỗi lượt hạ Boss trong ngày từ 0x44 / 0x5e: '20793.944-1.945-3.957-3...' (kiểm tra mốc ngày 00:00 UTC+7)."""
        m = re.search(r"(20\d{3}(?:\.\d+-\d+)+)", text)
        if not m:
            return
        tokens = m.group(1).split(".")
        try:
            day_num = int(tokens[0])
        except ValueError:
            return
        today_day = int((time.time() + 7 * 3600) // 86400)
        if day_num < today_day:
            # Dữ liệu ngày hôm qua -> sang ngày mới reset sạch về 0 lượt (3/3)
            ch.boss_daily_kills_day = today_day
            if ch.boss_daily_kills:
                ch.boss_daily_kills = {}
                result["boss_quota_updated"] = True
            return
        updated: Dict[int, int] = {}
        for pair in tokens[1:]:
            if "-" not in pair:
                continue
            b_s, c_s = pair.split("-", 1)
            if b_s.isdigit() and c_s.isdigit():
                updated[int(b_s)] = int(c_s)
        ch.boss_daily_kills_day = today_day
        if updated and updated != ch.boss_daily_kills:
            ch.boss_daily_kills = updated
            result["boss_quota_updated"] = True


    @staticmethod
    def _parse_self_death_0x5e(sub: bytes) -> Optional[bool]:
        """
        Giải mã trạng thái tử vong/hồi sinh từ gói 0x5e:
        - Khi tử vong: chuỗi có 6 phần tử cách nhau bởi ';' với phần tử cuối là unix timestamp 10 chữ số.
        - Khi hồi sinh xong: chuỗi rút còn 5 phần tử (không có timestamp tử vong).
        """
        for s in extract_utf8_strings(sub):
            if ";" in s and not s.startswith("kv="):
                parts = s.split(";")
                if len(parts) == 6 and parts[5].isdigit() and len(parts[5]) >= 9:
                    return True
                if len(parts) == 5 and parts[0].isdigit() and parts[1].isdigit():
                    return False
        return None


    @staticmethod
    def _parse_fishing_state_0x5e(sub: bytes) -> Optional[dict]:
        """
        Giải mã gói RECV 0x5e trạng thái Ngư Đạo & Cá cắn + Mini-game thử thách.
        Hỗ trợ cả chuỗi dài >127 byte (varint 2 byte, kèm dữ liệu ao cá phía sau ';;') bằng regex trực tiếp trên raw bytes:
        '<rod>.<lv>.<score>.<day>.<casts>.<f5>.<f6>;<cast_id>.<spot>.<bait>.<bite_ms>.<diff>.<rarity>.<phase>.<seed>.<rod_stat>.0.0.<mg_type>.<mg_seed>.<lv>;...'
        - phase=1: phao vừa rơi xuống nước (biết trước bite_ms)
        - phase=2: cá VỪA CẮN (biết ngay difficulty, rarity, và bitmask mini-game mg_type: 1=Linh Hoàn, 2=Thủy Tiễn, 4=Ngư Ảnh)
        """
        m = re.search(rb"(\d+\.\d+\.\d+\.\d{5,}\.\d+\.\d+(?:\.\d+)*);(\d+(?:\.\d+){12,});", sub)
        if not m:
            return None
        f0 = m.group(1).decode("ascii", errors="ignore").split(".")
        f1 = m.group(2).decode("ascii", errors="ignore").split(".")
        if len(f0) < 6 or int(f0[3]) < 20000 or len(f1) < 13:
            return None
        ev: dict = {
            "type": "state_5e",
            "ngu_dao_level": int(f0[1]),
            "ngu_dao_score": int(f0[2]),
            "daily_casts": int(f0[4]),
            "cast_id": int(f1[0]),
            "bite_delay_ms": int(f1[3]),
            "difficulty": int(f1[4]),
            "rarity": int(f1[5]),
            "phase": int(f1[6]),
            "mg_type": int(f1[11]),
            "mg_seed": int(f1[12]),
        }
        if len(f1) >= 14 and f1[13].isdigit():
            ev["ngu_dao_level"] = int(f1[13])
        return ev


    @staticmethod
    def _detect_weapon_kind_0x5f(sub: bytes) -> Optional[dict]:
        """
        Tự động nhận diện dòng vũ khí đang cầm (0..9) từ danh sách skill_id trong gói RECV 0x5f.
        Trả về {"kind": int, "from_normal": bool}:
        - from_normal=True khi thấy ĐÒN ĐÁNH THƯỜNG độc quyền (101/201/301/401/501/901/739/530/550/570) -> khóa cứng vũ khí chính!
        - from_normal=False khi chỉ suy từ >= 2 chiêu phụ (chỉ dùng khi chưa khóa được đòn thường).
        """
        try:
            from boss_patterns import NORMAL_ATTACK_TO_WEAPON, SKILL_ID_TO_WEAPON
            idx = sub.find(b"\x00\x00\x00")
            if idx < 0 or idx + 4 >= len(sub):
                return None
            cnt = sub[idx + 3]
            if cnt <= 0 or cnt > 40:
                return None
            off = idx + 4
            n = len(sub)
            votes: Dict[int, int] = {}
            for _ in range(cnt):
                if off >= n:
                    break
                v, off = _read_varint(sub, off)
                if v is None or off + 4 > n:
                    break
                sid = _zigzag_decode(v)
                off += 4
                na_wk = NORMAL_ATTACK_TO_WEAPON.get(sid)
                if na_wk is not None:
                    return {"kind": na_wk, "from_normal": True}
                wk = SKILL_ID_TO_WEAPON.get(sid)
                if wk is not None:
                    votes[wk] = votes.get(wk, 0) + 1
            if not votes:
                return None
            best_wk, best_cnt = max(votes.items(), key=lambda kv: kv[1])
            return {"kind": best_wk, "from_normal": False} if best_cnt >= 2 else None
        except Exception:
            return None


    @staticmethod
    def _parse_herb_nodes_0x82(sub: bytes) -> Optional[List[dict]]:
        """
        Giải mã gói RECV 0x82 (Radar Linh Dược toàn server):
        82 [count] sau đó mỗi cây gồm 8 zigzag varint:
        [node_id, map_id, channel_0based, tile_x, tile_y, herb_kind, rarity_tier(0/1/2), age_sec]
        """
        if len(sub) < 2 or sub[0] != 0x82:
            return None
        cnt = sub[1]
        if cnt == 0:
            return []
        if cnt > 250:
            return None
        herbs: List[dict] = []
        off = 2
        try:
            for _ in range(cnt):
                vals = []
                for _j in range(8):
                    v, off = _read_varint(sub, off)
                    if v is None:
                        return None
                    vals.append(_zigzag_decode(v))
                nid, mid, ch0, tx, ty, kind, tier, age = vals
                herbs.append(
                    {
                        "node_id": nid,
                        "map_id": mid,
                        "map_name": MAP_ID_TO_NAME.get(mid, f"Map #{mid}"),
                        "channel": ch0 + 1,
                        "tile_x": tx,
                        "tile_y": ty,
                        "kind": kind,
                        "herb_name": HERB_KIND_TO_NAME.get(kind, f"Linh Dược #{kind}"),
                        "tier": tier,
                        "age_sec": age,
                    }
                )
        except Exception:
            return None
        return herbs


    @staticmethod
    def _parse_tien_khu_objects_0x97(sub: bytes) -> Optional[dict]:
        """
        Giải mã gói RECV 0x97 trong Tiên Khư / Kính Hoa Khư:
        97 [match_id_zz] [is_full_u8] [count_zz] sau đó mỗi mục gồm:
        [kind_u8] [x_zz] [y_zz] [f1_u8] [f2_u8] [nlen_u8] [name_utf8] [4 varints]
        - kind=0x00: Độn Quang Trận (lối rút!)
        - kind=0x01: Ngộ Đạo Bia (name = số Đạo Văn còn lại '1'/'2'/'3')
        - kind=0x0f: Rương (chest / chest:ngoai / chest:trung / chest:tien_dien / xin), Cấm Thất, Di Hài, Xác tinh anh
        - kind=0x17: Công trình lớn (tien_dien, san_xin, mo_khoang, thap, chuong, tuyen, camthat)
        """
        try:
            off = 1
            _mid, off = _read_varint(sub, off)
            if _mid is None or off + 2 > len(sub):
                return None
            is_full = sub[off] != 0
            off += 1
            cnt_z, off = _read_varint(sub, off)
            if cnt_z is None:
                return None
            cnt = _zigzag_decode(cnt_z)
            if cnt < 0 or cnt > 120:
                return None
            items: List[dict] = []
            for _ in range(cnt):
                if off >= len(sub):
                    break
                kind_b = sub[off]
                off += 1
                xz, off = _read_varint(sub, off)
                yz, off = _read_varint(sub, off)
                if xz is None or yz is None or off + 3 > len(sub):
                    break
                f1, f2 = sub[off], sub[off + 1]
                off += 2
                nlen = sub[off]
                off += 1
                if off + nlen > len(sub):
                    break
                lbl = sub[off : off + nlen].decode("utf-8", errors="ignore").strip()
                off += nlen
                # Đọc 4 varint đuôi (tránh lệch khi bán kính Độn Quang Trận là varint 2 byte 80 02)
                for _t in range(4):
                    tv, off = _read_varint(sub, off)
                    if tv is None:
                        break
                wx = _zigzag_decode(xz) * 4
                wy = _zigzag_decode(yz) * 4
                low = lbl.lower()
                # Bỏ qua cổ vật / vật phẩm lộ thiên vô dụng (covat:*, vat:*) để không làm rối La bàn
                if low.startswith("covat:") or low.startswith("vat:"):
                    continue
                if kind_b == 0x00:
                    cat, disp = "extract", "Độn Quang Trận"
                elif kind_b == 0x01:
                    cat, disp = "bia", f"Ngộ Đạo Bia ({lbl or '?'})"
                elif low.startswith("dihai"):
                    parts = lbl.split("|")
                    who = parts[-1] if len(parts) > 1 else ""
                    cat, disp = "corpse", f"Di Hài {who}".strip()
                elif low.startswith("xac:"):
                    parts = lbl.split(":")
                    cat, disp = "corpse", f"Xác {parts[-1]}" if parts else "Xác tinh anh"
                elif low == "xin" or low.startswith("chest:tien_dien"):
                    cat, disp = "chest_high", "Rương Xịn / Tiên Điện"
                elif low.startswith("chest:trung"):
                    cat, disp = "chest_high", "Rương Trung Khư"
                elif low.startswith("co_duyen_lenh") or low.startswith("coduyen:"):
                    cat, disp = "chest_high", "Cơ Duyên"
                elif low.startswith("chest"):
                    cat, disp = "chest", "Rương"
                elif low.startswith("camthat"):
                    cat, disp = "bia", "Cấm Thất"
                elif kind_b == 0x17:
                    lm_map = {
                        "tien_dien": "Tiên Điện",
                        "mo_khoang": "Mỏ Khoáng",
                        "duoc_vien": "Linh Dược Viên",
                        "dong_phu": "Động Phủ",
                        "thap": "Trấn Yêu Tháp",
                        "chuong": "Hồi Âm Chung",
                        "tuyen": "Tẩy Linh Tuyền",
                    }
                    base_k = low.split(":")[0]
                    disp = lm_map.get(base_k, "Sân Rương Xịn" if base_k == "san_xin" else lbl)
                    cat = "landmark"
                else:
                    cat, disp = "chest", lbl or f"Vật #{kind_b}"
                items.append(
                    {
                        "cat": cat,
                        "label": disp,
                        "raw": lbl,
                        "x": wx,
                        "y": wy,
                        "active": f1 != 0,
                    }
                )
            return {"is_full": is_full, "items": items}
        except Exception:
            return None


    @staticmethod
    def _parse_party_state_0x68(sub: bytes) -> Optional[dict]:
        """
        Giải mã gói 0x68: trạng thái Tổ đội (leader_id + từng thành viên).
        Thứ tự 8 trường varint đã xác minh trên gói thật:
        [tier, class_id, hp, max_hp, mp, max_mp, map_id, channel] + [online, is_dead]
        """
        try:
            off = 1
            leader_z, off = _read_varint(sub, off)
            if leader_z is None or off >= len(sub):
                return None
            cnt = sub[off]
            off += 1
            if cnt == 0 or cnt > 12:
                return None
            members = []
            for _ in range(cnt):
                pid_z, off = _read_varint(sub, off)
                if pid_z is None or off >= len(sub):
                    return None
                nlen = sub[off]
                off += 1
                if off + nlen > len(sub):
                    return None
                name = sub[off : off + nlen].decode("utf-8", errors="ignore").strip()
                off += nlen
                tier_z, off = _read_varint(sub, off)
                cls_z, off = _read_varint(sub, off)
                hp_z, off = _read_varint(sub, off)
                mhp_z, off = _read_varint(sub, off)
                mp_z, off = _read_varint(sub, off)
                mmp_z, off = _read_varint(sub, off)
                map_z, off = _read_varint(sub, off)
                ch_z, off = _read_varint(sub, off)
                if None in (tier_z, cls_z, hp_z, mhp_z, mp_z, mmp_z, map_z, ch_z) or off + 2 > len(sub):
                    return None
                online = sub[off] != 0
                is_dead = sub[off + 1] != 0
                off += 2
                hp = _zigzag_decode(hp_z)
                members.append(
                    {
                        "pid": _zigzag_decode(pid_z),
                        "name": name,
                        "tier": _zigzag_decode(tier_z),
                        "class_id": _zigzag_decode(cls_z),
                        "map_id": _zigzag_decode(map_z),
                        # Server trả số Khu trong 0x68 theo dạng 1-based (6 = Khu 6; 0 = map an toàn không chia khu)
                        "channel": (_zigzag_decode(ch_z) if _zigzag_decode(ch_z) > 0 else 1),
                        "hp": hp,
                        "max_hp": _zigzag_decode(mhp_z),
                        "online": online,
                        "is_dead": is_dead or hp <= 0,
                    }
                )
            return {
                "leader_id": _zigzag_decode(leader_z),
                "members": members,
            }
        except Exception:
            return None


    @staticmethod
    def _parse_social_prompt_0x66(sub: bytes, result: Dict[str, object]) -> None:
        """
        Giải mã gói 0x66:
        - sub[1] == 0x03: Lời mời tổ đội (inviter_pid, inviter_name)
        - sub[1] == 0x04: Yêu cầu giao dịch (sender_pid, sender_name)
        - sub[1] == 0x08: Đội trưởng kêu gọi dịch chuyển (leader_pid, leader_name)
        """
        if len(sub) < 6:
            return
        kind = sub[1]
        if kind not in (0x03, 0x04, 0x08):
            return
        pid_z, off = _read_varint(sub, 2)
        if pid_z is None or off >= len(sub):
            return
        nlen = sub[off]
        off += 1
        if nlen <= 0 or off + nlen > len(sub):
            return
        name = sub[off : off + nlen].decode("utf-8", errors="ignore").strip()
        pid = _zigzag_decode(pid_z)
        if not name or pid <= 0:
            return
        if kind == 0x03:
            result["party_invite"] = {"inviter_pid": pid, "inviter_name": name}
        elif kind == 0x04:
            result["trade_request"] = {"sender_pid": pid, "sender_name": name}
        elif kind == 0x08:
            result["leader_summon"] = {"leader_pid": pid, "leader_name": name}


    @staticmethod
    def _parse_channel_grid_0xaa_raw(sub: bytes) -> Optional[dict]:
        """Giải mã chuẩn gói 0xaa (Bảng 50 Khu) -> trả về danh sách tất cả số Khu đang có Boss sống."""
        if len(sub) < 18 or sub[0] != 0xAA:
            return None
        idx_50 = sub.find(b"\x01\x32", 2, 24)
        if idx_50 == -1 or idx_50 + 3 >= len(sub):
            return None
        mid_z, _ = _read_varint(sub, 1)
        if mid_z is None:
            return None
        map_id = _zigzag_decode(mid_z)
        count = sub[idx_50 + 2]
        if count <= 0 or count > 50:
            return None
        off = idx_50 + 3
        boss_channels: List[int] = []
        for _ in range(count):
            if off + 5 > len(sub):
                break
            khu_idx = sub[off] >> 1
            flag = sub[off + 4]
            khu_num = khu_idx + 1
            if 1 <= khu_num <= 50 and (flag & 0x04) != 0:
                boss_channels.append(khu_num)
            off += 5
        return {
            "map_id": map_id,
            "map_name": MAP_ID_TO_NAME.get(map_id, f"Map #{map_id}"),
            "boss_channels": sorted(boss_channels),
        }


    def _detect_notice_key_events(self, full_text: str) -> List[BossRealtimeEvent]:
        """Giải mã gói thông báo 0x5d dùng key dịch thuật (vd: game.notices.<loại>\\x03<arg1>\\x03<arg2>)."""
        events: List[BossRealtimeEvent] = []
        # Tìm mọi đoạn bắt đầu bằng game.notices. hoặc notices.
        for m in re.finditer(r"(?:game\.)?notices\.([a-zA-Z0-9_.\-]+)([^\x00\x02\x04-\x1f]{0,260})", full_text):
            key_path = m.group(1).strip()
            key_lower = key_path.lower()

            # Bỏ qua tin đột phá cá nhân để tránh spam
            if "breakthrough" in key_lower or "dot_pha" in key_lower:
                continue

            tail = m.group(2)
            raw_args = [
                _RE_COLOR_TAG.sub("", part).strip()
                for part in re.split(r"[\x01\x03]+", tail)
                if part.strip()
            ]
            joined_args = " · ".join(raw_args)
            combined_lower = (key_path + " " + joined_args).lower()

            # Chỉ bắt những notice liên quan tới Boss / Yêu Vương hoặc có thông tin Khu
            is_boss_notice = any(k in combined_lower for k in _NOTICE_BOSS_KEYS)
            khu_m = _RE_KHU_EXTRACT.search(joined_args)
            if not is_boss_notice and not (khu_m and ("yêu" in combined_lower or "boss" in combined_lower)):
                continue

            if "yeu_vuong" in key_lower or "tuan_son" in key_lower:
                cat = "yeu_vuong"
                boss_name = "Yêu Vương Tuần Sơn"
            elif "tu_tieu" in combined_lower or "tử tiêu" in combined_lower:
                cat = "roaming_dragon"
                boss_name = "Tử Tiêu Tinh Long"
            elif "thanh_tieu" in combined_lower or "thanh tiêu" in combined_lower:
                cat = "roaming_dragon"
                boss_name = "Thanh Tiêu Tinh Long"
            elif "tinh_long" in key_lower or "linh_long" in key_lower:
                cat = "roaming_dragon"
                boss_name = "Tinh Long (Lang thang)"
            elif "chu_mau" in key_lower or "chu mẫu" in combined_lower:
                cat = "roaming_dragon"
                boss_name = "Huyền Tinh Chu Mẫu"
            elif "huyen_quy" in key_lower or "huyền quy" in combined_lower:
                cat = "roaming_dragon"
                boss_name = "Trúc Đảo Huyền Quy"
            elif "world_boss" in key_lower or "hac_long" in key_lower or "son_tieu" in key_lower:
                cat = "world_boss"
                boss_name = "Boss Thế Giới"
            elif "map_boss" in key_lower:
                cat = "map_boss"
                boss_name = "Boss Bản Đồ"
            else:
                cat = "other_boss"
                boss_name = f"Boss ({key_path.split('.')[-1]})"

            if any(w in key_lower for w in ("end", "dead", "killed", "leave", "roi_di", "bi_ha", "het")):
                status = "ended"
            elif any(w in key_lower for w in ("soon", "warn", "pre", "sap", "countdown", "before")):
                status = "upcoming"
            else:
                status = "active"

            # Cố gắng lấy tên bản đồ từ args
            map_name = "Xem chi tiết"
            for arg in raw_args:
                if arg and not arg.lower().startswith("khu") and not arg.isdigit() and len(arg) <= 32:
                    map_name = arg
                    break

            channels = khu_m.group(1) if khu_m else "Khu 1 + khu có người"
            ev_key = f"notice_{key_path}_{map_name}_{channels}"
            events.append(
                BossRealtimeEvent(
                    event_key=ev_key,
                    category=cat,
                    boss_name=boss_name,
                    map_name=map_name,
                    channels=channels,
                    status=status,
                    detail=f"[{key_path}] {joined_args}" if joined_args else f"[{key_path}]",
                )
            )
        return events


    def _try_parse_character_blob(
        self, ch: CharacterState, text: str, result: Dict[str, object]
    ) -> bool:
        # Mẫu chuẩn đã xác minh từ capture thực tế:
        # 1|One Hit|-1|1|1|3031|115|60|110|1|440|840|...
        m = re.search(
            r"(?:^|[^0-9])(\d{1,2})\|([^|\x00-\x1f]{2,24})\|(-?\d+)\|(\d+)\|(\d+)\|(\d+)\|(\d+)\|(\d+)\|(\d+)\|(\d+)\|(\d+)\|(\d+)\|",
            text,
        )
        if not m:
            return False

        name = m.group(2).strip()
        # Cột 4 là giới tính/ngoại hình (1/2); Cột 5 là bậc Cảnh giới thật (1..4 Luyện Khí, 5..8 Trúc Cơ, 9..12 Kim Đan...)
        tier = int(m.group(5))
        tu_vi = int(m.group(6))
        hp = int(m.group(7))
        mp = int(m.group(8))
        stones = int(m.group(9))
        map_id = int(m.group(10))
        spawn_x = int(m.group(11)) * 4
        spawn_y = int(m.group(12)) * 4

        name_changed = bool(name and name != ch.name)
        ch.name = name
        ch.tier = tier
        ch.realm = tier_to_realm_name(tier)
        ch.tu_vi = tu_vi
        ch.hp = hp
        ch.mp = mp
        ch.spirit_stones = stones
        ch.map_id = map_id
        ch.map_name = MAP_ID_TO_NAME.get(map_id, f"Map #{map_id}")
        ch.last_updated = datetime.now().strftime("%H:%M:%S")

        if result.get("self_pos") is None:
            result["self_pos"] = {"x": spawn_x, "y": spawn_y, "moving": False}

        # Đọc thêm Túi đồ (cột 14) & Tiến độ nhiệm vụ ngày (cột 25) từ gói 0x44 đầy đủ
        pipe_parts = text[m.start() :].split("|")
        if len(pipe_parts) > 14 and "*" in pipe_parts[14] and "@" in pipe_parts[14]:
            inv: List[dict] = []
            for tok in pipe_parts[14].split(","):
                tm = re.match(r"^(\d+)\*(\d+)@(\d+)(!b)?$", tok.strip())
                if tm:
                    inv.append(
                        {
                            "item_id": int(tm.group(1)),
                            "qty": int(tm.group(2)),
                            "slot": int(tm.group(3)),
                            "bound": bool(tm.group(4)),
                        }
                    )
            if inv:
                ch.inventory = inv
                ch.bag_used = len(inv)

        if len(pipe_parts) > 25 and ":" in pipe_parts[25]:
            quests: List[dict] = []
            for tok in pipe_parts[25].split(","):
                qparts = tok.strip().split(":")
                if len(qparts) >= 3 and qparts[0].isdigit():
                    quests.append(
                        {
                            "qid": qparts[0],
                            "day": qparts[1],
                            "progress": ":".join(qparts[2:]),
                        }
                    )
            if quests:
                ch.daily_quests = quests

        # Đọc Căn Cơ từ cột 33 của gói 0x44 (vd '0:9228,1:15609000,2:4348884013')
        if len(pipe_parts) > 33 and ":" in pipe_parts[33]:
            for tok in pipe_parts[33].split(","):
                cparts = tok.strip().split(":")
                if len(cparts) == 2 and cparts[0].isdigit() and cparts[1].isdigit():
                    ch.can_co_raw[int(cparts[0])] = int(cparts[1])
        update_char_exp_and_canco(ch)

        result["char_updated"] = True
        result["char_name_changed"] = name_changed
        return True


