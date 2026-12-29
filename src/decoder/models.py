"""Core data models, item catalogs, rarity & EXP/Căn Cơ helpers for PacketDecoder."""
from __future__ import annotations
from diag_logger import log_suppressed

import json
import math
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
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

@dataclass
class LiveBossState:
    """Trạng thái 1 con Boss đang sống trên toàn bản đồ thế giới (từ gói sub=0x58)."""

    key: str  # "boss_id:map_id:channel"
    boss_id: int
    boss_name: str
    realm: str
    category: str  # world_boss | echo_boss | yeu_vuong | roaming_dragon | map_boss | other_boss
    badge_label: str
    badge_color: str
    map_id: int
    map_name: str
    channel: int
    entity_id: int
    x: int
    y: int
    hp: int
    max_hp: int
    hp_pct: float
    in_combat: bool
    expire_ts: int
    channels: List[int] = field(default_factory=list)  # Danh sách Khu thực tế giải mã từ bitmask cuối gói 0x58
    shared_hp: bool = False  # True nếu gói 0x58 báo >1 Khu cùng sống (HP chỉ là mức thấp nhất toàn map, chưa rõ riêng từng Khu)
    detected_at: str = field(default_factory=lambda: datetime.now().strftime("%H:%M:%S"))


@dataclass
class CharacterState:
    """Trạng thái realtime của 1 nhân vật trích xuất thụ động từ WebSocket."""

    name: str = ""
    tier: int = 0
    realm: str = "Chưa rõ"
    tu_vi: int = 0
    tu_vi_max: int = 0
    tu_vi_pct: float = 0.0
    can_co_tier: int = 0
    can_co_pct: float = 0.0
    can_co_raw: Dict[int, int] = field(default_factory=dict)  # realm_idx (0=LK,1=TC,2=KD,3=NA) -> tổng tu vi Căn Cơ
    hp: int = 0
    mp: int = 0
    spirit_stones: int = 0
    map_id: int = -1
    map_name: str = "Chưa rõ"
    channel: int = 0
    auto_combat: bool = False
    inventory: List[dict] = field(default_factory=list)  # [{item_id, qty, slot, bound}]
    specialty_inventory: List[dict] = field(default_factory=list)  # [{item_id, qty, slot, bound}] từ 0xce/0xcf
    specialty_tabs: Dict[int, List[dict]] = field(default_factory=dict)  # tab_id -> danh sách vật phẩm từ 0xce
    specialty_cf_map: Dict[int, int] = field(default_factory=dict)  # item_id -> tradeable_qty từ 0xcf
    bag_used: int = 0
    daily_quests: List[dict] = field(default_factory=list)  # [{qid, day, progress}]
    ruins_left: int = -1  # -1 = chưa rõ, 0..5 = số lượt tầm kinh còn lại
    thien_duyen: int = -1  # -1 = chưa rõ, 0..300 = điểm Thiện duyên hiện tại
    boss_daily_kills: Dict[int, int] = field(default_factory=dict)  # boss_id -> số lần đã hạ hôm nay (tối đa 3 lượt thưởng)
    boss_daily_kills_day: int = 0  # mốc ngày UTC+7 (int((ts+7*3600)//86400)) để tự reset 00:00
    last_updated: str = ""


@dataclass
class BossRealtimeEvent:
    """Một sự kiện Boss/Yêu Vương phát hiện realtime từ Chat Hệ thống hoặc World Map."""

    event_key: str
    category: str  # yeu_vuong | world_boss | map_boss | roaming_dragon | spider_queen | other_boss
    boss_name: str
    map_name: str
    channels: str
    status: str  # upcoming | active | ended
    detail: str
    detected_at: str = field(default_factory=lambda: datetime.now().strftime("%H:%M:%S"))


