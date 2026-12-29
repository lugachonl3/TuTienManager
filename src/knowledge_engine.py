from diag_logger import log_suppressed
import base64
import hashlib
import json
import os
import re
import struct
import time
import wave
import zlib
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from PySide6.QtCore import QThread, Signal

try:
    import UnityPy  # type: ignore
except Exception:
    UnityPy = None


# Ánh xạ ID dòng chỉ số trang bị (affix_id trong RECV 0x5e '..101:5:26+107:1:6') sang tên tiếng Việt.
# CHỈ gắn tên tiếng Việt cho các ID đã xác minh thực tế trên trang bị (tránh đoán sai tên dòng!).
# Các ID chưa xác minh sẽ hiển thị nguyên mã `#<id>` trong tab Tẩy để không bao giờ báo nhầm chỉ số.
DEFAULT_AFFIX_NAMES: Dict[int, str] = {
    101: "+Công",
    102: "+% Công",
    103: "+% ST hệ của chiêu",
    106: "+Sinh lực",
    107: "+% Sinh lực",
    113: "+% Chí mạng",
    118: "+% Kháng Ma Khí",
    119: "+% Kháng Âm Hồn",
    121: "+% Hút huyết",
    152: "+% ST hệ Hỏa",
}
# Siêu dữ liệu đầy đủ 64+ dòng Linh tính từ /wiki/data/gear2.json: aid -> {name, side, slots}
AFFIX_META: Dict[int, Dict[str, Any]] = {}


def find_cached_web_data(base_dir: Path) -> Optional[Tuple[Path, str]]:
    """
    Quét tìm file Web.data (UnityWebData1.0) mới nhất trong thư mục profiles/*/storage/Service Worker/CacheStorage/.
    Trả về (path, build_hash) hoặc None nếu chưa có cache.
    """
    profiles_dir = base_dir / "profiles"
    if not profiles_dir.is_dir():
        return None
    best: Optional[Tuple[float, Path, str]] = None
    for f in profiles_dir.rglob("*"):
        try:
            if not f.is_file() or f.stat().st_size < 10_000_000:
                continue
            with open(f, "rb") as fh:
                head = fh.read(4096)
            if b"UnityWebData1.0\x00" not in head:
                continue
            # Trích xuất build hash từ URL 'Build/<hash>/Web.data' nếu có, fallback theo size+mtime
            m = re.search(rb"Build/([0-9a-fA-F]{6,24})/Web\.data", head)
            st = f.stat()
            bhash = m.group(1).decode("ascii") if m else f"sz{st.st_size}_{int(st.st_mtime)}"
            if best is None or st.st_mtime > best[0]:
                best = (st.st_mtime, f, bhash)
        except Exception:
            continue
    return (best[1], best[2]) if best is not None else None


def _extract_subfile_from_webdata(webdata_path: Path, target_name: str) -> Optional[bytes]:
    raw = webdata_path.read_bytes()
    base = raw.find(b"UnityWebData1.0\x00")
    if base < 0:
        return None
    head_len = struct.unpack_from("<I", raw, base + 16)[0]
    off = 20
    while off < head_len:
        f_off, f_sz, n_len = struct.unpack_from("<III", raw, base + off)
        off += 12
        name = raw[base + off : base + off + n_len].decode("utf-8", errors="replace")
        off += n_len
        if name == target_name:
            return raw[base + f_off : base + f_off + f_sz]
    return None


def _is_vietnamese_json(text: str) -> bool:
    if not text or not text.lstrip().startswith("{"):
        return False
    head = text[:800]
    # Loại bỏ tiếng Thái & tiếng Trung (chỉ lấy gói bản địa hóa Tiếng Việt)
    if any("\u0e00" <= c <= "\u0e7f" for c in head):
        return False
    if any("\u4e00" <= c <= "\u9fff" for c in head):
        return False
    return any(ch in text for ch in ("ệ", "ư", "ơ", "đ", "Đ", "ậ", "ế", "ộ", "ả", "ứ"))


