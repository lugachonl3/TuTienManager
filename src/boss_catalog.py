from diag_logger import log_suppressed
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

VN_TZ = timezone(timedelta(hours=7))
ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
BOSS_ICONS_DIR = ASSETS_DIR / "boss_icons"

# 9 cảnh giới × 4 kỳ = 36 bậc (từ wiki/canh-gioi.html)
REALM_NAMES = [
    "Luyện Khí",
    "Trúc Cơ",
    "Kim Đan",
    "Nguyên Anh",
    "Hóa Thần",
    "Luyện Hư",
    "Hợp Thể",
    "Đại Thừa",
    "Độ Kiếp",
]
STAGE_NAMES = ["Sơ kỳ", "Trung kỳ", "Hậu kỳ", "Viên mãn"]


def tier_to_realm_name(tier: int) -> str:
    """Chuyển bậc số (1..36+) sang tên cảnh giới tiếng Việt."""
    if tier <= 0:
        return "Phàm nhân"
    if tier > 36:
        return f"Phi Thăng tầng {tier - 36}"
    realm_idx = (tier - 1) // 4
    stage_idx = (tier - 1) % 4
    return f"{REALM_NAMES[realm_idx]} {STAGE_NAMES[stage_idx]}"


# Bảng ánh xạ Map ID & Boss ID (tự động nạp đầy đủ 38 Map & 61+ Boss từ assets/wiki_world.json)
MAP_ID_TO_NAME: Dict[int, str] = {
    0: "Thanh Khê Thôn",
    1: "Kinh Cức Lâm",
    5: "Kim Sa Hạp Cốc",
    6: "Cửu U Chiểu",
    17: "Long Uyên Phong",
    20: "Địa Hỏa Ma Uyên",
    27: "Đông Chân Đèo",
    31: "Tây Bắc Tinh Duyên",
    32: "Huyết Nguyệt Cốc",
    80: "Bích Diễm Uyên",
    214: "Linh Vực · Thổ",
    216: "Tâm Ma Huyễn Cảnh",
    218: "Tiên Khư",
    223: "Thiên Cung Tàn Điện",
    227: "Uyên Hạch",
}

LEARNED_MAPS_FILE = ASSETS_DIR.parent / "memory" / "learned_maps.json"

BOSS_ID_TO_INFO: Dict[int, Dict[str, Any]] = {
    986: {"n": "Hộ Dược Yêu Vương", "kind": "Sự kiện / Yêu Vương", "k": "MapEvent", "echo": False, "rn": "Kim Đan", "r": 11, "reach": 60.0, "map_id": -1},
    1062: {"n": "Khích Nhãn Yêu", "kind": "Sự kiện Uyên Khích", "k": "MapEvent", "echo": False, "rn": "Uyên", "r": 12, "reach": 60.0, "map_id": -1},
    1063: {"n": "Bích Diễm Toan Nghê", "kind": "Boss Bản Đồ", "k": "Map", "echo": False, "rn": "Kim Đan Viên mãn", "r": 12, "reach": 70.0, "map_id": 80},
    1064: {"n": "Uyên Hạch Độc Tôn", "kind": "Boss Bản Đồ", "k": "Map", "echo": False, "rn": "Kim Đan Hậu", "r": 11, "reach": 80.0, "map_id": 227},
}

from boss_patterns import (
    BOSS_PATTERNS,
    get_all_summon_kinds,
)

# Vật triệu hồi / cơ chế của Boss (đồng bộ tự động từ boss_patterns.py: Hấp Lực Hạch 1050, Huyết Anh Nguyên Anh 1051, Ma Chu Noãn 1141...)
BOSS_SUMMON_KINDS = get_all_summon_kinds()
_BOSS_SUMMON_WORDS = (
    "hấp lực hạch",
    "huyết anh nguyên anh",
    "ma chu noãn",
    "huyết tiết",
    "trụ",
    "lư hương",
    "định phong ấn",
    "tịnh cốt đăng",
    "triệu hồi",
)

# Boss Uyên (loại khỏi bảng Lượt Boss)
UYEN_BOSS_TYPES = {1062, 1063, 1064}