@dataclass
class WorldEventItem:
    """Một sự kiện thế giới đang diễn ra trích từ gói 0x7b (gửi mỗi ~4s)."""

    event_key: str
    event_type: str  # linh_vuc | linh_mach | di_bao | co_phu | dot_yeu_thu | hon_khieu | other_event
    map_name: str
    detail: str
    detected_at: str = field(default_factory=lambda: datetime.now().strftime("%H:%M:%S"))


@dataclass
class LootDropEvent:
    """Một vật phẩm vừa nhặt được trích trực tiếp từ gói RECV 0x51 (<color=#HEX>+N Tên</color>)."""

    slot_key: str
    char_name: str
    color_hex: str
    rarity: str  # red | gold | purple | blue | green | normal
    item_text: str
    detected_at: str = field(default_factory=lambda: datetime.now().strftime("%H:%M:%S"))


_RE_LOOT_COLOR = re.compile(r"<color=(#[0-9a-fA-F]{6,8})>\s*(\+[^<]+?)\s*</color>")

# Danh sách vật liệu đột phá mọi cảnh giới (KHÔNG gồm Địa bảo thường) để báo ngay vào Tin Nhanh nhân vật
_BREAKTHROUGH_ITEM_NAMES = frozenset(
    {
        # Trúc Cơ
        "trúc cơ đan",
        "cửu chuyển trúc cơ đan",
        # Kim Đan & Củng cố phẩm
        "kết đan dịch (hạ phẩm)",
        "kết đan dịch (trung phẩm)",
        "kết đan dịch (thượng phẩm)",
        "sơn tiêu hồn cốt",
        "cổ thành âm ngọc",
        "kim hoàn xà đảm",
        "hắc trạch giao châu",
        "lão tổ yêu đan",
        "kim sa đạo ấn",
        "u minh quỷ hỏa tinh",
        "đọa tiên huyết vũ",
        "kim hành tinh hoa",
        "hỏa hành tinh hoa",
        "thủy hành tinh hoa",
        "thổ hành tinh hoa",
        "mộc hành tinh hoa",
        "thuần kim tinh hoa",
        "thuần hỏa tinh hoa",
        "thuần thủy tinh hoa",
        "thuần thổ tinh hoa",
        "thuần mộc tinh hoa",
        "lôi vũ linh",
        # Nguyên Anh & 3 Ải Nguyên Anh
        "nguyên anh quả",
        "nguyên anh quả (trung phẩm)",
        "nguyên anh quả (thượng phẩm)",
        "anh quả hạt",
        "dưỡng anh đan",
        "định tâm hương",
        "cổ anh tàn hồn",
        "nguyên khí châu kim",
        "nguyên khí châu hỏa",
        "nguyên khí châu thủy",
        "nguyên khí châu thổ",
        "nguyên khí châu mộc",
        "thuần nguyên khí châu kim",
        "thuần nguyên khí châu hỏa",
        "thuần nguyên khí châu thủy",
        "thuần nguyên khí châu thổ",
        "thuần nguyên khí châu mộc",
        "nguyên khí thạch",
        "hư không tinh",
        "tử lôi tinh",
        "thái hư tinh",
        # Cảnh giới cao hơn & Hộ Đạo
        "hóa thần đan",
        "luyện hư đan",
        "hợp thể đan",
        "đại thừa đan",
        "độ kiếp đan",
        "phi thăng đan",
        "hộ đạo phù",
    }
)


def _is_breakthrough_or_fragment(name_low: str) -> bool:
    """Kiểm tra vật phẩm có phải Mảnh (mọi loại) hoặc Vật liệu đột phá cảnh giới (không tính Địa bảo) hay không."""
    if not name_low:
        return False
    if (
        name_low.startswith("mảnh ")
        or " mảnh " in name_low
        or name_low.endswith("tàn văn")
        or name_low == "hộp mảnh phôi vũ khí"
    ):
        return True
    return name_low in _BREAKTHROUGH_ITEM_NAMES