def extract_static_catalog_from_webdata(webdata_path: Path, build_hash: str) -> Dict[str, Any]:
    """
    Trích xuất ngoại tuyến (100% Read-Only) toàn bộ từ điển Tiếng Việt từ data.unity3d bên trong Web.data:
    - items: {id_str: name}
    - bosses: {id_str: name}
    - skills: {id_str: name}
    - uniques: {id_str: {name, red}} (đồ Truyền Kỳ / Thiên Tứ!)
    - maps: {id_str: name}
    - affix_templates: {key: template_vi}
    - craft_stones: {key: name}
    """
    catalog: Dict[str, Any] = {
        "build_hash": build_hash,
        "extracted_at": datetime.now().isoformat(timespec="seconds"),
        "source_file": webdata_path.name,
        "items": {},
        "bosses": {},
        "skills": {},
        "uniques": {},
        "maps": {},
        "affix_templates": {},
        "affix_names": {str(k): v for k, v in DEFAULT_AFFIX_NAMES.items()},
        "craft_stones": {},
        "stats": {},
    }
    if UnityPy is None:
        catalog["error"] = "UnityPy not installed"
        return catalog

    data_u3d = _extract_subfile_from_webdata(webdata_path, "data.unity3d")
    if not data_u3d:
        catalog["error"] = "data.unity3d not found inside Web.data"
        return catalog

    env = UnityPy.load(data_u3d)
    vi_asset_cnt = 0

    for obj in env.objects:
        if obj.type.name != "TextAsset":
            continue
        try:
            d = obj.read()
            nm = str(getattr(d, "m_Name", "") or "")
            sc = getattr(d, "m_Script", "") or ""
            if isinstance(sc, bytes):
                sc = sc.decode("utf-8", errors="ignore")
            if not _is_vietnamese_json(sc):
                continue
            j = json.loads(sc)
            if not isinstance(j, dict):
                continue
            vi_asset_cnt += 1

            if nm == "affix":
                for k, v in j.items():
                    if isinstance(v, str):
                        catalog["affix_templates"][k] = v

            if nm == "craft_item":
                for k, v in j.items():
                    if isinstance(v, str):
                        catalog["craft_stones"][k] = v

            for k, v in j.items():
                if not isinstance(v, str):
                    continue
                parts = k.split(".")
                # Dạng 1: <prefix>.<id>.name / .red
                if len(parts) == 3 and parts[1].isdigit():
                    pref, sid_s, field = parts
                    sid = int(sid_s)
                    if pref == "boss" and field == "name":
                        # ID < 5000 là thực thể Boss thật; ID >= 5000 (vd 5601..5609) là vật phẩm rơi từ Boss!
                        if sid < 5000:
                            catalog["bosses"][sid_s] = v
                        else:
                            catalog["items"][sid_s] = v
                    elif pref == "skill" and field == "name":
                        catalog["skills"][sid_s] = v
                    elif pref == "unique" and field in ("name", "red"):
                        u = catalog["uniques"].setdefault(sid_s, {})
                        u[field] = v
                    elif pref.startswith("map") and field == "name":
                        catalog["maps"][sid_s] = v
                    elif field == "name" and sid >= 1000:
                        catalog["items"][sid_s] = v
                # Dạng 2: <prefix>.name.<id> (vd: item_na_world.name.8260)
                elif len(parts) == 3 and parts[1] == "name" and parts[2].isdigit():
                    sid_s = parts[2]
                    if int(sid_s) >= 1000:
                        catalog["items"][sid_s] = v
                # Dạng 3: <prefix>.item.<id>.name (vd: ma_vuc_v2.item.8810.name)
                elif len(parts) == 4 and parts[3] == "name" and parts[2].isdigit():
                    sid_s = parts[2]
                    if int(sid_s) >= 1000:
                        catalog["items"][sid_s] = v
        except Exception:
            continue

    catalog["stats"] = {
        "vi_json_assets": vi_asset_cnt,
        "items": len(catalog["items"]),
        "bosses": len(catalog["bosses"]),
        "skills": len(catalog["skills"]),
        "uniques": len(catalog["uniques"]),
        "maps": len(catalog["maps"]),
        "affix_templates": len(catalog["affix_templates"]),
    }
    return catalog


