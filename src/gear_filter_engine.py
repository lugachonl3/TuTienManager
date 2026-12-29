"""
TuTienManager — PoE-Trade Style Composable Gear Filter Engine (v7.55)
Hỗ trợ lọc trang bị dòng xịn trên CẢ Hoán Bảo Đài (RECV 0x81) lẫn Chợ Trời (RECV 0x9B):
- Parse đầy đủ cả Linh Tính (..id:tier:val+...) lẫn Phúc Duyên (/omen_id:tier:val/, vd #43 Tốc chạy trên Giày).
- Hỗ trợ nhóm điều kiện kiểu Path of Exile Trade:
  * AND   (Phải có TẤT CẢ các dòng trong nhóm)
  * COUNT (Phải khớp ít nhất N dòng trong nhóm)
  * NOT   (Loại bỏ nếu có bất kỳ dòng nào trong nhóm)
- Lọc theo Ô trang bị, Giá trần, Số dòng (Min/Max — săn phôi sạch), Số dòng C5 / Full C5, Bậc C1..C5 & Khoảng giá trị Min..Max.
"""
from __future__ import annotations
from diag_logger import log_suppressed

import json
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from knowledge_engine import AFFIX_META, DEFAULT_AFFIX_NAMES, load_official_wiki_data

# Đảm bảo 64 dòng Linh tính chính chủ đã được nạp
load_official_wiki_data()

# Các dòng Phúc Duyên (nằm ở phân đoạn thứ 5 của chuỗi B.../<imp>/<omen_id:tier:val>/...)
OMEN_AFFIX_NAMES: Dict[int, str] = {
    43: "+% Tốc chạy (Phúc Duyên · Giày)",
    46: "+% Tu vi nhận khi đánh quái (Phúc Duyên)",
    47: "+% Linh thạch rơi (Phúc Duyên)",
    53: "+Tầm nhặt (Phúc Duyên)",
    54: "+% Khí vận / Tỉ lệ rơi (Phúc Duyên)",
    56: "+% Căn Cơ nhận (Phúc Duyên)",
    57: "+% Hiệu lực đan dược (Phúc Duyên)",
}

# Các mã dòng Gốc đặc biệt (phân đoạn thứ 4 của chuỗi B...)
IMPLICIT_AFFIX_NAMES: Dict[int, str] = {
    99: "Cấp mọi chiêu vũ khí",
}

RARITY_LABELS: Dict[int, Tuple[str, str]] = {
    0: ("Phàm phẩm", "#8b949e"),
    1: ("Linh phẩm", "#3fb950"),
    2: ("Trung phẩm", "#58a6ff"),
    3: ("Thượng phẩm", "#a371f7"),
    4: ("Cực phẩm", "#e06c28"),
}

# Các mã dòng có giá trị raw lưu theo đơn vị 0.1% (chia 10 để ra % hiển thị thật trong game)
_TENTH_SCALE_IDS = {102, 103, 104, 121, 151, 152, 153, 154, 155, 156, 157, 158, 159, 190}

GEAR_SLOTS: Tuple[str, ...] = (
    "Vũ khí",
    "Nón",
    "Áo",
    "Găng",
    "Giày",
    "Nhẫn",
    "Dây chuyền",
    "Pháp bảo",
)

_SLOT_KEYWORDS: List[Tuple[str, Tuple[str, ...]]] = [
    ("Nhẫn", ("giới", "nhẫn", "hoàn")),
    ("Dây chuyền", ("liên", "dây chuyền", "ngọc bội", "hạng liên", "thiên uy phù")),
    ("Giày", ("hài", "ngoa", "giày", "lữ hài")),
    ("Găng", ("hộ thủ", "thủ sáo", "quyền sáo", "thủ", "uyển")),
    ("Nón", ("khôi", "mão", "quan", "cân", "nón", "mũ")),
    ("Áo", ("giáp", "bào", "phục", "áo", "bố y", "dạ hành y", "ảnh vân y", "đạo y", "thanh ty y", "tử phủ y", "y ")),
    ("Vũ khí", ("kiếm", "đao", "trượng", "cung", "quạt", "phiến", "bút", "liêm", "châm", "thương", "hồn phiên", "quyền")),
    ("Pháp bảo", ("kính", "đỉnh", "tháp", "chuông", "hồ lô", "bảo châu", "pháp bảo")),
]