def classify_color_rarity(color_hex: str) -> str:
    """Phân loại phẩm chất theo mã màu #RRGGBB của game."""
    c = color_hex.lstrip("#").upper()
    if len(c) < 6:
        return "normal"
    try:
        r = int(c[0:2], 16)
        g = int(c[2:4], 16)
        b = int(c[4:6], 16)
    except ValueError:
        return "normal"

    # Đỏ / Chí tôn (R rất cao, G và B thấp)
    if r >= 200 and g <= 110 and b <= 110:
        return "red"
    # Vàng / Cam / Truyền Kỳ (vd #E8C547: R cao, G cao, B thấp)
    if r >= 200 and g >= 140 and b <= 120:
        return "gold"
    # Tím / Huyền phẩm (vd #E08CFF: R và B đều cao, G thấp hơn)
    if r >= 160 and b >= 180 and g <= 170:
        return "purple"
    # Xanh dương / Lam
    if b >= 180 and r <= 130:
        return "blue"
    # Xanh lá / Lục
    if g >= 170 and r <= 140 and b <= 140:
        return "green"
    return "normal"
_RE_YEU_VUONG_SOON = re.compile(
    r"ở\s+([^:]+):\s*(\d+\s*phút\s*nữa)\s*Yêu\s*vương\s*xuất\s*tuần.*?(?:\((Khu[^)]+)\))?",
    re.IGNORECASE,
)
_RE_YEU_VUONG_ACTIVE = re.compile(
    r"Yêu\s*vương\s*xuất\s*tuần\s*quanh\s*([^!]+)!.*?(?:\((Khu[^)]+)\))?",
    re.IGNORECASE,
)
_RE_YEU_VUONG_ENDED = re.compile(
    r"(Khu\s*\d+)\s*[·\-]\s*Yêu\s*vương\s*ở\s*([^\s:]+(?:\s+[^\s:]+)*?)\s*đã\s*(?:rời\s*đi|bị\s*hạ)",
    re.IGNORECASE,
)
_RE_TOOLTIP_YEU_VUONG = re.compile(
    r"Yêu\s*Vương\s*Tuần\s*Sơn\s*·\s*([^·]+)\s*·\s*(Khu[^·]+)\s*·\s*(.+)",
    re.IGNORECASE,
)
_RE_BOSS_GENERAL = re.compile(
    r"(Boss\s*(?:sắp\s*xuất\s*hiện|đang\s*xuất\s*hiện)|Sơn\s*Tiêu\s*Vương|Long\s*Uyên\s*Hắc\s*Long|"
    r"Thanh\s*Tiêu\s*Tinh\s*Long|Tử\s*Tiêu\s*Tinh\s*Long|Huyền\s*Tinh\s*Chu\s*Mẫu|Trúc\s*Đảo\s*Huyền\s*Quy)",
    re.IGNORECASE,
)
_RE_KHU_EXTRACT = re.compile(r"(Khu\s*\d+(?:\s*,\s*\d+)*)", re.IGNORECASE)
_RE_COLOR_TAG = re.compile(r"</?color[^>]*>", re.IGNORECASE)

# Các từ khóa mã dịch thuật (key tiếng Anh trong gói 0x5d) liên quan đến Boss / Yêu Vương
_NOTICE_BOSS_KEYS = (
    "boss",
    "yeu_vuong",
    "tuan_son",
    "tinh_long",
    "tu_tieu",
    "tử tiêu",
    "thanh_tieu",
    "thanh tiêu",
    "linh_long",
    "chu_mau",
    "hac_long",
    "son_tieu",
    "huyen_quy",
    "niem_vuong",
    "world_boss",
    "map_boss",
)

# Danh sách tên/hậu tố Boss đặc trưng để nhận diện trong gói đồng bộ World Map & Spawn 0x49
_KNOWN_BOSS_NAMES = (
    "Long Uyên Hắc Long",
    "Sơn Tiêu Vương",
    "Thanh Tiêu Tinh Long",
    "Tử Tiêu Tinh Long",
    "Huyền Tinh Chu Mẫu",
    "Trúc Đảo Huyền Quy",
    "Thôn Câu Niêm Vương",
    "Độc Thiềm Vương",
    "Xích Mục Lang Vương",
    "Kim Sa Thi Vương",
    "Cửu U Câu Hồn Sứ",
    "Sa Tặc Thủ Lĩnh",
)