def extract_static_maps_from_webdata(webdata_path: Path, build_hash: str) -> Dict[str, Any]:
    """
    Bước B (Static Map Collision Grid — 100% Read-Only):
    Giải mã toàn bộ file bản đồ 2D `res/maps/<map_id>/map` (định dạng nhị phân `KPM2`) bên trong `data.unity3d`:
    - Header: b'KPM2' (4B) + ver (u16) + width (u16) + height (u8) + 2B flags -> lưới tile w*h từ offset 11.
    - Mỗi ô 64x64px: 0 = đi được, != 0 (1=vật cản, 2=tường/vực/nước) = bị chặn.
    - Nén bitmask 1-bit/tile + zlib + base64 để NavGridManager nạp toàn bộ 95+ map trong <15ms!
    """
    out: Dict[str, Any] = {
        "build_hash": build_hash,
        "extracted_at": datetime.now().isoformat(timespec="seconds"),
        "map_count": 0,
        "maps": {},
    }
    if UnityPy is None:
        out["error"] = "UnityPy not installed"
        return out

    data_u3d = _extract_subfile_from_webdata(webdata_path, "data.unity3d")
    if not data_u3d:
        out["error"] = "data.unity3d not found inside Web.data"
        return out

    env = UnityPy.load(data_u3d)
    pid_to_mid: Dict[int, int] = {}
    for obj in env.objects:
        if obj.type.name == "ResourceManager":
            try:
                rm = obj.read()
                for key, pptr in getattr(rm, "m_Container", []):
                    m = re.match(r"^res/maps/(\d+)/map$", str(key))
                    if m:
                        pid_to_mid[int(pptr.path_id)] = int(m.group(1))
            except Exception:
                continue

    if not pid_to_mid:
        out["error"] = "No res/maps/<id>/map entries found in ResourceManager"
        return out

    maps_dict: Dict[str, dict] = {}
    for obj in env.objects:
        mid = pid_to_mid.get(int(obj.path_id))
        if mid is None or obj.type.name != "TextAsset":
            continue
        try:
            d = obj.read()
            sc = getattr(d, "m_Script", b"")
            if isinstance(sc, str):
                raw = sc.encode("utf-8", "surrogateescape")
            else:
                raw = bytes(sc)
            if len(raw) < 16 or raw[:4] != b"KPM2":
                continue
            _ver, w = struct.unpack_from("<HH", raw, 4)
            h = int(raw[8])
            if not (8 <= w <= 512 and 8 <= h <= 512):
                continue
            grid_sz = w * h
            if len(raw) < 11 + grid_sz:
                continue
            grid = raw[11 : 11 + grid_sz]
            bits = bytearray((grid_sz + 7) // 8)
            blk_cnt = 0
            for idx, val in enumerate(grid):
                # KPM2: 0 = mặt đất đi được, 1 = cầu/nước nông/trang trí ĐI ĐƯỢC, >= 2 = tường/vực/vật cản rắn!
                if val >= 2:
                    bits[idx >> 3] |= 1 << (idx & 7)
                    blk_cnt += 1
            z64 = base64.b64encode(zlib.compress(bytes(bits), level=6)).decode("ascii")
            maps_dict[str(mid)] = {
                "w": int(w),
                "h": int(h),
                "blocked_cnt": int(blk_cnt),
                "walls_z64": z64,
            }
        except Exception:
            continue

    out["maps"] = maps_dict
    out["map_count"] = len(maps_dict)
    return out


def load_static_maps(base_dir: Path) -> Dict[str, Any]:
    """Nạp static_maps.json đã giải mã sẵn từ KPM2 (<15ms)."""
    p = _knowledge_dir(base_dir) / "static_maps.json"
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def extract_dungeon_rooms_from_webdata(webdata_path: Path, build_hash: str) -> Dict[str, Any]:
    """
    Trích xuất danh sách phòng (room rectangles) từ toàn bộ file bản đồ Bí Cảnh `KPB1`/`KPB2`
    (`res/maps/<map_id>/map` với map_id >= 200) bên trong `data.unity3d`:
    - KPB1: header 10 byte + u16 n_rects (offset 10) + n_rects * 9B `(u8 kind, u16 tx, u16 ty, u16 tw, u16 th)`.
    - KPB2: header 11 byte + u16 n_rects (offset 11) + n_rects * 9B `(u8 kind, u16 tx, u16 ty, u16 tw, u16 th)`.
    Lưu tâm phòng (px = (tx + tw/2)*64) để máy trạng thái Bí Cảnh đi dọn từng phòng có thứ tự, không mù đường!
    """
    out: Dict[str, Any] = {
        "build_hash": build_hash,
        "extracted_at": datetime.now().isoformat(timespec="seconds"),
        "map_count": 0,
        "maps": {},
    }
    if UnityPy is None:
        out["error"] = "UnityPy not installed"
        return out
    data_u3d = _extract_subfile_from_webdata(webdata_path, "data.unity3d")
    if not data_u3d:
        out["error"] = "data.unity3d not found inside Web.data"
        return out

    env = UnityPy.load(data_u3d)
    pid_to_mid: Dict[int, int] = {}
    for obj in env.objects:
        if obj.type.name == "ResourceManager":
            try:
                rm = obj.read()
                for key, pptr in getattr(rm, "m_Container", []):
                    m = re.match(r"^res/maps/(\d+)/map$", str(key))
                    if m and int(m.group(1)) >= 200:
                        pid_to_mid[int(pptr.path_id)] = int(m.group(1))
            except Exception:
                continue

    maps_dict: Dict[str, dict] = {}
    for obj in env.objects:
        mid = pid_to_mid.get(int(obj.path_id))
        if mid is None or obj.type.name != "TextAsset":
            continue
        try:
            d = obj.read()
            sc = getattr(d, "m_Script", b"")
            raw = sc.encode("utf-8", "surrogateescape") if isinstance(sc, str) else bytes(sc)
            if len(raw) < 24 or raw[:4] not in (b"KPB1", b"KPB2"):
                continue
            hdr_off = 10 if raw[:4] == b"KPB1" else 11
            n_rects = struct.unpack_from("<H", raw, hdr_off)[0]
            start_off = hdr_off + 2
            if not (1 <= n_rects <= 500) or start_off + n_rects * 9 > len(raw):
                continue
            rooms: List[dict] = []
            max_tx, max_ty = 0, 0
            for i in range(n_rects):
                rt, tx, ty, tw, th = struct.unpack_from("<BHHHH", raw, start_off + i * 9)
                if tw < 4 or th < 4 or tx > 1000 or ty > 1000:
                    continue
                max_tx = max(max_tx, tx + tw)
                max_ty = max(max_ty, ty + th)
                rooms.append(
                    {
                        "t": int(rt),
                        "x": int(tx),
                        "y": int(ty),
                        "w": int(tw),
                        "h": int(th),
                        "cx": int((tx + tw * 0.5) * 64),
                        "cy": int((ty + th * 0.5) * 64),
                    }
                )
            if rooms:
                maps_dict[str(mid)] = {
                    "format": raw[:4].decode("ascii"),
                    "w": int(max_tx),
                    "h": int(max_ty),
                    "rooms": rooms,
                }
        except Exception:
            continue

    out["maps"] = maps_dict
    out["map_count"] = len(maps_dict)
    return out


def load_dungeon_rooms(base_dir: Path) -> Dict[str, Any]:
    """Nạp dungeon_rooms.json đã giải mã từ KPB1/KPB2 (<10ms)."""
    p = _knowledge_dir(base_dir) / "dungeon_rooms.json"
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


_META_SYMBOL_RE = re.compile(
    rb"\b([A-Za-z][A-Za-z0-9_]{3,60}(?:Boss|Affix|Rift|Beast|Talisman|Alchemy|Reforge|Craft|Skill|Telegraph|AoE|Dungeon|MiniGame|Event|Market|Stall|Tide|Cloud|Stele|Bia|Uyen|LinhThu|ThienTu|Channel|Portal|Capture|Roar|Mechanic)[A-Za-z0-9_]{0,30})\b"
)


def extract_metadata_symbols_from_webdata(webdata_path: Path, build_hash: str) -> Dict[str, Any]:
    """
    Bước C — Protocol Co-Evolution (100% Read-Only):
    Quét chuỗi định danh C# từ `Il2CppData/Metadata/global-metadata.dat` trong `Web.data`
    để tự phát hiện tính năng/sự kiện/cơ chế mới ngay khi game cập nhật build mới.
    """
    out: Dict[str, Any] = {
        "build_hash": build_hash,
        "extracted_at": datetime.now().isoformat(timespec="seconds"),
        "symbol_count": 0,
        "symbols": [],
    }
    meta_bytes = _extract_subfile_from_webdata(webdata_path, "Il2CppData/Metadata/global-metadata.dat")
    if not meta_bytes:
        out["error"] = "global-metadata.dat not found inside Web.data"
        return out
    seen: Set[str] = set()
    for m in _META_SYMBOL_RE.finditer(meta_bytes):
        try:
            s = m.group(1).decode("ascii")
        except Exception:
            continue
        if len(s) >= 5:
            seen.add(s)
    syms = sorted(seen)
    out["symbols"] = syms
    out["symbol_count"] = len(syms)
    return out


def load_metadata_symbols(base_dir: Path) -> Dict[str, Any]:
    p = _knowledge_dir(base_dir) / "metadata_symbols.json"
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def extract_worldmap_layouts_from_webdata(webdata_path: Path, build_hash: str) -> Dict[str, Any]:
    """Trích xuất 4 bản đồ bố cục World Map (Hạ Giới, Nguyên Anh/Thượng Giới, Thần Giới, Lights) từ data.unity3d."""
    out: Dict[str, Any] = {
        "build_hash": build_hash,
        "extracted_at": datetime.now().isoformat(timespec="seconds"),
        "layouts": {},
    }
    if UnityPy is None:
        out["error"] = "UnityPy not installed"
        return out
    data_u3d = _extract_subfile_from_webdata(webdata_path, "data.unity3d")
    if not data_u3d:
        out["error"] = "data.unity3d not found"
        return out
    env = UnityPy.load(data_u3d)
    pid_to_path: Dict[int, str] = {}
    for obj in env.objects:
        if obj.type.name == "ResourceManager":
            try:
                for k, pptr in obj.read().m_Container:
                    ks = str(k)
                    if ks.startswith("ui/worldmap/"):
                        pid_to_path[int(pptr.path_id)] = ks
            except Exception:
                continue
    for obj in env.objects:
        cpath = pid_to_path.get(int(obj.path_id))
        if not cpath or obj.type.name != "TextAsset":
            continue
        try:
            sc = getattr(obj.read(), "m_Script", "") or ""
            if isinstance(sc, bytes):
                sc = sc.decode("utf-8", errors="ignore")
            if sc.lstrip().startswith("{"):
                out["layouts"][cpath] = json.loads(sc)
        except Exception:
            continue
    return out


def extract_missing_boss_icons_from_webdata(
    webdata_path: Path, icons_dir: Path, boss_ids: Optional[Set[int]] = None
) -> List[int]:
    """Tự trích xuất ảnh PNG gốc của các Boss còn thiếu trong assets/boss_icons/<boss_id>.png từ data.unity3d."""
    if UnityPy is None:
        return []
    data_u3d = _extract_subfile_from_webdata(webdata_path, "data.unity3d")
    if not data_u3d:
        return []
    icons_dir.mkdir(parents=True, exist_ok=True)
    env = UnityPy.load(data_u3d)
    # Ưu tiên lấy frame tĩnh đầu tiên (vd res/monsters/<id>/idle_0 hoặc file PNG nhỏ nhất >= 500B trong res/monsters/<id>/)
    candidates: Dict[int, List[Tuple[int, str, int]]] = {}
    for obj in env.objects:
        if obj.type.name == "ResourceManager":
            try:
                for k, pptr in obj.read().m_Container:
                    m = re.match(r"^res/monsters/(\d+)/(.+)$", str(k))
                    if not m:
                        continue
                    mid = int(m.group(1))
                    if boss_ids is not None and mid not in boss_ids:
                        continue
                    if (icons_dir / f"{mid}.png").is_file():
                        continue
                    sub = m.group(2).lower()
                    prio = 0 if ("idle" in sub or "icon" in sub or "stand" in sub) else 1
                    candidates.setdefault(mid, []).append((prio, sub, int(pptr.path_id)))
            except Exception:
                continue
    if not candidates:
        return []
    pid_to_mid: Dict[int, int] = {}
    for mid, lst in candidates.items():
        lst.sort(key=lambda t: (t[0], t[1]))
        pid_to_mid[lst[0][2]] = mid
    extracted: List[int] = []
    for obj in env.objects:
        mid = pid_to_mid.get(int(obj.path_id))
        if mid is None or obj.type.name != "TextAsset":
            continue
        try:
            sc = getattr(obj.read(), "m_Script", b"")
            b = sc.encode("utf-8", "surrogateescape") if isinstance(sc, str) else bytes(sc)
            if b.startswith(b"\x89PNG"):
                (icons_dir / f"{mid}.png").write_bytes(b)
                extracted.append(mid)
        except Exception:
            continue
    return sorted(extracted)


def extract_game_audio_from_webdata(webdata_path: Path, sounds_dir: Path) -> List[str]:
    """
    Trích xuất 4 âm thanh gốc (drop_treasure, thuong_roar, thuong_recall, thuong_roar_seal) từ resources.resource
    và giải mã sang PCM WAV 44.1kHz stereo vào assets/sounds/game_<name>.wav bằng PySide6 QAudioDecoder.
    """
    if UnityPy is None:
        return []
    data_u3d = _extract_subfile_from_webdata(webdata_path, "data.unity3d")
    res_bytes = _extract_subfile_from_webdata(webdata_path, "resources.resource")
    if not data_u3d or not res_bytes:
        return []
    sounds_dir.mkdir(parents=True, exist_ok=True)
    env = UnityPy.load(data_u3d)
    clips: List[Tuple[str, bytes]] = []
    for obj in env.objects:
        if obj.type.name != "AudioClip":
            continue
        try:
            d = obj.read()
            nm = re.sub(r"[^a-zA-Z0-9_]", "_", str(getattr(d, "m_Name", "") or "")).lower()
            r = getattr(d, "m_Resource", None)
            if not nm or r is None:
                continue
            out_wav = sounds_dir / f"game_{nm}.wav"
            if out_wav.is_file() and out_wav.stat().st_size > 1000:
                continue
            off_r = int(getattr(r, "m_Offset", 0) or 0)
            sz_r = int(getattr(r, "m_Size", 0) or 0)
            if sz_r > 0 and off_r + sz_r <= len(res_bytes):
                clips.append((nm, res_bytes[off_r : off_r + sz_r]))
        except Exception:
            continue
    if not clips:
        return []
    try:
        from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer, QUrl
        from PySide6.QtMultimedia import QAudioDecoder, QAudioFormat
    except Exception:
        return []
    app = QCoreApplication.instance()
    if app is None:
        return []
    written: List[str] = []
    for nm, m4a_data in clips:
        tmp_m4a = sounds_dir / f"_tmp_{nm}.m4a"
        out_wav = sounds_dir / f"game_{nm}.wav"
        try:
            tmp_m4a.write_bytes(m4a_data)
            dec = QAudioDecoder()
            fmt = QAudioFormat()
            fmt.setSampleRate(44100)
            fmt.setChannelCount(2)
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            dec.setAudioFormat(fmt)
            dec.setSource(QUrl.fromLocalFile(str(tmp_m4a.resolve())))
            chunks: List[bytes] = []
            loop = QEventLoop()

            def _on_ready(d_obj=dec, buf_list=chunks) -> None:
                b_obj = d_obj.read()
                buf_list.append(bytes(b_obj.constData()))

            dec.bufferReady.connect(_on_ready)
            dec.finished.connect(loop.quit)
            dec.error.connect(lambda _e, lp=loop: lp.quit())
            QTimer.singleShot(5000, loop.quit)
            dec.start()
            loop.exec()
            dec.stop()
            dec.setSource(QUrl())
            pcm = b"".join(chunks)
            if len(pcm) >= 4096:
                with wave.open(str(out_wav), "wb") as wf:
                    wf.setnchannels(2)
                    wf.setsampwidth(2)
                    wf.setframerate(44100)
                    wf.writeframes(pcm)
                written.append(out_wav.name)
        except Exception as _exc:
            log_suppressed('knowledge_engine.extract_game_audio_from_webdata', _exc)
        finally:
            try:
                tmp_m4a.unlink(missing_ok=True)
            except Exception as _exc:
                log_suppressed('knowledge_engine.extract_game_audio_from_webdata', _exc)
    return written


class TelegraphKnowledgeBase:
    """
    Bước C — Kho Tự Học Chiêu Thức & Telegraph Boss (Tier-3 Self-Learning):
    Tự động ghi nhận mọi mẫu vùng chiêu RECV 0x59 (style, flag_safe, bán kính, thời gian nổ)
    và cơ chế đặc biệt theo từng tên Boss ra `memory/knowledge/learned_telegraphs.json` (lưu gộp mỗi 45s).
    """

    def __init__(self, base_dir: Path) -> None:
        self._path = _knowledge_dir(base_dir) / "learned_telegraphs.json"
        self._data: Dict[str, dict] = {}
        self._dirty: bool = False
        self._last_save_ts: float = time.monotonic()
        self._load()

    def _load(self) -> None:
        try:
            if self._path.is_file():
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._data = raw
        except Exception:
            self._data = {}

    def record_boss_zones(self, boss_name: str, zones: List[dict]) -> None:
        bname = (boss_name or "").strip()
        if not bname or not zones:
            return
        now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec = self._data.setdefault(bname, {"zones": {}, "mechs": {}, "last_seen": now_s})
        zmap = rec.setdefault("zones", {})
        changed = False
        for z in zones:
            st = int(z.get("style", 0) or 0)
            fs = int(z.get("flag_safe", 0) or 0)
            r1 = int(round(float(z.get("r1", 0.0) or 0.0) / 10.0) * 10)
            dur = round(float(z.get("dur", 0.0) or 0.0), 1)
            if r1 <= 0 and dur <= 0.0:
                continue
            sig = f"s{st}_f{fs}_r{r1}_d{dur}"
            entry = zmap.get(sig)
            if entry is None:
                zmap[sig] = {"style": st, "flag_safe": fs, "r1": r1, "dur": dur, "count": 1, "last_seen": now_s}
            else:
                entry["count"] = int(entry.get("count", 0)) + 1
                entry["last_seen"] = now_s
            changed = True
        if changed:
            rec["last_seen"] = now_s
            self._dirty = True
            self.save(force=False)

    def record_boss_mech(self, boss_name: str, mech_id: int, skill_name: str = "", hint: str = "") -> None:
        bname = (boss_name or "").strip()
        if not bname or mech_id <= 0:
            return
        now_s = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        rec = self._data.setdefault(bname, {"zones": {}, "mechs": {}, "last_seen": now_s})
        mmap = rec.setdefault("mechs", {})
        mk = str(int(mech_id))
        entry = mmap.get(mk)
        if entry is None:
            mmap[mk] = {
                "mech_id": int(mech_id),
                "skill": str(skill_name or "")[:80],
                "hint": str(hint or "")[:160],
                "count": 1,
                "last_seen": now_s,
            }
        else:
            entry["count"] = int(entry.get("count", 0)) + 1
            entry["last_seen"] = now_s
            if skill_name and not entry.get("skill"):
                entry["skill"] = str(skill_name)[:80]
            if hint and not entry.get("hint"):
                entry["hint"] = str(hint)[:160]
        rec["last_seen"] = now_s
        self._dirty = True
        self.save(force=False)

    def save(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and (not self._dirty or (now - self._last_save_ts) < 45.0):
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(str(tmp), str(self._path))
            self._dirty = False
            self._last_save_ts = now
        except Exception as _exc:
            log_suppressed('knowledge_engine.save', _exc)

    def get_summary(self) -> Dict[str, Any]:
        z_cnt = sum(len((v.get("zones") or {})) for v in self._data.values() if isinstance(v, dict))
        m_cnt = sum(len((v.get("mechs") or {})) for v in self._data.values() if isinstance(v, dict))
        return {
            "bosses_tracked": len(self._data),
            "zone_patterns": z_cnt,
            "mech_patterns": m_cnt,
        }


_TELEGRAPH_KB_INST: Optional[TelegraphKnowledgeBase] = None


def get_telegraph_kb(base_dir: Path) -> TelegraphKnowledgeBase:
    global _TELEGRAPH_KB_INST
    if _TELEGRAPH_KB_INST is None:
        _TELEGRAPH_KB_INST = TelegraphKnowledgeBase(base_dir)
    return _TELEGRAPH_KB_INST


def compute_craft_empirical_stats(base_dir: Path) -> Dict[str, Any]:
    """
    Bước C — Thống kê xác suất Tẩy Luyện thực nghiệm từ `memory/logs/craft_*.jsonl`:
    Đếm tổng số lượt tẩy, phân bố Cấp 1..5 và top dòng chỉ số xuất hiện nhiều nhất.
    """
    log_dir = Path(base_dir) / "memory" / "logs"
    files = sorted(log_dir.glob("craft_*.jsonl")) if log_dir.is_dir() else []
    total_rolls = 0
    tier_counts: Dict[str, int] = {str(i): 0 for i in range(1, 6)}
    affix_counts: Dict[int, int] = {}
    for fp in files[-14:]:
        try:
            for line in fp.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                if rec.get("event") != "result":
                    continue
                total_rolls += 1
                for af in rec.get("affixes") or []:
                    if not isinstance(af, dict):
                        continue
                    aid = int(af.get("id", 0) or 0)
                    tier = int(af.get("tier", 0) or 0)
                    if 1 <= tier <= 5:
                        tier_counts[str(tier)] += 1
                    if aid > 0:
                        affix_counts[aid] = affix_counts.get(aid, 0) + 1
        except Exception:
            continue
    top_affixes = [
        {"id": aid, "name": DEFAULT_AFFIX_NAMES.get(aid, f"#{aid}"), "count": cnt}
        for aid, cnt in sorted(affix_counts.items(), key=lambda kv: kv[1], reverse=True)[:8]
    ]
    return {
        "log_files": len(files),
        "total_rolls": total_rolls,
        "tier_counts": tier_counts,
        "top_affixes": top_affixes,
    }


def get_knowledge_overview(base_dir: Path) -> Dict[str, Any]:
    """Tổng hợp nhanh toàn bộ Kho Tri Thức (Bước A + B + C) cho tab 🔍 WS -> 🧠 Trạng thái."""
    cat = load_static_catalog(base_dir)
    smaps = load_static_maps(base_dir)
    msyms = load_metadata_symbols(base_dir)
    tkb = get_telegraph_kb(base_dir)
    cstats = compute_craft_empirical_stats(base_dir)
    return {
        "build_hash": cat.get("build_hash") or smaps.get("build_hash") or "",
        "catalog_stats": cat.get("stats") or {},
        "static_maps_kpm2": int(smaps.get("map_count", 0) or 0),
        "metadata_symbols": int(msyms.get("symbol_count", 0) or 0),
        "learned_telegraphs": tkb.get_summary(),
        "craft_empirical": cstats,
    }


class KnowledgeSyncWorker(QThread):
    """Luồng nền QThread tự trích xuất Web.data khi phát hiện build_hash mới (0% lag UI)."""

    sync_finished = Signal(dict, dict)  # (catalog, diff_summary)

    def __init__(self, base_dir: Path, parent=None) -> None:
        super().__init__(parent)
        self._base_dir = Path(base_dir)

    def run(self) -> None:
        try:
            # Đồng bộ song song bộ dữ liệu chính chủ /wiki/data/*.json (100% tên 64 dòng, map doors, skills...)
            try:
                sync_official_wiki_data(self._base_dir, force=False)
            except Exception as _exc:
                log_suppressed('knowledge_engine.run', _exc)
            res = sync_knowledge_base(self._base_dir)
            if res is not None:
                self.sync_finished.emit(res[0], res[1])
        except Exception as _exc:
            log_suppressed('knowledge_engine.run', _exc)


def _knowledge_dir(base_dir: Path) -> Path:
    d = Path(base_dir) / "memory" / "knowledge"
    d.mkdir(parents=True, exist_ok=True)
    return d


def load_static_catalog(base_dir: Path) -> Dict[str, Any]:
    """Nạp tức thì static_catalog.json (<20ms) khi khởi động tool."""
    p = _knowledge_dir(base_dir) / "static_catalog.json"
    if not p.is_file():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def sync_knowledge_base(base_dir: Path, force: bool = False) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
    """
    Kiểm tra build_hash của Web.data trong cache trình duyệt:
    - Nếu không đổi (và không force): trả về ngay (catalog_cũ, {"changed": False}).
    - Nếu phát hiện build mới: bóc data.unity3d, so sánh Diff với bản cũ, lưu static_catalog.json & build_history.json!
    """
    found = find_cached_web_data(base_dir)
    if found is None:
        return None
    wpath, bhash = found
    kdir = _knowledge_dir(base_dir)
    cat_path = kdir / "static_catalog.json"
    hist_path = kdir / "build_history.json"

    old_cat = load_static_catalog(base_dir)
    old_maps = load_static_maps(base_dir)
    old_dg_rooms = load_dungeon_rooms(base_dir)
    old_meta = load_metadata_symbols(base_dir)
    wm_path = kdir / "worldmap_layouts.json"
    cat_fresh = bool((not force) and old_cat and old_cat.get("build_hash") == bhash and old_cat.get("items"))
    maps_fresh = bool((not force) and old_maps and old_maps.get("build_hash") == bhash and old_maps.get("maps"))
    dg_rooms_fresh = bool((not force) and old_dg_rooms and old_dg_rooms.get("build_hash") == bhash and old_dg_rooms.get("maps"))
    meta_fresh = bool((not force) and old_meta and old_meta.get("build_hash") == bhash and old_meta.get("symbols"))
    wm_fresh = bool((not force) and wm_path.is_file())
    if cat_fresh and maps_fresh and dg_rooms_fresh and meta_fresh and wm_fresh:
        return old_cat, {"changed": False, "build_hash": bhash}

    new_cat = old_cat if cat_fresh else extract_static_catalog_from_webdata(wpath, bhash)
    if new_cat.get("error"):
        return old_cat or new_cat, {"changed": False, "error": new_cat["error"]}

    if not wm_fresh:
        wm_data = extract_worldmap_layouts_from_webdata(wpath, bhash)
        if not wm_data.get("error") and wm_data.get("layouts"):
            wm_path.write_text(json.dumps(wm_data, ensure_ascii=False, indent=2), encoding="utf-8")

    if not dg_rooms_fresh:
        dgr = extract_dungeon_rooms_from_webdata(wpath, bhash)
        if not dgr.get("error") and dgr.get("maps"):
            (kdir / "dungeon_rooms.json").write_text(
                json.dumps(dgr, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
            )

    # Tự bổ sung icon Boss còn thiếu vào assets/boss_icons/
    boss_id_set = {int(k) for k in (new_cat.get("bosses") or {}).keys() if str(k).isdigit()}
    added_icons = extract_missing_boss_icons_from_webdata(wpath, Path(base_dir) / "assets" / "boss_icons", boss_id_set)

    maps_extracted = int(old_maps.get("map_count", 0) or 0)
    if not maps_fresh:
        smaps = extract_static_maps_from_webdata(wpath, bhash)
        if not smaps.get("error") and smaps.get("maps"):
            (kdir / "static_maps.json").write_text(
                json.dumps(smaps, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
            )
            maps_extracted = int(smaps.get("map_count", 0) or 0)

    old_sym_set = set(old_meta.get("symbols") or [])
    new_sym_set = old_sym_set
    symbols_extracted = len(old_sym_set)
    if not meta_fresh:
        msyms = extract_metadata_symbols_from_webdata(wpath, bhash)
        if not msyms.get("error") and msyms.get("symbols"):
            (kdir / "metadata_symbols.json").write_text(
                json.dumps(msyms, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
            )
            new_sym_set = set(msyms["symbols"])
            symbols_extracted = len(new_sym_set)

    added_syms = sorted(new_sym_set - old_sym_set) if old_sym_set else []
    removed_syms = sorted(old_sym_set - new_sym_set) if old_sym_set else []

    # Tính Diff giữa bản cũ và bản mới (tự phát hiện game vừa cập nhật thêm gì!)
    diff: Dict[str, Any] = {
        "changed": True,
        "prev_hash": old_cat.get("build_hash", ""),
        "build_hash": bhash,
        "at": new_cat.get("extracted_at", datetime.now().isoformat(timespec="seconds")),
        "added_items": len(set(new_cat["items"].keys()) - set((old_cat.get("items") or {}).keys())),
        "added_bosses": len(set(new_cat["bosses"].keys()) - set((old_cat.get("bosses") or {}).keys())),
        "added_uniques": len(set(new_cat["uniques"].keys()) - set((old_cat.get("uniques") or {}).keys())),
        "added_skills": len(set(new_cat["skills"].keys()) - set((old_cat.get("skills") or {}).keys())),
        "maps_extracted": maps_extracted,
        "symbols_extracted": symbols_extracted,
        "added_symbols_count": len(added_syms),
        "added_symbols_sample": added_syms[:20],
        "removed_symbols_count": len(removed_syms),
        "stats": new_cat["stats"],
    }

    if not cat_fresh:
        cat_path.write_text(json.dumps(new_cat, ensure_ascii=False, indent=2), encoding="utf-8")

    history: List[dict] = []
    if hist_path.is_file():
        try:
            old_h = json.loads(hist_path.read_text(encoding="utf-8"))
            if isinstance(old_h, list):
                history = old_h
        except Exception:
            history = []
    history.append(diff)
    hist_path.write_text(json.dumps(history[-30:], ensure_ascii=False, indent=2), encoding="utf-8")
    return new_cat, diff


# =============================================================================
# ĐỒNG BỘ KHO TRI THỨC CHÍNH CHỦ TỪ /wiki/data/*.json (gear2, world, combat, events)
# =============================================================================
_WIKI_CACHE_MEM: Optional[Dict[str, Any]] = None


def _clean_affix_display_name(raw_name: str) -> str:
    """Rút gọn chuỗi tên dòng từ gear2.json (vd '+…% sát thương hệ của chiêu' -> '+% sát thương hệ của chiêu')."""
    s = str(raw_name or "").replace("…", "").replace("...", "").strip()
    s = re.sub(r"\s+", " ", s)
    return s


def _apply_wiki_affixes_to_globals(wiki_data: Dict[str, Any]) -> None:
    """Nạp toàn bộ 64+ dòng Linh Tính từ wiki_official.json vào DEFAULT_AFFIX_NAMES & AFFIX_META."""
    affs = wiki_data.get("affixes") or {}
    if not isinstance(affs, dict):
        return
    for k, meta in affs.items():
        try:
            aid = int(k)
        except Exception:
            continue
        if isinstance(meta, dict):
            nm = _clean_affix_display_name(str(meta.get("name") or ""))
            if nm:
                DEFAULT_AFFIX_NAMES[aid] = nm
                AFFIX_META[aid] = {
                    "id": aid,
                    "name": nm,
                    "side": str(meta.get("side") or ""),
                    "slots": list(meta.get("slots") or []),
                }


def load_official_wiki_data(base_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Nạp tức thì memory/knowledge/wiki_official.json (<10ms) và cập nhật DEFAULT_AFFIX_NAMES / AFFIX_META."""
    global _WIKI_CACHE_MEM
    if _WIKI_CACHE_MEM is not None:
        return _WIKI_CACHE_MEM
    if base_dir is None:
        base_dir = Path(__file__).resolve().parent.parent
    p = _knowledge_dir(base_dir) / "wiki_official.json"
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            _WIKI_CACHE_MEM = data
            _apply_wiki_affixes_to_globals(data)
            return data
    except Exception as _exc:
        log_suppressed('knowledge_engine.load_official_wiki_data', _exc)
    return {}


def sync_official_wiki_data(base_dir: Path, force: bool = False) -> Dict[str, Any]:
    """
    Tải & chuẩn hóa bộ dữ liệu chính chủ từ https://bathoangluc.online/wiki/data/{gear2,world,combat}.json
    lưu vào memory/knowledge/wiki_official.json (TTL 6 giờ trừ khi force=True).
    """
    global _WIKI_CACHE_MEM
    import urllib.request

    kdir = _knowledge_dir(base_dir)
    out_path = kdir / "wiki_official.json"
    if not force and out_path.is_file():
        try:
            age_sec = datetime.now().timestamp() - out_path.stat().st_mtime
            if age_sec < 6 * 3600:
                return load_official_wiki_data(base_dir)
        except Exception as _exc:
            log_suppressed('knowledge_engine.sync_official_wiki_data', _exc)

    def _fetch_json(name: str) -> dict:
        url = f"https://bathoangluc.online/wiki/data/{name}.json"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=12) as resp:
            return json.loads(resp.read().decode("utf-8", errors="ignore"))

    gear2 = _fetch_json("gear2")
    world = _fetch_json("world")
    combat = _fetch_json("combat")

    affixes: Dict[str, dict] = {}
    for ln in gear2.get("lines") or []:
        if not isinstance(ln, dict) or "id" not in ln:
            continue
        aid = int(ln["id"])
        affixes[str(aid)] = {
            "id": aid,
            "name": _clean_affix_display_name(str(ln.get("n") or "")),
            "side": str(ln.get("side") or ""),
            "slots": list(ln.get("slots") or []),
        }

    uniques: Dict[str, dict] = {}
    for uq in gear2.get("uniques") or []:
        if not isinstance(uq, dict) or "id" not in uq:
            continue
        uid = int(uq["id"])
        uniques[str(uid)] = {
            "id": uid,
            "name": str(uq.get("n") or ""),
            "grade": str(uq.get("g") or ""),
            "gem": bool(uq.get("gem", False)),
            "desc": str(uq.get("red") or ""),
        }

    maps_out: Dict[str, dict] = {}
    for mp in world.get("maps") or []:
        if not isinstance(mp, dict) or "id" not in mp:
            continue
        mid = int(mp["id"])
        tele_raw = mp.get("tele")
        tele_xy = (
            [int(tele_raw["x"]) * 64 + 32, int(tele_raw["y"]) * 64 + 32]
            if isinstance(tele_raw, dict) and "x" in tele_raw and "y" in tele_raw
            else None
        )
        doors_out = []
        for dr in mp.get("doors") or []:
            if isinstance(dr, dict) and "x" in dr and "y" in dr and "to" in dr:
                doors_out.append(
                    {
                        "tx": int(dr["x"]),
                        "ty": int(dr["y"]),
                        "x": int(dr["x"]) * 64 + 32,
                        "y": int(dr["y"]) * 64 + 32,
                        "to": int(dr["to"]),
                    }
                )
        maps_out[str(mid)] = {
            "id": mid,
            "name": str(mp.get("n") or ""),
            "w": int(mp.get("w") or 0),
            "h": int(mp.get("h") or 0),
            "has_tele": tele_xy is not None,
            "tele_xy": tele_xy,
            "exits": [int(x) for x in (mp.get("exits") or [])],
            "doors": doors_out,
        }

    skills_out: Dict[str, dict] = {}
    for sk in combat.get("skills") or []:
        if not isinstance(sk, dict) or "id" not in sk:
            continue
        sid = int(sk["id"])
        skills_out[str(sid)] = {
            "id": sid,
            "name": str(sk.get("n") or ""),
            "kind": str(sk.get("k") or ""),
            "elem": str(sk.get("e") or ""),
            "cd": float(sk.get("cd") or 0.0),
        }

    payload = {
        "synced_at": datetime.now().isoformat(timespec="seconds"),
        "counts": {
            "affixes": len(affixes),
            "uniques": len(uniques),
            "maps": len(maps_out),
            "skills": len(skills_out),
        },
        "affixes": affixes,
        "uniques": uniques,
        "maps": maps_out,
        "skills": skills_out,
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    _WIKI_CACHE_MEM = payload
    _apply_wiki_affixes_to_globals(payload)
    return payload


def get_wiki_map_doors(map_id: int, base_dir: Optional[Path] = None) -> List[dict]:
    """Trả danh sách cửa cổng chuyển map chính chủ [{tx, ty, x, y, to}] của map_id từ wiki_official.json."""
    wd = load_official_wiki_data(base_dir)
    mp = (wd.get("maps") or {}).get(str(int(map_id)))
    if not isinstance(mp, dict):
        return []
    return list(mp.get("doors") or [])


def get_two_hop_route(target_map_id: int, base_dir: Optional[Path] = None) -> Optional[dict]:
    """
    Nếu target_map_id KHÔNG có Truyền Tống Trận (vd Map 20 Địa Hỏa Ma Uyên, Map 18 Âm Thủy Động, Map 19 Vạn Khuẩn Linh Quật),
    tự tìm map trung gian có Truyền Tống Trận (vd Map 17 Long Uyên Phong) kèm đúng tọa độ cửa cổng (x, y) dẫn vào target_map_id!
    Trả về None nếu target_map_id đã có truyền tống trận sẵn.
    """
    wd = load_official_wiki_data(base_dir)
    maps = wd.get("maps") or {}
    t_mp = maps.get(str(int(target_map_id)))
    if not isinstance(t_mp, dict) or t_mp.get("has_tele"):
        return None
    for mid_s, mp in maps.items():
        if not isinstance(mp, dict) or not mp.get("has_tele"):
            continue
        for dr in mp.get("doors") or []:
            if int(dr.get("to", -1)) == int(target_map_id):
                return {
                    "via_map_id": int(mid_s),
                    "via_map_name": str(mp.get("name") or f"Map #{mid_s}"),
                    "target_map_id": int(target_map_id),
                    "target_map_name": str(t_mp.get("name") or f"Map #{target_map_id}"),
                    "door_x": float(dr["x"]),
                    "door_y": float(dr["y"]),
                    "door_tx": int(dr["tx"]),
                    "door_ty": int(dr["ty"]),
                }
    return None


# Tự động nạp wiki_official.json ngay khi import module (nếu đã có file cache -> 64+ dòng Linh tính sẵn sàng tức thì!)
load_official_wiki_data()