def get_all_filterable_affixes(slot_filter: str = "") -> List[Tuple[int, str, str]]:
    """
    Trả danh sách [(affix_id, display_name, side)] cho UI Filter Builder & Tẩy Pro.
    Nếu slot_filter != '' (vd 'Nhẫn', 'Giày', 'Áo'), chỉ giữ các dòng CÓ THỂ RA trên ô đó!
    """
    out: List[Tuple[int, str, str]] = []
    seen = set()
    for aid, meta in sorted(AFFIX_META.items()):
        slots = meta.get("slots") or []
        if slot_filter and slots and (slot_filter not in slots):
            # Ngoại lệ: Quạt/Bút/Liêm/Hồn Phiên/Châm đều thuộc ô 'Vũ khí'
            if not (slot_filter == "Vũ khí" and any(w in slots for w in ("Quạt", "Bút", "Liêm", "Hồn Phiên", "Châm"))):
                continue
        out.append((int(aid), str(meta.get("name") or f"#{aid}"), str(meta.get("side") or "")))
        seen.add(int(aid))
    for aid, nm in sorted(DEFAULT_AFFIX_NAMES.items()):
        if aid not in seen:
            out.append((int(aid), str(nm), ""))
            seen.add(int(aid))
    for aid, nm in sorted(OMEN_AFFIX_NAMES.items()):
        if aid not in seen:
            if slot_filter and aid == 43 and slot_filter != "Giày":
                continue
            out.append((int(aid), str(nm), "Phúc Duyên"))
            seen.add(int(aid))
    return out


def get_affix_display_name(aid: int) -> str:
    if aid in OMEN_AFFIX_NAMES:
        return OMEN_AFFIX_NAMES[aid]
    if aid in IMPLICIT_AFFIX_NAMES:
        return IMPLICIT_AFFIX_NAMES[aid]
    if aid in AFFIX_META:
        return str(AFFIX_META[aid].get("name") or f"#{aid}")
    return str(DEFAULT_AFFIX_NAMES.get(aid, f"#{aid}"))


def get_affix_side(aid: int) -> str:
    """Trả 'Cương' hoặc 'Nhu' từ AFFIX_META (mặc định '' nếu không rõ)."""
    meta = AFFIX_META.get(int(aid))
    if isinstance(meta, dict):
        return str(meta.get("side") or "")
    return ""


def _fmt_affix_value(aid: int, val: float, name: str = "") -> str:
    """Định dạng giá trị dòng chuẩn hiển thị trong game (vd +25, +7,9%, +87%, 3,3%)."""
    is_pct = ("%" in name) or (aid in _TENTH_SCALE_IDS) or (aid in (43, 46, 47, 54, 56, 57, 113, 114, 115, 116, 117, 118, 119, 120, 122, 123, 124, 125, 126, 127, 150, 160, 161, 162, 163, 164, 165))
    num_s = f"{val:g}".replace(".", ",")
    if is_pct:
        if name.lower().startswith("hút huyết"):
            return f"{num_s}%"
        if "−%" in name or "-%" in name:
            return f"-{num_s}%"
        return f"+{num_s}%"
    return f"+{num_s}"


def infer_gear_slot(item_name: str, extra: str = "") -> str:
    """Suy ra ô trang bị chuẩn ('Vũ khí', 'Nhẫn', 'Giày'...) từ tên món đồ."""
    low = f" {str(item_name or '').lower()} "
    for slot_nm, kws in _SLOT_KEYWORDS:
        for kw in kws:
            if kw in low:
                return slot_nm
    return ""


def _scale_affix_value(aid: int, raw_val: float) -> float:
    """Quy đổi giá trị hiển thị thật của dòng (vd 103:5:191 -> 19.1, 102:4:110 -> 11.0, 121:5:31 -> 3.1)."""
    if aid in _TENTH_SCALE_IDS:
        return round(raw_val / 10.0, 1)
    return raw_val