_RE_PORTAL_MAP = re.compile(
    r"(?:Truyền\s*tống\s*tới|Đã\s*khai\s*Truyền\s*Tống\s*Trận)\s+([^.,:!\x00-\x1f]{3,40})",
    re.IGNORECASE,
)

# Bảng tra tên vật phẩm chuẩn <-> item_id từ assets/wiki_items.json cho tính năng Nổ Hũ, 0x5c & định giá Chợ
def _load_item_maps() -> Tuple[Dict[str, int], Dict[int, str]]:
    try:
        p = Path(__file__).resolve().parent.parent / "assets" / "wiki_items.json"
        if not p.exists():
            return {}, {}
        data = json.loads(p.read_text(encoding="utf-8"))
        items = data.get("items", data) if isinstance(data, dict) else data
        name_to_id: Dict[str, int] = {}
        id_to_name: Dict[int, str] = {}
        for x in items:
            if "id" in x and "n" in x:
                iid = int(x["id"])
                nm = str(x["n"]).strip()
                name_to_id[nm.lower()] = iid
                id_to_name[iid] = nm
        # Tải thêm tên đã tự học từ memory/learned_names.json
        lp = Path(__file__).resolve().parent.parent / "memory" / "learned_names.json"
        if lp.exists():
            ldata = json.loads(lp.read_text(encoding="utf-8"))
            if isinstance(ldata, dict):
                for k_str, v_nm in ldata.items():
                    if str(k_str).isdigit() and str(v_nm or "").strip():
                        iid = int(k_str)
                        nm = str(v_nm).strip()
                        if iid not in id_to_name:
                            id_to_name[iid] = nm
                            name_to_id.setdefault(nm.lower(), iid)
        return name_to_id, id_to_name
    except Exception:
        return {}, {}


_LEARNED_NAMES_PATH = Path(__file__).resolve().parent.parent.parent / "memory" / "learned_names.json"
_STATIC_CATALOG_PATH = Path(__file__).resolve().parent.parent.parent / "memory" / "knowledge" / "static_catalog.json"
_UNIQUE_NAMES_LOWER: set = set()
_UNIQUE_ID_TO_NAME: Dict[int, str] = {}


def merge_static_catalog(catalog: dict) -> int:
    """Nạp Tier-1 từ điển tĩnh từ Web.data (KnowledgeEngine) vào bảng tên toàn cục (xóa #12345 & nhận diện Thiên Tứ/Truyền Kỳ)."""
    if not isinstance(catalog, dict):
        return 0
    added = 0
    for sid_s, nm in (catalog.get("items") or {}).items():
        if str(sid_s).isdigit() and isinstance(nm, str) and nm.strip():
            iid = int(sid_s)
            if iid not in _ITEM_ID_TO_NAME:
                added += 1
            _ITEM_ID_TO_NAME[iid] = nm.strip()
            _ITEM_NAME_TO_ID[nm.strip().lower()] = iid
    for mid_s, mnm in (catalog.get("maps") or {}).items():
        if str(mid_s).isdigit() and isinstance(mnm, str) and mnm.strip():
            # Tier-1 từ Web.data luôn ghi đè tên map cũ/bẩn do WS tự học trước đó
            MAP_ID_TO_NAME[int(mid_s)] = mnm.strip()
    for bid_s, bnm in (catalog.get("bosses") or {}).items():
        if str(bid_s).isdigit() and isinstance(bnm, str) and bnm.strip():
            from boss_catalog import BOSS_ID_TO_INFO as _BOSS_INFO_MAP
            bid = int(bid_s)
            if bid < 5000 and bid not in _BOSS_INFO_MAP:
                _BOSS_INFO_MAP[bid] = {"n": bnm.strip(), "kind": "Boss", "k": "World", "echo": False, "rn": ""}
    for uid_k, uinfo in (catalog.get("uniques") or {}).items():
        if isinstance(uinfo, dict):
            unm_raw = str(uinfo.get("name") or "").strip()
            if unm_raw:
                _UNIQUE_NAMES_LOWER.add(unm_raw.lower())
                if str(uid_k).isdigit():
                    _UNIQUE_ID_TO_NAME[int(uid_k)] = unm_raw
    return added