# 6 bản đồ Thượng Giới (Nguyên Anh) — chỉ tự quét Thần Thức Tảo ở đây
THUONG_GIOI_MAP_IDS = {41, 42, 43, 44, 45, 46}
BOSS_COMBAT_PATTERNS = BOSS_PATTERNS


def is_real_boss_kind(kind: int, name: str = "") -> bool:
    """Phân biệt Boss thật với vật triệu hồi của Boss (1050, 1141...) & Boss triệu hồi bởi Linh Thú hoang (1400..1499, '· Triệu Hồi', <1M HP)."""
    if kind in BOSS_SUMMON_KINDS or (1400 <= kind <= 1499):
        return False
    low = (name or "").strip().lower()
    if low and any(w in low for w in _BOSS_SUMMON_WORDS):
        return False
    if kind in BOSS_ID_TO_INFO:
        return True
    return kind >= 900 and kind not in BOSS_SUMMON_KINDS

HERB_KIND_TO_NAME: Dict[int, str] = {}


def _clean_learned_map_name(raw_name: str) -> str:
    s = (raw_name or "").strip()
    low = s.lower()
    for pref in ("quanh ", "gần ", "tại ", "ở "):
        if low.startswith(pref):
            s = s[len(pref) :].strip()
            break
    return s


def _load_wiki_world_catalog() -> None:
    world_path = ASSETS_DIR / "wiki_world.json"
    if world_path.exists():
        try:
            data = json.loads(world_path.read_text(encoding="utf-8"))
            for m in data.get("maps", []):
                if "id" in m and "n" in m:
                    MAP_ID_TO_NAME[int(m["id"])] = str(m["n"])
            for h in data.get("herbs", []):
                if "kind" in h and "n" in h:
                    HERB_KIND_TO_NAME[int(h["kind"])] = str(h["n"])
            for b in data.get("bosses", []):
                bid = b.get("type")
                if bid is not None and "n" in b:
                    spots = b.get("spots") or []
                    first_map = int(spots[0].get("map", -1)) if (spots and isinstance(spots[0], dict)) else -1
                    BOSS_ID_TO_INFO[int(bid)] = {
                        "n": str(b["n"]),
                        "kind": str(b.get("kind", "Boss")),
                        "k": str(b.get("k", "Map")),
                        "echo": bool(b.get("echo")),
                        "rn": str(b.get("rn", "")),
                        "r": int(b.get("r", 0) or 0),
                        "reach": float(b.get("reach", 60.0) or 60.0),
                        "map_id": first_map,
                    }
        except Exception as _exc:
            log_suppressed('boss_catalog._load_wiki_world_catalog', _exc)

    if LEARNED_MAPS_FILE.exists():
        try:
            learned = json.loads(LEARNED_MAPS_FILE.read_text(encoding="utf-8"))
            if isinstance(learned, dict):
                for k, v in learned.items():
                    mid = int(k)
                    nm = _clean_learned_map_name(str(v))
                    if mid > 0 and nm and mid not in MAP_ID_TO_NAME:
                        MAP_ID_TO_NAME[mid] = nm
        except Exception as _exc:
            log_suppressed('boss_catalog._load_wiki_world_catalog', _exc)