def parse_full_gear(extra: str, item_name: str = "") -> Optional[dict]:
    """
    Giải mã trọn vẹn chuỗi trang bị 'B...' hoặc đồ đã khảm Linh Văn 'U...~B...'
    bao gồm: Gốc, 3 Cương, 3 Nhu, Phúc Duyên, Uyên Văn, Cường hóa (+N), Tinh luyện (+%), Phẩm chất.
    Ví dụ: B324/16/8/104:108/56:4:10/1:7663.846/20.0.0/u164:5:9~9.4..114:5:89+117:5:34+116:5:14+103:5:199+104:5:192+107:4:22
    """
    if not extra:
        return None
    raw_s = str(extra).strip()
    is_legendary = raw_s.startswith("U") and ("~B" in raw_s)
    s = raw_s
    if not s.startswith("B"):
        idx_b = s.find("~B")
        if idx_b < 0:
            return None
        s = s[idx_b + 1 :]
    affixes: List[dict] = []
    omen_affixes: List[dict] = []
    uyen_affixes: List[dict] = []
    implicit: Optional[dict] = None
    enhance = 0
    rarity_idx = -1
    refine_pct = 0

    head_part, _, rest_tilde = s.partition("~")
    segs = head_part.split("/")

    # 0) Parse Gốc (phân đoạn thứ 4: <id>:<raw_val>)
    if len(segs) >= 4 and ":" in segs[3]:
        p_imp = segs[3].split(":")
        if len(p_imp) >= 2:
            try:
                imp_id = int(p_imp[0])
                imp_raw = float(re.sub(r"[^0-9.\-]", "", p_imp[1]) or "0")
                imp_val = _scale_affix_value(imp_id, imp_raw)
                imp_nm = get_affix_display_name(imp_id)
                implicit = {
                    "id": imp_id,
                    "raw_val": imp_raw,
                    "val": imp_val,
                    "name": imp_nm,
                    "val_text": _fmt_affix_value(imp_id, imp_val, imp_nm),
                }
            except Exception as _exc:
                log_suppressed("gear_filter_engine.parse_full_gear.imp", _exc)

    # 1) Parse Phúc Duyên (phân đoạn thứ 5 trước dấu '~', dạng <id>:<tier>:<val>)
    if len(segs) >= 5 and ":" in segs[4]:
        p_om = segs[4].split(":")
        if len(p_om) >= 3:
            try:
                om_id = int(p_om[0])
                om_tier = int(p_om[1])
                om_raw = float(re.sub(r"[^0-9.\-]", "", p_om[2]) or "0")
                om_nm = get_affix_display_name(om_id)
                om_clean = re.sub(r"\s*\(Phúc Duyên[^)]*\)", "", om_nm).lstrip("+% ").strip() or om_nm
                om_rec = {
                    "id": om_id,
                    "tier": om_tier,
                    "raw_val": om_raw,
                    "val": om_raw,
                    "name": om_nm,
                    "short_name": om_clean,
                    "val_text": _fmt_affix_value(om_id, om_raw, om_nm),
                    "is_omen": True,
                }
                affixes.append(om_rec)
                omen_affixes.append(om_rec)
            except Exception as _exc:
                log_suppressed("gear_filter_engine.parse_full_gear", _exc)

    # 1b) Parse Tinh luyện (segs[6] dạng 20.0.0) & Uyên Văn (bất kỳ phân đoạn bắt đầu bằng 'u', vd u164:5:9)
    if len(segs) >= 7 and "." in segs[6]:
        try:
            refine_pct = int(float(segs[6].split(".")[0]))
        except Exception:
            refine_pct = 0
    for seg_u in segs[5:]:
        if seg_u.startswith("u") and ":" in seg_u:
            p_u = seg_u[1:].split(":")
            if len(p_u) >= 3:
                try:
                    u_id = int(p_u[0])
                    u_tier = int(p_u[1])
                    u_raw = float(re.sub(r"[^0-9.\-]", "", p_u[2]) or "0")
                    u_val = _scale_affix_value(u_id, u_raw)
                    u_nm = get_affix_display_name(u_id)
                    u_rec = {
                        "id": u_id,
                        "tier": u_tier,
                        "raw_val": u_raw,
                        "val": u_val,
                        "name": u_nm,
                        "val_text": _fmt_affix_value(u_id, u_val, u_nm),
                        "is_uyen": True,
                    }
                    uyen_affixes.append(u_rec)
                except Exception as _exc:
                    log_suppressed("gear_filter_engine.parse_full_gear.uyen", _exc)

    # 1c) Parse Cường hóa & Phẩm chất ngay sau '~' (vd 9.4.. -> enhance=9, rarity_idx=4)
    if rest_tilde:
        er_part = rest_tilde.split("..", 1)[0]
        er_toks = er_part.split(".")
        try:
            if len(er_toks) >= 1 and er_toks[0].isdigit():
                enhance = int(er_toks[0])
            if len(er_toks) >= 2 and er_toks[1].isdigit():
                rarity_idx = int(er_toks[1])
        except Exception:
            pass

    # 2) Parse toàn bộ dòng Linh Tính sau dấu '..'
    if ".." in s:
        tail = s.split("..", 1)[1]
        # Cắt bỏ phần thừa nếu chuỗi dính dấu ';'
        if ";" in tail:
            tail = tail.split(";", 1)[0]
        for tok in tail.split("+"):
            tok = tok.strip()
            if not tok or ":" not in tok:
                continue
            parts = tok.split(":")
            if len(parts) >= 3:
                try:
                    aid = int(parts[0])
                    tier = int(parts[1])
                    raw_v = float(re.sub(r"[^0-9.\-]", "", parts[2]) or "0")
                    val = _scale_affix_value(aid, raw_v)
                    aname = get_affix_display_name(aid)
                    affixes.append(
                        {
                            "id": aid,
                            "tier": tier,
                            "raw_val": raw_v,
                            "val": val,
                            "name": aname,
                            "val_text": _fmt_affix_value(aid, val, aname),
                            "side": get_affix_side(aid),
                            "is_omen": False,
                        }
                    )
                except Exception:
                    continue

    normal_affs = [a for a in affixes if not a["is_omen"]]
    cuong_affs = [a for a in normal_affs if a.get("side") == "Cương"]
    nhu_affs = [a for a in normal_affs if a.get("side") != "Cương"]
    c5_count = sum(1 for a in normal_affs if a["tier"] >= 5)
    all_c5 = bool(normal_affs) and (c5_count == len(normal_affs))
    slot_nm = infer_gear_slot(item_name, s)
    rar_nm, rar_col = RARITY_LABELS.get(rarity_idx, ("", "#8b949e"))
    return {
        "slot": slot_nm,
        "item_name": item_name,
        "enhance": enhance,
        "refine_pct": refine_pct,
        "rarity_idx": rarity_idx,
        "rarity_name": rar_nm,
        "rarity_color": rar_col,
        "is_legendary": is_legendary,
        "implicit": implicit,
        "affixes": affixes,
        "normal_affixes": normal_affs,
        "cuong_affixes": cuong_affs,
        "nhu_affixes": nhu_affs,
        "omen_affixes": omen_affixes,
        "uyen_affixes": uyen_affixes,
        "line_count": len(normal_affs),
        "c5_count": c5_count,
        "all_c5": all_c5,
        "extra": raw_s,
    }