def resolve_market_item_name(item_id: int, meta: str = "") -> str:
    """Tra cứu tên hiển thị chính xác cho vật phẩm chợ (ưu tiên tên Đồ Đỏ Truyền Kỳ U<id>_ nếu có)."""
    if meta and meta.startswith("U"):
        m_u = re.match(r"^U(\d+)_", meta)
        if m_u:
            unm = _UNIQUE_ID_TO_NAME.get(int(m_u.group(1)))
            if unm:
                return unm
    return _ITEM_ID_TO_NAME.get(int(item_id), f"Vật phẩm #{item_id}")


def learn_item_name(item_id: int, name: str) -> None:
    """Tự học và lưu vĩnh viễn cặp (item_id -> tên thật) để loại bỏ hiển thị '#12345' theo thời gian."""
    try:
        iid = int(item_id)
        nm = str(name or "").strip()
        if iid <= 0 or not nm or nm.startswith("#") or "vật phẩm #" in nm.lower():
            return
        if _ITEM_ID_TO_NAME.get(iid) == nm:
            return
        _ITEM_ID_TO_NAME[iid] = nm
        _ITEM_NAME_TO_ID[nm.lower()] = iid
        data: Dict[str, str] = {}
        if _LEARNED_NAMES_PATH.exists():
            try:
                old = json.loads(_LEARNED_NAMES_PATH.read_text(encoding="utf-8"))
                if isinstance(old, dict):
                    data = {str(k): str(v) for k, v in old.items()}
            except Exception:
                data = {}
        data[str(iid)] = nm
        _LEARNED_NAMES_PATH.parent.mkdir(parents=True, exist_ok=True)
        _LEARNED_NAMES_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as _exc:
        log_suppressed('models.learn_item_name', _exc)


# Mốc Tu Vi tối đa theo cảnh giới (tier 1..16) & bảng bước nhảy 10 tầng Căn Cơ (0=LK, 1=TC, 2=KD, 3=NA)
_TIER_TU_VI_MAX: Dict[int, int] = {
    1: 1000, 2: 3000, 3: 8000, 4: 20000,
    5: 150_000, 6: 400_000, 7: 1_000_000, 8: 2_500_000,
    9: 30_000_000, 10: 80_000_000, 11: 160_000_000, 12: 300_000_000,
    13: 800_000_000, 14: 1_800_000_000, 15: 3_500_000_000, 16: 6_000_000_000,
}

_CAN_CO_STEPS: Dict[int, Tuple[int, ...]] = {
    0: (500, 600, 700, 800, 900, 1000, 1100, 1200, 1300, 1400),
    1: (1_000_000, 1_150_000, 1_300_000, 1_450_000, 1_600_000, 1_750_000, 1_900_000, 2_050_000, 2_200_000, 2_350_000),
    2: (300_000_000, 350_000_000, 400_000_000, 450_000_000, 500_000_000, 550_000_000, 600_000_000, 650_000_000, 700_000_000, 750_000_000),
    3: (3_000_000_000, 3_500_000_000, 4_000_000_000, 4_500_000_000, 5_000_000_000, 5_500_000_000, 6_000_000_000, 6_500_000_000, 7_000_000_000, 7_500_000_000),
}