def learn_map_name(map_id: int, raw_name: str) -> str:
    """Tự học & lưu vĩnh viễn tên Map mới từ gói 0x7b / 0x44 (chặn tuyệt đối chuỗi nhị phân/sự kiện bẩn)."""
    nm = _clean_learned_map_name(raw_name)
    if (
        map_id <= 0
        or not nm
        or len(nm) < 2
        or len(nm) > 48
        or any(ord(c) < 32 for c in nm)
        or any(ch in nm for ch in (";", "·", "|", "=", "%"))
    ):
        return MAP_ID_TO_NAME.get(map_id, f"Map #{map_id}")
    if MAP_ID_TO_NAME.get(map_id) == nm:
        return nm
    MAP_ID_TO_NAME[map_id] = nm
    try:
        LEARNED_MAPS_FILE.parent.mkdir(parents=True, exist_ok=True)
        existing: Dict[str, str] = {}
        if LEARNED_MAPS_FILE.exists():
            raw_obj = json.loads(LEARNED_MAPS_FILE.read_text(encoding="utf-8"))
            if isinstance(raw_obj, dict):
                existing = {str(k): str(v) for k, v in raw_obj.items()}
        existing[str(map_id)] = nm
        LEARNED_MAPS_FILE.write_text(json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as _exc:
        log_suppressed('boss_catalog.learn_map_name', _exc)
    return nm


_load_wiki_world_catalog()


def get_boss_info(boss_id: int) -> Dict[str, Any]:
    return BOSS_ID_TO_INFO.get(
        boss_id,
        {"n": f"Boss #{boss_id}", "kind": "Boss", "k": "Other", "echo": False, "rn": ""},
    )


def classify_boss_category(boss_id: int) -> Tuple[str, str, str]:
    """
    Phân loại chính xác Boss theo dữ liệu wiki_world.json -> (category_id, badge_label, badge_color).
    """
    info = get_boss_info(boss_id)
    k = str(info.get("k", "")).lower()
    kind = str(info.get("kind", "")).lower()
    name = str(info.get("n", "")).lower()

    if info.get("echo") or "tái hiện" in kind:
        return ("echo_boss", "Hư Ảnh", "#8957e5")
    if k == "world" or "thế giới" in kind:
        return ("world_boss", "Thế Giới", "#da3633")
    if "lang thang" in kind or "tinh long" in name or "chu mẫu" in name or "huyền quy" in name:
        return ("roaming_dragon", "Lang Thang", "#1f6feb")
    if k in ("mapevent", "tide") or "yêu vương" in name or "sự kiện" in kind:
        return ("yeu_vuong", "Sự Kiện / YV", "#9e6a03")
    if k == "khu":
        return ("other_boss", "Ma Vực / Khư", "#6e40c9")
    return ("map_boss", "Bản Đồ", "#238636")


def get_boss_icon_path(boss_id: int) -> Optional[Path]:
    p = BOSS_ICONS_DIR / f"{boss_id}.png"
    return p if p.exists() else None


def format_hp_short(hp: int) -> str:
    if hp >= 1_000_000:
        return f"{hp / 1_000_000:.2f}M"
    if hp >= 1_000:
        return f"{hp / 1_000:.1f}K"
    return str(hp)

# Danh sách các bản đồ săn chính có Boss (từ Bách khoa) để người dùng tick lọc
KNOWN_BOSS_MAPS: List[str] = [
    "Kinh Cức Lâm",
    "Vong Hồn Cổ Thành",
    "Liệt Dương Sa Mạc",
    "Thạch Xà Lĩnh",
    "Thiên Niên Cổ Lâm",
    "Vân Tiêu Phế Tông",
    "Hắc Vụ Trạch",
    "Lục Chướng Trạch",
    "Kim Sa Hạp Cốc",
    "Long Uyên Phong",
    "Lam Tinh Hạp",
    "Ngọc Liên Trạch",
    "U Minh Trạch",
    "Cửu U Chiểu",
    "Địa Hỏa Ma Uyên",
    "Hàn Băng Nguyên",
    "Vạn Khuẩn Linh Quật",
    "Phong Hồng Đạo",
    "Tử Trúc Lâm",
    "Phù Không",
    "Thần Hài Cốt Nguyên",
    "Quy Khư Hải Nhãn",
    "Vạn Yêu Linh Sơn",
    "Vọng Nguyệt Trúc Hồ",
]

# Tọa độ chuẩn hóa (mx, my) bên trong CHÍNH VÙNG ẢNH BẢN ĐỒ (đã cắt bỏ thanh tab/viền ngoài, tự khớp mọi tỷ lệ cửa sổ)
# Hiệu chuẩn thực tế trên ảnh 787x456 (vùng ảnh bản đồ x: 10..780, y: 20..452) và 808x884
WORLD_MAP_NORTH_ANCHORS: List[Tuple[float, float, str, str]] = [
    (0.326, 0.220, "Huyền Thiên Thành", "Thủ Thành / Boss Sự kiện"),
    (0.462, 0.185, "Bát Hoang Võ Đài", "Võ Đài Luận Kiếm"),
    (0.697, 0.250, "Thiên Môn", "Boss Thượng Giới"),
    (0.350, 0.363, "U Minh Trạch", "Boss Kim Đan (U Minh Trạch)"),
    (0.856, 0.393, "Địa Hỏa Ma Uyên", "Boss Kim Đan Viên mãn"),
    (0.500, 0.473, "Thiên Ma Cổ Điện", "Boss Ma Vực"),
    (0.754, 0.482, "Long Uyên Phong", "Long Uyên Hắc Long"),
    (0.345, 0.601, "Tiên Ma Chiến Trường", "Boss Tiên Ma"),
    (0.500, 0.601, "Huyết Trì Ma Lĩnh", "Boss Ma Lĩnh"),
    (0.591, 0.690, "Vạn Ma Thành", "Khu an toàn"),
    (0.750, 0.714, "Thanh Vân Thành", "Khu an toàn"),
    (0.822, 0.685, "Kính Hoa Khư", "Tiên Khư"),
    (0.500, 0.789, "Vạn Hồn Uyên", "Boss Vạn Hồn Uyên"),
    (0.473, 0.908, "Thực Cốt Lâm", "Boss Thực Cốt Lâm"),
    (0.655, 0.929, "Vạn Khuẩn Linh Quật", "Boss Vạn Khuẩn Linh Quật"),
    (0.773, 0.884, "Vân Tiêu Phế Tông", "Boss Vân Tiêu / Tàng Kinh Các"),
]

# Nửa Nam (vùng hiển thị mặc định / phía Nam — đã hiệu chuẩn chính xác 100% theo ảnh thực tế)
WORLD_MAP_SOUTH_ANCHORS: List[Tuple[float, float, str, str]] = [
    (0.470, 0.120, "Thực Cốt Lâm", "Boss Thực Cốt Lâm"),
    (0.780, 0.140, "Vân Tiêu Phế Tông", "Boss Vân Tiêu / Tàng Kinh Các"),
    (0.690, 0.190, "Vạn Khuẩn Linh Quật", "Boss Vạn Khuẩn Linh Quật"),
    (0.365, 0.270, "Huyết Sát Thôn", "Boss Huyết Sát Thôn"),
    (0.475, 0.270, "Huyết Vụ Quan", "Boss Huyết Vụ Quan"),
    (0.595, 0.270, "Thiên Niên Cổ Lâm", "Boss Trúc Cơ (Cổ Lâm)"),
    (0.785, 0.340, "Vong Hồn Cổ Thành", "Bạch Cốt Tướng Quân / Thanh Tiêu Tinh Long"),
    (0.720, 0.430, "Vọng Nguyệt Trúc Hồ", "Trúc Đảo Huyền Quy / Thôn Câu Niêm Vương"),
    (0.435, 0.515, "Cửu U Chiểu", "Cửu U Câu Hồn Sứ / Hộ Dược Yêu Vương"),
    (0.545, 0.550, "Lục Chướng Trạch", "Độc Thiềm Vương / Hắc Trạch Giao"),
    (0.655, 0.550, "Hắc Vụ Trạch", "Hắc Trạch Giao"),
    (0.775, 0.540, "Thanh Khê Thôn", "Khu an toàn"),
    (0.885, 0.530, "Kinh Cức Lâm", "Boss Kinh Cức Lâm"),
    (0.110, 0.690, "Hàn Băng Nguyên", "Boss Hàn Băng Nguyên"),
    (0.220, 0.690, "Tinh Vẫn Khư", "Boss Tinh Vẫn Khư"),
    (0.330, 0.690, "Cổ Thần Chiến Trường", "Boss Cổ Thần"),
    (0.435, 0.720, "Ngọc Liên Trạch", "Boss Ngọc Liên Trạch"),
    (0.595, 0.690, "Âm Thủy Động", "Boss Âm Thủy Động"),
    (0.785, 0.720, "Liệt Dương Sa Mạc", "Sơn Tiêu Vương / Kim Hoàn Xà Vương"),
    (0.200, 0.800, "Băng Phách Động", "Boss Băng Phách Động"),
    (0.110, 0.900, "Ngự Phong Tông", "Khu an toàn"),
    (0.225, 0.900, "Vân Hải Thạch Lâm", "Boss Vân Hải Thạch Lâm"),
    (0.330, 0.900, "Huyết Nguyệt Cốc", "Boss Huyết Nguyệt Cốc"),
    (0.435, 0.885, "Lam Tinh Hạp", "Huyền Tinh Chu Mẫu"),
    (0.795, 0.885, "Thạch Xà Lĩnh", "Thanh Tiêu Tinh Long / Boss Thạch Xà"),
    (0.110, 0.960, "Phong Hồng Đạo", "Boss Phong Hồng Đạo"),
    (0.250, 0.960, "Vấn Đạo Đài", "Khu an toàn"),
    (0.435, 0.960, "Lạc Hà Thôn", "Boss Lạc Hà Thôn"),
    (0.795, 0.960, "Kim Sa Hạp Cốc", "Kim Sa Thi Vương / Hoàng Sa Thi Tôn"),
    (0.110, 0.985, "Tử Trúc Lâm", "Boss Tử Trúc Lâm"),
    (0.435, 0.985, "Lạc Hà Khẩu", "Boss Lạc Hà Khẩu"),
    (0.910, 0.960, "Thiên Lao", "Thiên Lao"),
]


def match_world_map_anchor(mx: float, my: float, zone: str = "south") -> Tuple[str, str]:
    """Tìm bản đồ & Boss gần nhất theo tọa độ chuẩn hóa (mx, my) bên trong vùng ảnh bản đồ."""
    anchors = WORLD_MAP_NORTH_ANCHORS if zone == "north" else WORLD_MAP_SOUTH_ANCHORS
    best = None
    best_dist = 999.0
    for ax, ay, m_name, b_name in anchors:
        dist = ((mx - ax) ** 2 + (my - ay) ** 2) ** 0.5
        if dist < best_dist:
            best_dist = dist
            best = (m_name, b_name)
    if best is not None and best_dist <= 0.12:
        return best
    return (f"Vùng {zone} ({int(mx * 100)}%, {int(my * 100)}%)", "Boss Bản Đồ")

# Danh mục loại Boss để lọc báo động (khớp chính xác 100% với phân loại wiki_world.json)
BOSS_CATEGORIES: List[Tuple[str, str]] = [
    ("world_boss", "Boss Thế Giới (01:00..23:00 giờ lẻ trừ 05h/21h + Huyết Anh 12:30/19:45)"),
    ("echo_boss", "Hư Ảnh / Boss Tái Hiện"),
    ("yeu_vuong", "Boss Sự Kiện / Yêu Vương / Phệ Mạch (22:10)"),
    ("roaming_dragon", "Boss Lang Thang (Tinh Long · Chu Mẫu · Huyền Quy 11:40/15:40)"),
    ("map_boss", "Boss Bản Đồ cố định (00:00..22:00 mỗi giờ chẵn trừ 06:00)"),
    ("other_boss", "Boss Ma Vực / Tiên Khư / Khác"),
]


def get_fixed_boss_schedule(now: datetime | None = None) -> List[Dict]:
    """
    Trả về danh sách các mốc Boss cố định sắp tới trong 24h tới (theo giờ Việt Nam UTC+7),
    sắp xếp theo thời gian còn lại tăng dần.
    """
    if now is None:
        now = datetime.now(VN_TZ)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=VN_TZ)

    upcoming: List[Dict] = []
    for day_offset in (0, 1):
        day = now.date() + timedelta(days=day_offset)
        weekday = day.weekday()  # 0=T2 .. 6=CN

        entries: List[Tuple[str, str, str, str, str]] = []
        # (HH:MM, category, name, maps_desc, channel_note)
        # 1. Boss Thế Giới (Sơn Tiêu Vương & Long Uyên Hắc Long): mỗi giờ lẻ 01:00..23:00, TRỪ 05:00 và 21:00 (giờ bảo trì 06h/21h)
        for hm in ("01:00", "03:00", "07:00", "09:00", "11:00", "13:00", "15:00", "17:00", "19:00", "23:00"):
            entries.append((
                hm,
                "world_boss",
                "Boss Thế Giới (Sơn Tiêu Vương & Long Uyên Hắc Long)",
                "Liệt Dương Sa Mạc · Long Uyên Phong",
                "4 khu ngẫu nhiên (máy chủ rút khi mở)",
            ))

        # 2. Huyết Anh Lão Tổ (Thế Giới · Nguyên Anh): 12:30 và 19:45 mỗi ngày (dời từ 20:30 sang 19:45)
        for hm in ("12:30", "19:45"):
            entries.append((
                hm,
                "world_boss",
                "Huyết Anh Lão Tổ (Nguyên Anh)",
                "Thái Hư Tinh Hà",
                "4 khu ngẫu nhiên",
            ))

        # 3. Boss Bản Đồ cố định (16 con: 6 TC, 6 KĐ, 4 NA): mỗi giờ chẵn TRỪ 06:00
        for hm in ("00:00", "02:00", "04:00", "08:00", "10:00", "12:00", "14:00", "16:00", "18:00", "20:00", "22:00"):
            entries.append((
                hm,
                "map_boss",
                "Boss Bản Đồ (16 Boss: 6 TC · 6 KĐ · 4 NA)",
                "16 bản đồ toàn thế giới",
                "4 khu ngẫu nhiên",
            ))

        # 4. Thanh Tiêu Tinh Long (cố định 12:30, 18:00 + 2 lượt ngẫu nhiên báo qua 0x5a)
        for hm in ("12:30", "18:00"):
            entries.append((
                hm,
                "roaming_dragon",
                "Thanh Tiêu Tinh Long (Lang thang)",
                "Vong Hồn Cổ Thành / Liệt Dương Sa Mạc / Thạch Xà Lĩnh",
                "4 khu ngẫu nhiên",
            ))

        # 5. Huyền Tinh Chu Mẫu (T2–T6: 14:00, 17:00, 21:30 · T7–CN: 14:00, 16:30, 17:30 + 2 lượt ngẫu nhiên qua 0x5a)
        spider_times = ("14:00", "16:30", "17:30") if weekday >= 5 else ("14:00", "17:00", "21:30")
        for hm in spider_times:
            entries.append((
                hm,
                "roaming_dragon",
                "Huyền Tinh Chu Mẫu (Kim Đan)",
                "Lam Tinh Hạp",
                "4 khu ngẫu nhiên",
            ))

        # 6. Trúc Đảo Huyền Quy (Boss Hồ): 11:40 và 15:40 mỗi ngày
        for hm in ("11:40", "15:40"):
            entries.append((
                hm,
                "roaming_dragon",
                "Trúc Đảo Huyền Quy (Boss Hồ)",
                "Vọng Nguyệt Trúc Hồ",
                "Khu 1 + tối đa 4 khu có người",
            ))

        # 7. Phệ Mạch Tinh Hống (Kho Linh Thạch 22:00–22:30): trồi lên lúc 22:10 mỗi tối
        entries.append((
            "22:10",
            "yeu_vuong",
            "Phệ Mạch Tinh Hống (Kho Linh Thạch)",
            "Chướng Khí Khoáng Mạch",
            "Kho Linh Thạch (22:00–22:30)",
        ))

        for hm, cat, name, maps_desc, ch_note in entries:
            h, m = map(int, hm.split(":"))
            dt = datetime(day.year, day.month, day.day, h, m, 0, tzinfo=VN_TZ)
            delta_sec = int((dt - now).total_seconds())
            # Giữ các mốc đang diễn ra trong 20 phút gần nhất hoặc sắp tới trong 24h
            if -1200 <= delta_sec <= 86400:
                upcoming.append(
                    {
                        "id": f"{cat}_{day.isoformat()}_{hm}",
                        "time_str": hm,
                        "dt": dt,
                        "seconds_left": delta_sec,
                        "category": cat,
                        "name": name,
                        "maps": maps_desc,
                        "channels": ch_note,
                    }
                )

    upcoming.sort(key=lambda x: x["seconds_left"])
    return upcoming


def format_countdown(seconds: int) -> str:
    if seconds <= 0:
        mins_ago = abs(seconds) // 60
        return f"Đang ra ({mins_ago}p trước)" if mins_ago > 0 else "ĐANG RA!"
    hours, rem = divmod(seconds, 3600)
    mins, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}g{mins:02d}p"
    return f"{mins:02d}:{secs:02d}"