def render_gear_card_html(
    gear: dict,
    price_text: str = "",
    source_text: str = "",
    rule_name: str = "",
) -> str:
    """Trình bày chi tiết trang bị theo chiều dọc chuẩn game: Gốc → 3 Cương → 3 Nhu → Phúc Duyên → Uyên Văn."""
    import html as _html

    tier_colors = {
        6: ("#ff5555", "#ffffff"),
        5: ("#e3b341", "#141414"),
        4: ("#e07b39", "#141414"),
        3: ("#c47a35", "#141414"),
        2: ("#58a6ff", "#141414"),
        1: ("#6e7681", "#ffffff"),
    }

    def _badge(lbl: str, bg: str, fg: str) -> str:
        return (
            f"<span style='background:{bg};color:{fg};font-weight:bold;"
            f"padding:0px 4px;border-radius:2px;font-size:10px;'>{_html.escape(lbl)}</span>"
        )

    def _clean_stat_label(nm: str) -> str:
        s = re.sub(r"^\s*[+\-−]?\s*%?\s*", "", str(nm or "")).strip()
        if not s:
            return str(nm or "")
        return s[0].upper() + s[1:]

    def _row_html(badge_html: str, label: str, val_text: str, txt_color: str = "#e6edf3", val_color: str = "#f0f6fc") -> str:
        return (
            "<tr>"
            f"<td style='padding:1px 4px 1px 0;white-space:nowrap;vertical-align:top;'>{badge_html}</td>"
            f"<td style='padding:1px 6px 1px 0;color:{txt_color};font-size:11px;'>{label}</td>"
            f"<td style='padding:1px 0;color:{val_color};font-weight:bold;font-size:11px;text-align:right;white-space:nowrap;vertical-align:top;'>{_html.escape(val_text)}</td>"
            "</tr>"
        )

    enh = int(gear.get("enhance", 0) or 0)
    title_s = str(gear.get("item_name") or "Trang bị") + (f" +{enh}" if enh > 0 else "")
    parts: List[str] = [
        "<div style='font-family:Segoe UI,sans-serif;background:#161310;color:#e6edf3;padding:6px 8px;border-radius:4px;'>",
        f"<div style='color:#f0a050;font-weight:bold;font-size:13px;'>{_html.escape(title_s)}</div>",
    ]
    ref_pct = int(gear.get("refine_pct", 0) or 0)
    if ref_pct > 0:
        parts.append(f"<div style='color:#56d4c8;font-size:10px;font-weight:bold;'>Tinh luyện +{ref_pct}%</div>")

    meta_chips: List[str] = []
    rar_nm = str(gear.get("rarity_name") or "")
    if rar_nm:
        meta_chips.append(_badge(rar_nm, str(gear.get("rarity_color") or "#e06c28"), "#ffffff"))
    slot_nm = str(gear.get("slot") or "")
    if slot_nm:
        meta_chips.append(f"<span style='color:#c9d1d9;font-size:10px;'>{_html.escape(slot_nm)}</span>")
    if gear.get("is_legendary"):
        meta_chips.append(_badge("Truyền Kỳ (Đỏ)", "#da3633", "#ffffff"))
    if price_text:
        meta_chips.append(f"<span style='color:#f2cc60;font-weight:bold;font-size:11px;'>{_html.escape(price_text)}</span>")
    if meta_chips:
        parts.append("<div style='margin-top:2px;'>" + " · ".join(meta_chips) + "</div>")
    if source_text or rule_name:
        sub_txt = " · ".join(x for x in (source_text, f"🎯 {rule_name}" if rule_name else "") if x)
        parts.append(f"<div style='color:#8b949e;font-size:10px;margin-top:1px;'>{_html.escape(sub_txt)}</div>")

    parts.append("<hr style='border:none;border-top:1px solid #383028;margin:4px 0;'/>")
    parts.append("<table width='100%' cellspacing='0' cellpadding='0'>")

    imp = gear.get("implicit")
    if isinstance(imp, dict):
        imp_lbl = _html.escape(_clean_stat_label(str(imp.get("name") or "")))
        parts.append(_row_html(_badge("Gốc", "#4b7bec", "#ffffff"), imp_lbl, str(imp.get("val_text") or ""), "#8ab4f8", "#8ab4f8"))

    cuong = gear.get("cuong_affixes") or []
    if cuong:
        parts.append("<tr><td colspan='3' style='padding:5px 0 2px 0;color:#8b949e;font-size:10px;font-weight:bold;letter-spacing:0.6px;'>LINH TÍNH · CƯƠNG</td></tr>")
        for a in cuong:
            t = int(a.get("tier", 1) or 1)
            bg, fg = tier_colors.get(t, ("#6e7681", "#ffffff"))
            parts.append(_row_html(_badge(f"C{t}", bg, fg), _html.escape(_clean_stat_label(str(a.get("name") or ""))), str(a.get("val_text") or "")))

    nhu = gear.get("nhu_affixes") or []
    if nhu:
        parts.append("<tr><td colspan='3' style='padding:5px 0 2px 0;color:#8b949e;font-size:10px;font-weight:bold;letter-spacing:0.6px;'>LINH TÍNH · NHU</td></tr>")
        for a in nhu:
            t = int(a.get("tier", 1) or 1)
            bg, fg = tier_colors.get(t, ("#6e7681", "#ffffff"))
            parts.append(_row_html(_badge(f"C{t}", bg, fg), _html.escape(_clean_stat_label(str(a.get("name") or ""))), str(a.get("val_text") or "")))

    omens = gear.get("omen_affixes") or []
    if omens:
        parts.append("<tr><td colspan='3' style='padding:5px 0 2px 0;color:#8b949e;font-size:10px;font-weight:bold;letter-spacing:0.6px;'>PHÚC DUYÊN</td></tr>")
        for a in omens:
            t = int(a.get("tier", 1) or 1)
            bg, fg = tier_colors.get(t, ("#6e7681", "#ffffff"))
            lbl = _html.escape(str(a.get("short_name") or _clean_stat_label(str(a.get("name") or ""))))
            parts.append(_row_html(_badge(f"C{t}", bg, fg), lbl, str(a.get("val_text") or ""), "#56d364", "#56d364"))

    uyens = gear.get("uyen_affixes") or []
    if uyens:
        parts.append("<tr><td colspan='3' style='padding:5px 0 2px 0;color:#8b949e;font-size:10px;font-weight:bold;letter-spacing:0.6px;'>UYÊN VĂN</td></tr>")
        for a in uyens:
            t = int(a.get("tier", 1) or 1)
            bg, fg = tier_colors.get(t, ("#6e7681", "#ffffff"))
            lbl = "👁 " + _html.escape(_clean_stat_label(str(a.get("name") or "")))
            parts.append(_row_html(_badge(f"C{t}", bg, fg), lbl, str(a.get("val_text") or ""), "#56d4c8", "#56d4c8"))

    parts.append("</table></div>")
    return "".join(parts)