def update_char_exp_and_canco(ch: CharacterState) -> None:
    """Tính % Tu Vi và Tầng / % Căn Cơ cho CharacterState từ dữ liệu gói 0x44 / 0x5e."""
    tmax = _TIER_TU_VI_MAX.get(int(ch.tier), 0)
    if tmax > 0:
        ch.tu_vi_max = tmax
        ch.tu_vi_pct = min(100.0, max(0.0, float(ch.tu_vi) * 100.0 / float(tmax)))
    if ch.can_co_raw and ch.tier > 0:
        r_idx = min(3, max(0, (int(ch.tier) - 1) // 4))
        total_cc = int(ch.can_co_raw.get(r_idx, 0) or 0)
        steps = _CAN_CO_STEPS.get(r_idx, _CAN_CO_STEPS[2])
        rem = total_cc
        tier_cc = 0
        pct_cc = 0.0
        for st_need in steps:
            if rem >= st_need:
                rem -= st_need
                tier_cc += 1
            else:
                pct_cc = min(99.9, max(0.0, rem * 100.0 / float(st_need)))
                break
        if tier_cc >= len(steps):
            tier_cc = len(steps)
            pct_cc = 100.0
        ch.can_co_tier = tier_cc
        ch.can_co_pct = pct_cc


_ITEM_NAME_TO_ID, _ITEM_ID_TO_NAME = _load_item_maps()
if _STATIC_CATALOG_PATH.is_file():
    try:
        merge_static_catalog(json.loads(_STATIC_CATALOG_PATH.read_text(encoding="utf-8")))
    except Exception as _exc:
        log_suppressed('models.module', _exc)

# Từ khóa nhận diện Tầng S (Nổ hũ thật: nguyên liệu đột phá nguyên viên & đồ cực phẩm)
_JACKPOT_TIER_S_KEYWORDS = (
    "sơn tiêu hồn cốt",
    "cổ thành âm ngọc",
    "kim hoàn xà đảm",
    "hắc trạch giao châu",
    "lão tổ yêu đan",
    "kim sa đạo ấn",
    "u minh quỷ hỏa tinh",
    "đọa tiên huyết vũ",
    "tinh hoa",
    "lôi vũ linh",
    "phong linh tinh",
    "đạo văn",
    "định tính thạch",
    "phụ linh thạch",
    "tạo hóa thạch",
    "thái hư tiên cốt",
    "tử lôi tinh",
    "thái hư tinh",
    "uyên chủ nhãn",
    "thâm uyên tinh",
    "thiên niên",
    "truyền kỳ",
    "kết đan dịch",
    "nguyên anh quả",
    "cửu chuyển",
    "phá cảnh đan",
)
_RE_GAIN_ITEM = re.compile(r"\+(\d+)\s+([^,.\n\r<;|\x00-\x1f]{2,48})")




__all__ = [
    "LiveBossState",
    "CharacterState",
    "BossRealtimeEvent",
    "WorldEventItem",
    "LootDropEvent",
    "_RE_LOOT_COLOR",
    "_BREAKTHROUGH_ITEM_NAMES",
    "_is_breakthrough_or_fragment",
    "classify_color_rarity",
    "_RE_YEU_VUONG_SOON",
    "_RE_YEU_VUONG_ACTIVE",
    "_RE_YEU_VUONG_ENDED",
    "_RE_TOOLTIP_YEU_VUONG",
    "_RE_BOSS_GENERAL",
    "_RE_KHU_EXTRACT",
    "_RE_COLOR_TAG",
    "_NOTICE_BOSS_KEYS",
    "_KNOWN_BOSS_NAMES",
    "_RE_PORTAL_MAP",
    "_load_item_maps",
    "_ITEM_NAME_TO_ID",
    "_ITEM_ID_TO_NAME",
    "_LEARNED_NAMES_PATH",
    "_STATIC_CATALOG_PATH",
    "_UNIQUE_NAMES_LOWER",
    "_UNIQUE_ID_TO_NAME",
    "resolve_market_item_name",
    "merge_static_catalog",
    "learn_item_name",
    "_TIER_TU_VI_MAX",
    "_CAN_CO_STEPS",
    "update_char_exp_and_canco",
    "_JACKPOT_TIER_S_KEYWORDS",
    "_RE_GAIN_ITEM",
]