def _stat_matches(gear_affixes: List[dict], cond: dict) -> Optional[dict]:
    """Kiểm tra 1 điều kiện dòng {affix_id, min_tier, min_val, max_val} có khớp với danh sách dòng trên đồ không."""
    cid = int(cond.get("affix_id", 0) or 0)
    min_t = int(cond.get("min_tier", 1) or 1)
    min_v = float(cond.get("min_val", 0) or 0)
    max_v = float(cond.get("max_val", 0) or 0)
    for a in gear_affixes:
        if cid > 0 and int(a["id"]) != cid:
            continue
        if int(a["tier"]) < min_t:
            continue
        v = float(a["val"])
        if min_v > 0 and v < min_v:
            continue
        if max_v > 0 and v > max_v:
            continue
        return a
    return None


def evaluate_rule(gear: dict, price: int, rule: dict) -> Optional[dict]:
    """Đánh giá 1 món đồ với 1 PoE-style Filter Rule. Trả về dict kết quả khớp hoặc None."""
    if not rule.get("enabled", True):
        return None
    # Đồ Đỏ / Truyền Kỳ (U...~B...) mặc định toàn bộ dòng đều là C5 -> bỏ qua, KHÔNG báo vào bộ lọc đồ thường!
    if gear.get("is_legendary", False) and not bool(rule.get("include_legendary", False)):
        return None
    max_p = int(rule.get("max_price", 0) or 0)
    if max_p > 0 and price > max_p:
        return None
    req_slots = [str(s) for s in (rule.get("slots") or []) if s]
    if req_slots:
        g_slot = str(gear.get("slot") or "")
        if not g_slot or g_slot not in req_slots:
            return None

    lcnt = int(gear.get("line_count", 0))
    min_l = int(rule.get("min_lines", 0) or 0)
    max_l = int(rule.get("max_lines", 0) or 0)
    if min_l > 0 and lcnt < min_l:
        return None
    if max_l > 0 and lcnt > max_l:
        return None

    if bool(rule.get("all_c5", False)):
        if not gear.get("all_c5", False) or lcnt == 0:
            return None
    min_c5 = int(rule.get("min_c5_count", 0) or 0)
    if min_c5 > 0 and int(gear.get("c5_count", 0)) < min_c5:
        return None

    all_affs = gear.get("affixes") or []
    matched_tags: List[str] = []

    for grp in rule.get("groups") or []:
        mode = str(grp.get("mode") or "AND").upper()
        stats = grp.get("stats") or []
        if not stats:
            continue
        if mode == "AND":
            for st in stats:
                hit = _stat_matches(all_affs, st)
                if hit is None:
                    return None
                matched_tags.append(f"C{hit['tier']} {hit['name']} ({hit['val']:g})")
        elif mode == "COUNT":
            need = max(1, int(grp.get("min_count", 1) or 1))
            hits = []
            for st in stats:
                hit = _stat_matches(all_affs, st)
                if hit is not None:
                    hits.append(hit)
            if len(hits) < need:
                return None
            for h in hits[:4]:
                matched_tags.append(f"C{h['tier']} {h['name']} ({h['val']:g})")
        elif mode == "NOT":
            for st in stats:
                if _stat_matches(all_affs, st) is not None:
                    return None

    if not matched_tags:
        if gear.get("all_c5"):
            matched_tags.append(f"Full C5 ({lcnt} dòng)")
        elif min_c5 > 0:
            matched_tags.append(f"{gear.get('c5_count', 0)} dòng C5")

    return {
        "rule_id": str(rule.get("id") or ""),
        "rule_name": str(rule.get("name") or "Lọc Đồ"),
        "matched_tags": matched_tags,
        "summary": ", ".join(matched_tags[:4]),
        "gear": gear,
    }


def evaluate_all_rules(extra: str, item_name: str, price: int, rules: List[dict]) -> List[dict]:
    """Đánh giá 1 món đồ qua toàn bộ danh sách PoE Filter Rules đang bật."""
    if not rules:
        return []
    gear = parse_full_gear(extra, item_name)
    if gear is None:
        return []
    hits: List[dict] = []
    for r in rules:
        m = evaluate_rule(gear, price, r)
        if m is not None:
            hits.append(m)
    return hits


def get_starter_rules() -> List[dict]:
    """Bộ quy tắc mẫu kiểu PoE Trade (bao gồm toàn bộ tiêu chí người dùng đã yêu cầu — chỉnh sửa/bật tắt tự do)."""
    atk_pool = [
        {"affix_id": 101, "min_tier": 4, "min_val": 0, "max_val": 0},  # + Công
        {"affix_id": 102, "min_tier": 4, "min_val": 0, "max_val": 0},  # +% Công
        {"affix_id": 103, "min_tier": 4, "min_val": 0, "max_val": 0},  # +% ST hệ của chiêu
        {"affix_id": 104, "min_tier": 4, "min_val": 0, "max_val": 0},  # +% ST chiêu
        {"affix_id": 105, "min_tier": 4, "min_val": 0, "max_val": 0},  # +% ST tinh anh & boss
        {"affix_id": 152, "min_tier": 4, "min_val": 0, "max_val": 0},  # +% ST hệ Hỏa
    ]
    return [
        {
            "id": "tpl_stcm_2atk",
            "name": "🔥 C5 STCM (77–95) + ≥2 dòng Công/ST",
            "enabled": True,
            "slots": ["Vũ khí", "Găng", "Dây chuyền"],
            "max_price": 0,
            "min_lines": 0,
            "max_lines": 0,
            "min_c5_count": 0,
            "all_c5": False,
            "groups": [
                {"mode": "AND", "min_count": 1, "stats": [{"affix_id": 114, "min_tier": 5, "min_val": 77, "max_val": 95}]},
                {"mode": "COUNT", "min_count": 2, "stats": list(atk_pool)},
            ],
        },
        {
            "id": "tpl_weapon_crit",
            "name": "⚔ Vũ khí: C5 % Chí mạng + ≥2 dòng Công/ST",
            "enabled": True,
            "slots": ["Vũ khí"],
            "max_price": 0,
            "min_lines": 0,
            "max_lines": 0,
            "min_c5_count": 0,
            "all_c5": False,
            "groups": [
                {"mode": "AND", "min_count": 1, "stats": [{"affix_id": 113, "min_tier": 5, "min_val": 0, "max_val": 0}]},
                {"mode": "COUNT", "min_count": 2, "stats": list(atk_pool)},
            ],
        },
        {
            "id": "tpl_neck_status",
            "name": "📿 Dây chuyền: C5 ST mục tiêu có trạng thái",
            "enabled": True,
            "slots": ["Dây chuyền"],
            "max_price": 0,
            "min_lines": 0,
            "max_lines": 0,
            "min_c5_count": 0,
            "all_c5": False,
            "groups": [
                {"mode": "AND", "min_count": 1, "stats": [{"affix_id": 164, "min_tier": 5, "min_val": 0, "max_val": 0}]},
                {"mode": "COUNT", "min_count": 1, "stats": list(atk_pool) + [{"affix_id": 114, "min_tier": 4, "min_val": 0, "max_val": 0}]},
            ],
        },
        {
            "id": "tpl_armor_def_boss",
            "name": "🛡 Áo / Nón: C5 Phòng thủ món + C5 Giảm ST Boss",
            "enabled": True,
            "slots": ["Áo", "Nón"],
            "max_price": 0,
            "min_lines": 0,
            "max_lines": 0,
            "min_c5_count": 0,
            "all_c5": False,
            "groups": [
                {
                    "mode": "AND",
                    "min_count": 1,
                    "stats": [
                        {"affix_id": 111, "min_tier": 5, "min_val": 0, "max_val": 0},
                        {"affix_id": 112, "min_tier": 5, "min_val": 0, "max_val": 0},
                    ],
                }
            ],
        },
        {
            "id": "tpl_boots_speed",
            "name": "🥾 Giày: C5 Tốc chạy (Phúc Duyên)",
            "enabled": True,
            "slots": ["Giày"],
            "max_price": 0,
            "min_lines": 0,
            "max_lines": 0,
            "min_c5_count": 0,
            "all_c5": False,
            "groups": [
                {"mode": "AND", "min_count": 1, "stats": [{"affix_id": 43, "min_tier": 5, "min_val": 0, "max_val": 0}]}
            ],
        },
        {
            "id": "tpl_full_c5",
            "name": "💎 Trang bị Full C5 (≥ 4 dòng đều C5)",
            "enabled": True,
            "slots": [],
            "max_price": 0,
            "min_lines": 4,
            "max_lines": 0,
            "min_c5_count": 0,
            "all_c5": True,
            "groups": [],
        },
        {
            "id": "tpl_clean_base_c5",
            "name": "✨ Phôi sạch 1–2 dòng có C5 Công/ST/STCM",
            "enabled": False,
            "slots": [],
            "max_price": 0,
            "min_lines": 1,
            "max_lines": 2,
            "min_c5_count": 1,
            "all_c5": False,
            "groups": [
                {
                    "mode": "COUNT",
                    "min_count": 1,
                    "stats": [
                        {"affix_id": 102, "min_tier": 5, "min_val": 0, "max_val": 0},
                        {"affix_id": 103, "min_tier": 5, "min_val": 0, "max_val": 0},
                        {"affix_id": 104, "min_tier": 5, "min_val": 0, "max_val": 0},
                        {"affix_id": 113, "min_tier": 5, "min_val": 0, "max_val": 0},
                        {"affix_id": 114, "min_tier": 5, "min_val": 0, "max_val": 0},
                        {"affix_id": 152, "min_tier": 5, "min_val": 0, "max_val": 0},
                        {"affix_id": 164, "min_tier": 5, "min_val": 0, "max_val": 0},
                    ],
                }
            ],
        },
    ]


def _filters_file(base_dir: Optional[Path] = None) -> Path:
    if base_dir is None:
        base_dir = Path(__file__).resolve().parent.parent
    d = Path(base_dir) / "memory"
    d.mkdir(parents=True, exist_ok=True)
    return d / "gear_filters.json"


def load_gear_filters(base_dir: Optional[Path] = None) -> List[dict]:
    p = _filters_file(base_dir)
    if p.is_file():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return data
        except Exception as _exc:
            log_suppressed('gear_filter_engine.load_gear_filters', _exc)
    rules = get_starter_rules()
    save_gear_filters(rules, base_dir)
    return rules


def save_gear_filters(rules: List[dict], base_dir: Optional[Path] = None) -> None:
    p = _filters_file(base_dir)
    try:
        p.write_text(json.dumps(rules, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as _exc:
        log_suppressed('gear_filter_engine.save_gear_filters', _exc)


def new_blank_rule(name: str = "Bộ lọc mới") -> dict:
    return {
        "id": f"rule_{uuid.uuid4().hex[:8]}",
        "name": name,
        "enabled": True,
        "slots": [],
        "max_price": 0,
        "min_lines": 0,
        "max_lines": 0,
        "min_c5_count": 0,
        "all_c5": False,
        "groups": [{"mode": "AND", "min_count": 1, "stats": []}],
    }
