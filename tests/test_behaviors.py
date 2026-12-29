"""
TuTienManager — Behavioral & Regression Unit Tests (Giai Đoạn 1 — Đại Tái Cấu Trúc)

Đóng băng toàn bộ các quy tắc nghiệp vụ cốt lõi (KPM2 A*, giải mã giao thức, lọc Khu,
lọc Boss triệu hồi, đồng bộ map Bí Cảnh, PoE Gear Filter, Storage/Housekeeping,
All-in Dash & lọc Pet) thành bộ test tự động chạy < 2 giây.
"""
from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import List

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _enc_uvarint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def _enc_str(s: str) -> bytes:
    b = s.encode("utf-8")
    return _enc_uvarint(len(b)) + b


def _build_0x7b_single(
    *,
    eid: int,
    etype: int,
    map_id: int,
    ch_val: int,
    phase: int,
    rem_sec: int = 120,
    tx: int = 30,
    ty: int = 30,
    rad_t: int = 6,
    mname: str = "TestMap",
    status: str = "",
    owner: str = "",
    progress: str = "",
    has_rew: int = 0,
    reward_str: str = "",
    ext2_0: int = 0,
    meta: str = "",
) -> bytes:
    from packet_decoder import encode_zigzag_varint as zz

    buf = bytearray([0x7B]) + zz(1)  # opcode 0x7B, count=1 (zigzag)
    buf += zz(eid)
    buf.append(etype & 0xFF)
    buf += zz(map_id) + zz(ch_val)
    buf.append(phase & 0xFF)
    buf += zz(rem_sec) + zz(tx) + zz(ty)
    buf.append(0)  # unk2
    buf += zz(rad_t)
    buf.append(0)  # unk3
    buf += _enc_str(mname) + _enc_str(status) + _enc_str(owner)
    buf += zz(0) + zz(0) + zz(0)  # ext1
    buf += _enc_str(progress)
    buf += zz(has_rew) + _enc_str(reward_str)
    buf += zz(ext2_0) + zz(0) + zz(0) + zz(0) + zz(0) + zz(0)  # ext2
    buf += _enc_str(meta)
    return bytes(buf)


def _wrap_0xde(sub_packets: List[bytes]) -> bytes:
    from packet_decoder import encode_zigzag_varint as zz

    out = bytearray([0xDE])
    for s in sub_packets:
        out += zz(len(s)) + s
    return bytes(out)


def test_01_kpm2_map76_wall_detour_and_rift_choice() -> None:
    from nav_grid import NavGridManager

    ng = NavGridManager()
    assert 76 in ng._static_maps, "Map 76 static KPM2 missing"
    sx, sy = 6306.0, 3276.0  # tile (98, 51)
    c_far = ng.estimate_path_cost(76, sx, sy, 98 * 64 + 32, 41 * 64 + 32)
    c_near = ng.estimate_path_cost(76, sx, sy, 98 * 64 + 32, 58 * 64 + 32)
    assert c_far is not None and c_far > 4000.0, f"Expected long wall detour for (98,41), got {c_far}"
    assert c_near is not None and c_near < 700.0, f"Expected direct path for (98,58), got {c_near}"
    assert c_near < c_far * 0.25, "Closer open rift must beat wall-blocked rift by path cost"


def test_02_kpm2_los_corner_clearance_and_snap() -> None:
    from nav_grid import NavGridManager

    ng = NavGridManager()
    # Row 46..50 on Map 76 is solid wall
    assert ng.is_tile_blocked(76, 98, 48) is True
    snapped = ng._snap_to_walkable(76, 98, 50, max_r=3)
    assert snapped is not None and not ng.is_tile_blocked(76, snapped[0], snapped[1])
    # Line of sight straight through wall must be False
    assert ng.has_line_of_sight(76, 98 * 64 + 32, 51 * 64 + 32, 98 * 64 + 32, 41 * 64 + 32, clearance_px=14.0) is False


def test_03_kpm2_map5_rifts_reachable() -> None:
    from nav_grid import NavGridManager

    ng = NavGridManager()
    assert 5 in ng._static_maps, "Map 5 static KPM2 missing"
    sx, sy = 3637.0, 1189.0
    for rx, ry in ((79, 48), (66, 32), (83, 25)):
        pc = ng.estimate_path_cost(5, sx, sy, rx * 64 + 32, ry * 64 + 32)
        wp = ng.find_next_waypoint(5, sx, sy, rx * 64 + 32, ry * 64 + 32)
        assert pc is not None and wp is not None, f"Map 5 rift ({rx},{ry}) should be reachable"


def test_04_packet_0x1e_diem_vuc_alert_only_no_khai_khau() -> None:
    from packet_decoder import PacketDecoder

    dec = PacketDecoder()
    sub = _build_0x7b_single(
        eid=1627,
        etype=0x1E,
        map_id=43,
        ch_val=-1,
        phase=2,
        rem_sec=3400,
        tx=32,
        ty=33,
        mname="Hư Không Liệt Cốc",
        status="Hệ Hỏa · quái Nguyên Anh · 1/3 đội đã vào",
    )
    r = dec.process_packet("G1S1", "RECV", _wrap_0xde([sub]))
    tg_up = r.get("thuong_gioi_upcoming") or []
    assert any(e.get("etype") == 0x1E and e.get("phase") == 2 for e in tg_up), f"0x1E must trigger alert: {tg_up}"
    kk = r.get("khai_khau_rifts") or {}
    assert not any(x.get("etype") == 0x1E for lst in kk.values() for x in lst), "0x1E must NEVER enter khai_khau_rifts"


def test_05_packet_0x7b_thuong_gioi_real_channel() -> None:
    from packet_decoder import PacketDecoder

    dec = PacketDecoder()
    # Hư Không Liệt Phùng (0x0C) trên Thượng Giới: khi ĐÚNG khu đang đứng có meta (s=...) -> channel=0; khi meta rỗng -> khóa ch_val+1!
    sub_lp = _build_0x7b_single(eid=2001, etype=0x0C, map_id=43, ch_val=2, phase=2, mname="Hư Không Liệt Cốc", meta="s=98.59.100")
    # Khai Khẩu (0x01) trên Thượng Giới vẫn giữ chuẩn 1-khu: ch_val=1 -> Khu 2
    sub_kk = _build_0x7b_single(eid=2002, etype=0x01, map_id=46, ch_val=1, phase=2, mname="Thái Hư Tinh Hà", status="Khe mở")
    # 4 Khích Thượng Giới (0x12..0x15, vd Huyết Hải Khích 0x13 ch_val=1 trong capture 155050_p02) mở đa khu -> channel=0!
    sub_hhk = _build_0x7b_single(eid=984, etype=0x13, map_id=43, ch_val=1, phase=1, mname="Nam Cầu Đá Vỡ")
    # Uyên Khích (0x16) ch_val=0 CÓ meta (đang stream khe của chính khu đang đứng, vd Khu 5/25 trong capture 194245) -> channel=0
    sub_uk_live = _build_0x7b_single(eid=2003, etype=0x16, map_id=9, ch_val=0, phase=2, mname="Ngọc Liên Trạch", meta="r=62.81.1|42.71.1|43.88.1;g=1;p=78")
    # Uyên Khích (0x16) ch_val=0 KHÔNG có meta (preview / sai khu như capture 145917) -> khóa Khu 1 (channel=1)
    sub_uk_empty = _build_0x7b_single(eid=2005, etype=0x16, map_id=5, ch_val=0, phase=1, mname="Kim Sa Hạp Cốc", meta="")

    r1 = dec.process_packet("G1S1", "RECV", _wrap_0xde([sub_lp]))
    assert r1["liet_phung"][43]["channel"] == 0, f"Expected 0 (multi-ch) for 0x0C, got {r1['liet_phung'][43]['channel']}"
    r2 = dec.process_packet("G1S1", "RECV", _wrap_0xde([sub_kk]))
    assert r2["khai_khau_rifts"][46][0]["channel"] == 2, f"Expected Khu 2 for Khai Khau ch_val=1, got {r2['khai_khau_rifts'][46][0]['channel']}"
    r2b = dec.process_packet("G1S1", "RECV", _wrap_0xde([sub_hhk]))
    assert r2b["khai_khau_rifts"][43][0]["channel"] == 0, f"Expected 0 (multi-ch) for Huyết Hải Khích 0x13, got {r2b['khai_khau_rifts'][43][0]['channel']}"
    r3 = dec.process_packet("G1S1", "RECV", _wrap_0xde([sub_uk_live]))
    assert r3["uyen_khich"][9]["channel"] == 0, f"Expected 0 (live on current ch) for Uyên Khích with meta, got {r3['uyen_khich'][9]['channel']}"
    r3b = dec.process_packet("G1S1", "RECV", _wrap_0xde([sub_uk_empty]))
    assert r3b["uyen_khich"][5]["channel"] == 1, f"Expected Khu 1 for Uyên Khích without meta, got {r3b['uyen_khich'][5]['channel']}"

    # Uyên Khích ch_val=-1 -> Mọi khu (0)
    sub_uk_all = _build_0x7b_single(eid=2004, etype=0x16, map_id=5, ch_val=-1, phase=2, mname="Kim Sa Hạp Cốc", meta="r=79.48.1;g=1;p=26")
    r4 = dec.process_packet("G1S1", "RECV", _wrap_0xde([sub_uk_all]))
    assert r4["uyen_khich"][5]["channel"] == 0, "Uyên Khích ch_val=-1 must decode to channel 0 (Mọi khu)"


def test_06_packet_0x7f_syncs_dungeon_map_id() -> None:
    from packet_decoder import PacketDecoder, encode_zigzag_varint as zz

    dec = PacketDecoder()
    ch = dec.get_or_create_char("G1S1")
    ch.map_id = 44
    # Build RECV 0x7F for map_id=211 (Vạn Yêu Khích), 10 room bytes, flags=0, linh_khi=120
    sub7f = bytearray([0x7F]) + zz(211) + _enc_uvarint(10) + bytes(10) + zz(0) + zz(120)
    r = dec.process_packet("G1S1", "RECV", _wrap_0xde([bytes(sub7f)]))
    assert r.get("dungeon_state_7f") is not None
    assert ch.map_id == 211, f"ch.map_id must sync to 211 from 0x7F, got {ch.map_id}"


def test_07_packet_0x11_and_0x51_update_channel() -> None:
    from packet_decoder import PacketDecoder, encode_zigzag_varint as zz

    dec = PacketDecoder()
    ch = dec.get_or_create_char("G1S1")
    # SEND 0x11 map=46, ch_0based=20 -> Khu 21
    pkt11 = bytes([0x11]) + zz(46) + zz(20)
    dec.process_packet("G1S1", "SEND", pkt11)
    assert ch.channel == 21, f"SEND 0x11 should set ch.channel=21, got {ch.channel}"

    # RECV 0x51 "Đã chuyển sang Khu 7."
    sub51 = b"\x51\x00" + _enc_str("Đã chuyển sang Khu 7.")
    dec.process_packet("G1S1", "RECV", _wrap_0xde([sub51]))
    assert ch.channel == 7, f"RECV 0x51 should set ch.channel=7, got {ch.channel}"


def test_08_packet_0x49_0x46_filters_summoned_beast_boss() -> None:
    from packet_decoder import PacketDecoder, encode_zigzag_varint as zz

    dec = PacketDecoder()
    ch = dec.get_or_create_char("G1S1")
    ch.map_id = 46  # map thường (không phải Bí Cảnh)

    # RECV 0x49: eid=900555, kind=1405 (Boss triệu hồi bởi Linh Thú hoang), max_hp=500_000
    sub49 = (
        bytearray([0x49])
        + zz(900555)
        + zz(1405)
        + _enc_str("Hỏa Lang · Triệu Hồi")
        + zz(0)
        + zz(500_000)
        + zz(500_000)
        + zz(2000)
        + zz(2000)
    )
    r49 = dec.process_packet("G1S1", "RECV", _wrap_0xde([bytes(sub49)]))
    assert not r49.get("boss_spawns"), "Summoned wild-beast boss must NOT appear in boss_spawns"
    assert 900555 in getattr(dec, "_summoned_boss_eids", {}).get("G1S1", set())


def test_09_packet_0x7b_map_event_completion_120pts() -> None:
    from packet_decoder import PacketDecoder

    dec = PacketDecoder()
    sub = _build_0x7b_single(
        eid=3001,
        etype=0x0D,
        map_id=42,
        ch_val=0,
        phase=2,
        mname="Thần Hài Cốt Nguyên",
        status="120/120 điểm",
        ext2_0=120,
    )
    r = dec.process_packet("G1S1", "RECV", _wrap_0xde([sub]))
    done = r.get("map_event_completed") or []
    assert any(e.get("eid") == 3001 and "120" in e.get("reason", "") for e in done), f"Expected 120pt completion, got {done}"


def test_10_packet_0x49_real_capture_boss_spawns() -> None:
    from packet_decoder import PacketDecoder

    cap = ROOT / "memory" / "captures" / "ws_Megumi_G1S1_20261227_000614.json"
    if not cap.is_file():
        return  # optional if user pruned old captures
    dec = PacketDecoder()
    d = json.load(open(cap, encoding="utf-8"))
    spawns = sum(
        len(dec.process_packet("G1S1", p["dir"], bytes.fromhex(p["hex"])).get("boss_spawns") or [])
        for p in d.get("packets", [])
        if p.get("hex")
    )
    assert spawns >= 5, f"Expected >= 5 boss spawns in 000614 capture, got {spawns}"


def test_11_gear_filter_engine_composable() -> None:
    from gear_filter_engine import evaluate_rule

    # Giày C5 Tốc chạy (Phúc Duyên #43) + C5 Sinh lực (#104) + C4 Thủ (#106), giá 120k
    gear = {
        "slot": "Giày",
        "line_count": 3,
        "c5_count": 2,
        "all_c5": False,
        "affixes": [
            {"id": 104, "tier": 5, "val": 320.0, "name": "Sinh lực", "is_omen": False},
            {"id": 106, "tier": 4, "val": 85.0, "name": "Thủ", "is_omen": False},
            {"id": 43, "tier": 5, "val": 14.0, "name": "Tốc chạy", "is_omen": True},
        ],
    }
    rule_hit = {
        "name": "Giày C5 Tốc Chạy",
        "enabled": True,
        "slots": ["Giày"],
        "max_price": 200_000,
        "groups": [
            {"mode": "AND", "stats": [{"affix_id": 43, "min_tier": 5, "min_val": 10.0}]},
            {"mode": "NOT", "stats": [{"affix_id": 101, "min_tier": 1}]},
        ],
    }
    rule_miss_price = {
        "name": "Quá ngân sách",
        "enabled": True,
        "slots": ["Giày"],
        "max_price": 50_000,
        "groups": [{"mode": "AND", "stats": [{"affix_id": 43, "min_tier": 5}]}],
    }
    rule_miss_affix = {
        "name": "Thiếu dòng",
        "enabled": True,
        "slots": ["Giày"],
        "max_price": 200_000,
        "groups": [{"mode": "AND", "stats": [{"affix_id": 102, "min_tier": 5}]}],
    }
    assert evaluate_rule(gear, 120_000, rule_hit) is not None, "Rule Giày C5 Tốc Chạy should match"
    assert evaluate_rule(gear, 120_000, rule_miss_price) is None, "Over-budget rule must not match"
    assert evaluate_rule(gear, 120_000, rule_miss_affix) is None, "Missing affix rule must not match"


def test_12_knowledge_2hop_routes_and_doors() -> None:
    import knowledge_engine as ke

    r20 = ke.get_two_hop_route(20, ROOT)
    assert r20 is not None and r20["via_map_id"] == 17, f"Map 20 2-hop broken: {r20}"
    doors_17 = ke.get_wiki_map_doors(17, ROOT)
    assert any(int(dr.get("to", -1)) == 20 for dr in doors_17), "Map 17 must have official door to Map 20"


def test_13_storage_atomic_corrupt_backup_and_prune() -> None:
    from storage import atomic_save_json, prune_memory_files, safe_load_json

    with tempfile.TemporaryDirectory(prefix="tt_beh_") as td_s:
        td = Path(td_s)
        p = td / "cfg.json"
        assert atomic_save_json(p, {"v": 42}) is True
        assert safe_load_json(p) == {"v": 42}
        # Corrupt file -> backup + default
        p.write_text("{corrupt", encoding="utf-8")
        assert safe_load_json(p, default={"fb": 1}) == {"fb": 1}
        assert (td / "cfg.json.corrupt.bak").is_file()
        # Prune
        (td / "captures").mkdir()
        for i in range(7):
            (td / "captures" / f"c{i}.json").write_text("a" * 64, encoding="utf-8")
        (td / "logs").mkdir()
        for i in range(5):
            (td / "logs" / f"l{i}.log").write_text("b" * 32, encoding="utf-8")
        old_t = time.time() - 20 * 86400
        os.utime(td / "logs" / "l0.log", (old_t, old_t))
        (td / "known_portals.json").write_text("{}", encoding="utf-8")
        st = prune_memory_files(td, max_captures=4, max_capture_mb=10.0, max_log_days=14)
        assert st["captures_removed"] == 3 and st["logs_removed"] == 1 and st["legacy_removed"] == 1


def test_14_diag_log_suppressed_rate_limit() -> None:
    from diag_logger import log_suppressed

    tag = f"beh_test_{time.monotonic_ns()}"
    assert log_suppressed(tag, RuntimeError("e1"), cooldown_sec=60.0) is True
    assert log_suppressed(tag, RuntimeError("e2"), cooldown_sec=60.0) is False
    assert log_suppressed(tag, ValueError("e3"), cooldown_sec=60.0) is True  # different exc type -> logged


def test_15_all_in_dash_charge_invariants() -> None:
    from modules.auto_helper import AutoHelperModule

    # Test _get_dash_charges & handle_dash_sent on lightweight mock host without Qt widgets
    mock = SimpleNamespace(
        _dash_charges={},
        _dash_pending_check={},
        _dash_miss_streak={},
        _boss_last_dash_ts={},
    )
    t0 = 1000.0
    c0 = AutoHelperModule._get_dash_charges(mock, "G1S1", t0)
    assert abs(c0 - 3.0) < 1e-6, f"Initial dash charges must be 3.0, got {c0}"
    # Spend 1 stack -> 2.0
    mock._dash_charges["G1S1"] = (2.0, t0)
    # 1 animation-lock miss after 0.40s must NOT subtract stack or cap max_stacks
    mock._dash_pending_check["G1S1"] = (t0, 2.0)
    mock._boss_last_dash_ts["G1S1"] = t0
    c1 = AutoHelperModule._get_dash_charges(mock, "G1S1", t0 + 0.40)
    assert c1 >= 2.15, f"Single animation-lock miss must not penalize charges: {c1}"
    assert mock._boss_last_dash_ts["G1S1"] == 0.0, "Animation-lock miss must unlock retry cooldown"


def test_16_wild_beast_persistent_ignore() -> None:
    from modules.auto_helper import AutoHelperModule

    mock = SimpleNamespace(
        cfg={"beast_min_tier": 4},  # Thiên giai trở lên
        _beast_blacklist={},
        _wild_beasts={},
    )
    AutoHelperModule.handle_wild_beasts(
        mock,
        "G1S1",
        [
            {"eid": 105, "name": "Linh Thú #105", "x": 1000, "y": 1000, "tier": 3, "tier_name": "Địa"},
            {"eid": 205, "name": "Thao Thiết", "x": 1200, "y": 1200, "tier": 5, "tier_name": "Thần"},
        ],
    )
    ign = getattr(mock, "_ignored_beast_eids", {}).get("G1S1", {})
    assert 105 in ign, "Địa giai beast (tier=3 < 4) must be persisted in _ignored_beast_eids"
    assert 205 not in ign, "Thần giai beast (tier=5 >= 4) must NOT be ignored"


def test_17_uyen_khich_channel_strict_no_cross_channel() -> None:
    """Đảm bảo nhân vật ở kênh khác KHÔNG BAO GIỜ bị kéo bởi Nguyên Khí Triều (0x0D) / Uyên Khích (0x16) khi meta rỗng hoặc từ acc khác."""
    from packet_decoder import PacketDecoder
    from modules.auto.events import EventsMixin

    # 1) Kiểm chứng thực tế trên capture 000553_p03: Nguyên Khí Triều (0x0D, Map 43, ch_val=0, meta="") phải khóa channel=1 (KHÔNG = 0!)
    cap_p03 = ROOT / "memory" / "captures" / "ws_Megumi_G1S1_20261228_000553_p03.json"
    if cap_p03.is_file():
        dec = PacketDecoder()
        d = json.load(open(cap_p03, encoding="utf-8"))
        nk43_ch = None
        for p in d.get("packets", []):
            hx = p.get("hex", "")
            if not hx:
                continue
            r = dec.process_packet("G1S1", p["dir"], bytes.fromhex(hx))
            nk43 = (r.get("nguyen_khi_clouds") or {}).get(43)
            if nk43 is not None:
                nk43_ch = int(nk43.get("channel", -1))
                break
        assert nk43_ch == 1, f"Map 43 Nguyên Khí Triều (meta='') in p03 must be Khu 1, got {nk43_ch}"
        megumi_ch = 25
        nk_ch_ok = (nk43_ch <= 0) or (megumi_ch > 0 and nk43_ch == megumi_ch)
        assert nk_ch_ok is False, "Khu 25 player must NOT match Khu 1 Nguyên Khí Triều!"

    # 2) Kiểm chứng cách ly per-slot: G1S1 nhận Uyên Khích có meta ở Map 46 không được rò sang G1S2 ở Map 46!
    mock = SimpleNamespace(_uyen_khich={}, _uyen_boss_up={}, _nk_clouds={})
    EventsMixin.handle_uyen_khich(mock, "G1S1", {46: {"channel": 0, "meta": "r=10.20.1;g=1;p=10", "stage_g": 1}})
    EventsMixin.handle_uyen_khich(mock, "G1S2", {46: {"channel": 1, "meta": "", "stage_g": 1}})
    assert ("G1S1", 46) in mock._uyen_khich and bool(mock._uyen_khich[("G1S1", 46)][1]["meta"])
    assert ("G1S2", 46) in mock._uyen_khich and not bool(mock._uyen_khich[("G1S2", 46)][1]["meta"])
    # G1S2 có meta rỗng -> ngay cả khi đứng Khu 1 vẫn KHÔNG được kích hoạt Uyên Khích!
    uk_s2 = mock._uyen_khich[("G1S2", 46)][1]
    assert bool((uk_s2.get("meta") or "").strip()) is False


def test_18_fishing_mg_recorder_4layer_session() -> None:
    """Kiểm chứng bộ Tự học Mini-game câu cá 4 lớp (start -> input + ws -> finish -> session.json + auto-prune)."""
    from modules.fishing_mg_recorder import FishingMgRecorder

    with tempfile.TemporaryDirectory(prefix="tt_fmg_") as td_s:
        td = Path(td_s)
        js_flags: list[bool] = []
        fake_slot = SimpleNamespace(
            display_name="Megumi",
            is_open=False,
            set_mg_learn_capture=lambda b: js_flags.append(bool(b)),
        )
        saved_msgs: list[str] = []
        rec = FishingMgRecorder(td, on_saved_cb=lambda sn, msg: saved_msgs.append(msg))
        assert rec.start_session("G1S1", fake_slot, mg_type=4, mg_desc="Mũi tên", cast_id=99) is True
        assert rec.is_recording("G1S1") is True and js_flags == [True]
        rec.record_input("G1S1", {"k": "kd", "code": "ArrowUp", "key": "ArrowUp", "nx": -1, "ny": -1, "btn": -1})
        rec.record_ws("G1S1", "SEND", b"\x15\x9e\x02\x01\x01")
        out_dir = rec.finish_session("G1S1", outcome="win", note="ok")
        assert out_dir is not None and (out_dir / "session.json").is_file()
        assert rec.is_recording("G1S1") is False and js_flags == [True, False]
        data = json.loads((out_dir / "session.json").read_text(encoding="utf-8"))
        assert data["mg_type"] == 4 and data["outcome"] == "win"
        assert data["input_count"] == 1 and data["ws_count"] == 1
        assert saved_msgs and "THẮNG" in saved_msgs[0]


def test_19_market_autobuy_safety_and_prices() -> None:
    from modules.market_scanner import MarketScannerModule

    sent_pkts: list[bytes] = []
    alerts: list[tuple] = []
    logs: list[str] = []

    buyer_sl = SimpleNamespace(
        slot_key="G1S1",
        display_name="Megumi",
        is_open=True,
        send_ws_bytes=lambda b: sent_pkts.append(bytes(b)),
    )
    ctx = SimpleNamespace(
        config=SimpleNamespace(base_dir=str(ROOT)),
        log=lambda _c, m: logs.append(str(m)),
        show_toast=lambda *a, **kw: None,
        get_groups=lambda: [SimpleNamespace(slots=[buyer_sl])],
    )
    ms = SimpleNamespace(
        context=ctx,
        cfg={
            "watchlist": [{"id": 7710, "name": "Thiên Lý Hành Vân", "max_price": 300_000}],
            "watch_red_runes": True,
            "auto_buy_enabled": True,
            "auto_buy_slot": "G1S1",
            "auto_buy_keep_lt": 200_000,
            "jackpot_min_price": 100_000,
        },
        _item_names={7710: "Thiên Lý Hành Vân", 21001: "Huyết Ngọc Giới"},
        _name_to_id={"thiên lý hành vân": 7710},
        _seen_stall_lids=set(),
        _bought_lids=set(),
        _pending_buy={},
        _slot_lt={},
        _price_by_id={},
        _gear_filters=[
            {"id": "r1", "name": "Giá trần 100K", "enabled": True, "max_price": 100_000, "all_c5": False, "min_c5_count": 0, "groups": []}
        ],
        market_alert_triggered=SimpleNamespace(emit=lambda *a: alerts.append(a)),
        _find_buyer_slot=lambda: (buyer_sl, "G1S1"),
        _build_stall_buy_0x15=MarketScannerModule._build_stall_buy_0x15,
        _append_hit_row=lambda *a, **kw: None,
        _autobuy_miss_seen=set(),
        _append_autobuy_history=lambda text, color="", tip="": logs.append(text),
    )
    ms._prune_pending_buys = lambda sk: MarketScannerModule._prune_pending_buys(ms, sk)

    # 1) cur_lt is None with keep_lt > 0 -> MUST BLOCK auto-buy!
    MarketScannerModule.update_stall_listings(
        ms,
        [{"listing_id": 1001, "item_id": 7710, "price": 250_000, "flag": 0, "meta": "U13"}],
    )
    assert len(sent_pkts) == 0, f"Must block auto-buy when cur_lt is None & keep_lt > 0, sent={len(sent_pkts)}"

    # 2) cur_lt=500_000, keep_lt=200_000, TWO 250k items in same packet -> buys ONLY 1, blocks 2nd!
    ms._slot_lt["G1S1"] = 500_000
    MarketScannerModule.update_stall_listings(
        ms,
        [
            {"listing_id": 1002, "item_id": 7710, "price": 250_000, "flag": 0, "meta": "U13"},
            {"listing_id": 1003, "item_id": 7710, "price": 250_000, "flag": 0, "meta": "U13"},
        ],
    )
    assert len(sent_pkts) == 1, f"Must buy only 1 item to protect keep_lt, bought={len(sent_pkts)}"
    assert len(ms._pending_buy.get("G1S1", [])) == 1

    # 3) Tiên Thạch (flag=1) LVĐ must NEVER auto-buy
    MarketScannerModule.update_stall_listings(
        ms,
        [{"listing_id": 1004, "item_id": 7710, "price": 10, "flag": 1, "meta": "U13"}],
    )
    assert len(sent_pkts) == 1, "Tiên Thạch listing must NEVER trigger auto-buy"

    # 4) Tiên Thạch (flag=1) gear must NOT bypass Gear Filter with max_price > 0
    alerts_before = len(alerts)
    MarketScannerModule.update_stall_listings(
        ms,
        [{"listing_id": 1005, "item_id": 21001, "price": 500, "flag": 1, "meta": "B0_0..102:5:15"}],
    )
    assert len(alerts) == alerts_before, "Tiên Thạch gear must NOT match a LT max_price > 0 gear filter"

    # 5) _load_cached_market_prices must read {"prices": {"<iid>": {...}}} format
    with tempfile.TemporaryDirectory(prefix="tt_mkt_") as td_s:
        td = Path(td_s)
        (td / "memory").mkdir()
        (td / "memory" / "market_cache.json").write_text(
            json.dumps({"updated_at": "12:00:00", "prices": {"5301": {"avg_price": 150_000, "ask_price": 160_000}}}),
            encoding="utf-8",
        )
        ms2 = SimpleNamespace(context=SimpleNamespace(config=SimpleNamespace(base_dir=str(td))), _price_by_id={})
        MarketScannerModule._load_cached_market_prices(ms2)
        assert ms2._price_by_id.get(5301) == 150_000, f"Expected 150000 from prices dict, got {ms2._price_by_id}"

    # 6) parse_full_gear must parse U...~B... socketed-rune gear AND anti-boom batch/cooldown must cap Toasts
    from gear_filter_engine import parse_full_gear
    g_u = parse_full_gear("U83_0_6291456_0~B170/13/8/127:16/-/0~0.3..110:5:80+107:5:22+117:5:26", "Huyết Ngọc Giới")
    assert g_u is not None and g_u["line_count"] == 3 and g_u["all_c5"] is True, f"Failed U~B gear parse: {g_u}"
    alerts_before_b = len(alerts)
    ms._last_gfilter_toast_ts = 0.0
    MarketScannerModule.update_stall_listings(
        ms,
        [
            {"listing_id": 2001, "item_id": 21001, "price": 50_000, "flag": 0, "meta": "U83_0_6291456_0~B170/13/8/127:16/-/0~0.3..110:5:80+107:5:22+117:5:26"},
            {"listing_id": 2002, "item_id": 21001, "price": 60_000, "flag": 0, "meta": "B0_0..102:5:15"},
            {"listing_id": 2003, "item_id": 21001, "price": 70_000, "flag": 0, "meta": "B0_0..102:5:16"},
        ],
    )
    assert len(alerts) == alerts_before_b + 1, f"Batch of hits must emit ONLY 1 grouped HBĐ alert, got {len(alerts) - alerts_before_b}"
    assert alerts[-1][0] == "mkt_good_hdb" and alerts[-1][4] == 2, f"Expected mkt_good_hdb count=2, got {alerts[-1]}"
    # Immediate next page -> emits 1 grouped mkt_good_hdb increment (count=1) to stack in-place on the same Sticker/Toast
    MarketScannerModule.update_stall_listings(
        ms,
        [{"listing_id": 2004, "item_id": 21001, "price": 80_000, "flag": 0, "meta": "B0_0..102:5:17"}],
    )
    assert len(alerts) == alerts_before_b + 2 and alerts[-1][0] == "mkt_good_hdb" and alerts[-1][4] == 1, (
        f"Next page must emit stacked mkt_good_hdb (+1), got {alerts[-1]}"
    )


def test_20_fishing_mg_cv_solvers_synthetic() -> None:
    from PySide6.QtGui import QColor, QImage, QPainter
    from modules.fishing_mg_solver import analyze_linh_hoan_roi, analyze_ngu_anh_roi, analyze_thuy_tien_roi

    # 1) Linh Hoàn: đồng hồ 200x160 với cung xanh quanh 0° và kim vàng tại 0° -> in_arc=True
    im1 = QImage(200, 160, QImage.Format.Format_RGB32)
    im1.fill(QColor(24, 24, 28))
    p = QPainter(im1)
    cx, cy, r_max = 100, int(160 * 0.494), int(160 * 0.453)
    # Vẽ cung xanh ở góc 0° (bên phải tâm, r ≈ 0.72*r_max)
    p.fillRect(cx + int(r_max * 0.62), cy - 16, 12, 32, QColor(30, 220, 70))
    # Vẽ kim vàng ở góc 0° (r ≈ 0.30..0.60*r_max)
    p.fillRect(cx + int(r_max * 0.25), cy - 3, int(r_max * 0.38), 6, QColor(240, 200, 60))
    p.end()
    r1 = analyze_linh_hoan_roi(im1)
    assert r1.get("has_clock") is True and r1.get("in_arc") is True, f"Linh Hoan solver failed: {r1}"

    # 2) Thủy Tiễn: mũi tên trắng chỉ PHẢI (đầu nhọn rộng bên phải, thân hẹp bên trái)
    im2 = QImage(200, 40, QImage.Format.Format_RGB32)
    im2.fill(QColor(30, 30, 34))
    p2 = QPainter(im2)
    p2.fillRect(100, 18, 8, 4, QColor(235, 235, 235))  # thân trái hẹp
    p2.fillRect(108, 13, 6, 14, QColor(235, 235, 235))  # đầu phải rộng
    p2.end()
    r2 = analyze_thuy_tien_roi(im2)
    assert r2.get("has_arrow") is True and r2.get("direction") == "right", f"Thuy Tien solver failed: {r2}"

    # 3) Ngư Ảnh: ô nước xanh đậm + bóng cá đen ở góc phải-dưới
    im4 = QImage(150, 170, QImage.Format.Format_RGB32)
    im4.fill(QColor(18, 52, 78))
    p4 = QPainter(im4)
    p4.fillRect(95, 110, 26, 14, QColor(8, 12, 16))
    p4.end()
    r4 = analyze_ngu_anh_roi(im4)
    assert r4.get("has_fish") is True and 0.50 < r4["nx"] < 0.58 and 0.60 < r4["ny"] < 0.72, f"Ngu Anh solver failed: {r4}"


def test_21_compute_worker_coalescing_and_nav_prefetch() -> None:
    import threading
    from compute_worker import ComputeWorker
    from nav_grid import NavGridManager

    cw = ComputeWorker(max_workers=2)
    gate = threading.Event()
    done = threading.Event()
    out: list[int] = []

    def _slow(v: int) -> int:
        gate.wait(timeout=2.0)
        return v * 2

    assert cw.submit_coalesced("S1", "k1", _slow, 21, on_done=lambda r: (out.append(r), done.set())) is True
    # While ("S1", "k1") is inflight, duplicate submit MUST be coalesced (return False)
    assert cw.submit_coalesced("S1", "k1", _slow, 99) is False
    gate.set()
    assert done.wait(timeout=2.0) and out == [42], f"ComputeWorker failed: {out}"
    cw.shutdown()

    # NavGridManager thread-safe async prefetch on Map 76 (real KPM2 wall detour)
    ng = NavGridManager(ROOT / "memory" / "nav_grid.json")
    assert ng.prefetch_path_async(76, 1344.0, 2768.0, 1466.0, 3440.0) is True
    t_end = time.monotonic() + 2.0
    while time.monotonic() < t_end and not ng._path_cache:
        time.sleep(0.02)
    assert len(ng._path_cache) >= 1, "NavGrid async prefetch must populate _path_cache"


def test_22_gear_card_and_hdb_locate_0x80() -> None:
    """Kiểm chứng parse & render thẻ dọc (Gốc / 3 Cương / 3 Nhu / Phúc Duyên / Uyên Văn) và gói 1-click SEND 0x80 0x01."""
    from gear_filter_engine import parse_full_gear, render_gear_card_html
    from modules.market_scanner import MarketScannerModule

    # Mẫu thật từ capture 115230: đủ Gốc (104:108), Phúc Duyên (56:4:10), Tinh luyện (+20%), Uyên Văn (u164:5:9), +9 Cực phẩm, 3 Cương + 3 Nhu
    extra = "B324/16/8/104:108/56:4:10/1:7663.846/20.0.0/u164:5:9~9.4..114:5:89+117:5:34+116:5:14+103:5:199+104:5:192+107:4:22"
    g = parse_full_gear(extra, "Huyết Ngọc Giới")
    assert g is not None
    assert g["enhance"] == 9 and g["refine_pct"] == 20 and g["rarity_name"] == "Cực phẩm"
    assert g["implicit"] is not None and g["implicit"]["id"] == 104 and abs(g["implicit"]["val"] - 10.8) < 0.01
    assert len(g["cuong_affixes"]) == 3 and len(g["nhu_affixes"]) == 3
    assert len(g["omen_affixes"]) == 1 and g["omen_affixes"][0]["id"] == 56
    assert len(g["uyen_affixes"]) == 1 and g["uyen_affixes"][0]["id"] == 164 and g["uyen_affixes"][0]["tier"] == 5

    html = render_gear_card_html(g, price_text="5.500.000 LT", source_text="Hoán Bảo Đài", rule_name="Full C5")
    for sec in ("Huyết Ngọc Giới +9", "Tinh luyện +20%", "Gốc", "LINH TÍNH · CƯƠNG", "LINH TÍNH · NHU", "PHÚC DUYÊN", "UYÊN VĂN"):
        assert sec in html, f"Missing section {sec!r} in rendered gear card HTML"

    pkt, desc = MarketScannerModule._build_hdb_locate_0x80("Huyết Ngọc Giới", extra)
    assert pkt.startswith(b"\x80\x01\x00\x00\x00\x00\x01")
    assert pkt.endswith(b"\x00\x00\x00\x01\x02\x01\x00")
    assert "Huyết Ngọc Giới".encode("utf-8") in pkt
    assert "Huyết Ngọc Giới" in desc

    # Đồ Đỏ / Truyền Kỳ (U...~B...): mặc định tất cả dòng đều C5 -> PHẢI nhận diện is_legendary=True và KHÔNG khớp bộ lọc đồ thường!
    from gear_filter_engine import evaluate_all_rules
    leg_extra = "U12_0_6291456_0~B239/13/8/107:4/-/0~0.3..107:5:22+118:5:25+119:5:28+120:5:29"
    g_leg = parse_full_gear(leg_extra, "Liệt Diễm Giới")
    assert g_leg is not None and g_leg["is_legendary"] is True and g_leg["all_c5"] is True
    full_c5_rule = {"id": "r_c5", "name": "Full C5", "enabled": True, "all_c5": True, "groups": []}
    assert evaluate_all_rules(leg_extra, "Liệt Diễm Giới", 500_000, [full_c5_rule]) == []

    # Kiểm chứng thực thi _on_locate_selected_hit() với GameSlotWidget thật (không có .slot_key / .group_idx!)
    sent_hdb: list[bytes] = []
    fake_sl = SimpleNamespace(display_name="Megumi", is_open=True, send_ws_bytes=lambda b: sent_hdb.append(b))
    fake_item = SimpleNamespace(data=lambda _r: {"source": "hdb", "item_name": "Huyết Ngọc Giới", "meta": extra})
    fake_list = SimpleNamespace(count=lambda: 1, currentItem=lambda: fake_item, item=lambda _i: fake_item)
    ms_loc = SimpleNamespace(
        hits_list=fake_list,
        cfg={"auto_buy_slot": "G1S1"},
        context=SimpleNamespace(
            get_open_slots=lambda: [fake_sl],
            get_groups=lambda: [SimpleNamespace(slots=[fake_sl])],
            log=lambda *a: None,
        ),
        _build_hdb_locate_0x80=MarketScannerModule._build_hdb_locate_0x80,
    )
    ms_loc._find_buyer_slot = lambda: MarketScannerModule._find_buyer_slot(ms_loc)
    MarketScannerModule._on_locate_selected_hit(ms_loc)
    assert len(sent_hdb) == 1 and sent_hdb[0].startswith(b"\x80\x01")


def test_23_boss_loot_demo_filter_0x4e() -> None:
    """Kiểm chứng Demo Nhặt đồ Boss: bỏ qua Linh thạch (6990), Quặng (5301..5309), Luyện Tinh Sa (8346), Trang bị Trắng (0) & Xanh (1); giữ Vàng/Hiếm (>=2) trở lên & vật phẩm khác."""
    from decoder.economy import EconomyMixin
    from modules.auto.farm import FarmMixin

    # 1) Parse trực tiếp 2 gói RECV 0x4E thật từ capture 001048 (Trang bị Trắng ~0.0. và Trang bị Xanh ~0.1..)
    raw_white = bytes.fromhex("4e9210defb02020019423236312f31362f382f3131373a31332f2d2f307e302e302e00d4239221ac249221000001000000000000007042000074420000000002")
    raw_green = bytes.fromhex("4e9010a0fd02020020423237322f31362f382f3131333a342f2d2f307e302e312e2e3131333a323a360084259221ac249221000001000000000000007042000074420000000006")
    d_white = EconomyMixin._parse_loot_drop_0x4e(raw_white)
    d_green = EconomyMixin._parse_loot_drop_0x4e(raw_green)
    assert d_white is not None and d_white["rarity"] == 0 and not FarmMixin._is_demo_boss_loot_allowed(d_white)
    assert d_green is not None and d_green["rarity"] == 1 and not FarmMixin._is_demo_boss_loot_allowed(d_green)

    # 2) Bỏ qua Linh thạch, Quặng, Luyện Tinh Sa
    assert not FarmMixin._is_demo_boss_loot_allowed({"item_id": 6990, "rarity": -1})
    assert not FarmMixin._is_demo_boss_loot_allowed({"item_id": 5304, "rarity": -1})
    assert not FarmMixin._is_demo_boss_loot_allowed({"item_id": 8346, "rarity": -1})

    # 3) Giữ Trang bị Vàng/Hiếm (rarity=2), Thượng phẩm (3), Cực phẩm (4), Đồ Đỏ (5), Linh Văn Đỏ & nguyên liệu khác
    assert FarmMixin._is_demo_boss_loot_allowed({"item_id": 24400, "rarity": 2})
    assert FarmMixin._is_demo_boss_loot_allowed({"item_id": 24400, "rarity": 3})
    assert FarmMixin._is_demo_boss_loot_allowed({"item_id": 24900, "rarity": 4})
    assert FarmMixin._is_demo_boss_loot_allowed({"item_id": 23700, "rarity": 5})
    assert FarmMixin._is_demo_boss_loot_allowed({"item_id": 8212, "rarity": -1})
    assert FarmMixin._is_demo_boss_loot_allowed({"item_id": 7719, "rarity": -1})


def test_24_dungeon_7phase_500pt_lock_and_4minigames() -> None:
    """Kiểm chứng máy trạng thái Bí Cảnh 7 Pha (v7.109): 0x7F/0x51 decode, khóa 500đ, 1 rương mini-game, đợi 10p."""
    from decoder.events_0x7b import Events0x7bMixin
    from decoder.social_life import SocialLifeMixin
    from modules.auto.dungeon import DungeonMixin

    # 1) Giải mã gói RECV 0x7F thật của Map 210 (94B: Linh Khí=459 & tọa độ sống Linh Hồ=(2424*4, 904*4))
    raw_7f = bytes.fromhex(
        "7fa4034b010101000101010000000000000000000000000000000000000000000000000000000000"
        "0000000000000000000000000000000000000000000000000000000000000001010101010202000b"
        "960700f025d00e0000000000001c"
    )
    parsed = Events0x7bMixin._parse_dungeon_state_0x7f(raw_7f)
    assert parsed is not None, "0x7F phải giải mã thành công"
    assert parsed["map_id"] == 210, f"map_id sai: {parsed}"
    assert parsed["linh_khi"] == 459, f"linh_khi sai: {parsed}"
    assert parsed["fox_xy"] == (2424 * 4, 936 * 4), f"fox_xy sai: {parsed}"
    assert len(parsed["flags"]) == 75, f"flags len sai: {len(parsed['flags'])}"

    # 2) Giải mã RECV 0x51 cho đủ 4 mini-game & giới hạn 1 rương
    for gname in ("Ngũ Hành Trận", "Linh Hồ Dẫn Lộ", "Ảo Trận Mê Lộ", "Ký Ức Thạch Trận"):
        res51: dict = {}
        SocialLifeMixin._check_toast_51_flags(f"{gname} đã giải: 2 rương cơ quan hiện ra.", res51)
        assert res51.get("dungeon_event", {}).get("kind") == "minigame_solved", f"Thiếu minigame_solved cho {gname}"
        assert res51["dungeon_event"]["game"] == gname
    res_lim: dict = {}
    SocialLifeMixin._check_toast_51_flags("Ngươi đã mở một rương của Ngũ Hành Trận: rương này để cho đạo hữu khác.", res_lim)
    assert res_lim.get("dungeon_event", {}).get("kind") == "minigame_chest_limit"

    # 3) Giả lập máy trạng thái 7 Pha: Boss ngã ở 380đ -> KHÓA CỨNG không mở rương; đạt 500đ -> mở rương; mở xong -> chờ 10p!
    class _DummyNav:
        def record_walk(self, *a, **kw): pass
        def record_wall_contact(self, *a, **kw): pass

    class _DummySlot:
        display_name = "Megumi"
        def __init__(self):
            self.sent: List[bytes] = []
            self.keys_hist: List[tuple] = []
        def set_move_keys_bg(self, **kw):
            self.keys_hist.append(tuple(sorted(kw.items())))
        def release_all_move_keys(self): pass
        def tap_dash_bg(self): pass
        def send_ws_bytes(self, b: bytes):
            self.sent.append(b)

    class _DummyHelper(DungeonMixin):
        def __init__(self):
            self._dungeon_state = {}
            self._slot_char = {"g1_s1": type("_C", (), {"map_id": 210})()}
            self._slot_pos = {"g1_s1": (5000.0, 5000.0)}
            self._slot_nearby_mobs = {}
            self._active_drops = {}
            self._recent_boss_pos = {"g1_s1": (time.monotonic(), 16467.0, 7612.0)}
            self._event_active_slots = set()
            self._boss_moving = {}
            self._boss_last_dash_ts = {}
            self._nav_grid = _DummyNav()
            self._logs = []
        def get_real_leader_slot_keys(self): return {"g1_s1"}
        def _parse_slot_key(self, sk): return (0, 0)
        def _get_slot_widget(self, g, s): return None
        def _log_activity(self, who, msg): self._logs.append((who, msg))
        def _yield_farm_to_activity(self, *a, **kw): pass
        def _nav_step_target(self, mid, fx, fy, tx, ty, min_dist=48.0): return (tx, ty)
        def _desync_dash_ready(self, *a, **kw): return False
        def _desync_mark_dashed(self, *a, **kw): pass

    h = _DummyHelper()
    sl = _DummySlot()
    h.handle_dungeon_state_7f("g1_s1", {"map_id": 210, "linh_khi": 380, "flags": [], "fox_xy": None})
    h.handle_dungeon_event("g1_s1", {"kind": "boss_down", "text": "Hư Thiên Liệt Ma đã ngã"})
    now = time.monotonic()
    h._tick_dungeon_slot("g1_s1", sl, 5000.0, 5000.0, now)
    assert h._dungeon_state[210]["phase"] != "OPEN_FINAL_CHEST", "Phải khóa cứng Rương Bảo Phẩm khi chưa đủ 500 điểm!"

    h.handle_dungeon_state_7f("g1_s1", {"map_id": 210, "linh_khi": 500, "flags": [], "fox_xy": None})
    h._tick_dungeon_slot("g1_s1", sl, 5000.0, 5000.0, now + 0.5)
    assert h._dungeon_state[210]["phase"] == "OPEN_FINAL_CHEST", f"Đủ 500đ phải mở rương cuối, got {h._dungeon_state[210]['phase']}"

    h.handle_dungeon_event("g1_s1", {"kind": "final_chest_opened", "text": "Rương cơ duyên Bảo phẩm (589 linh khí)."})
    h._tick_dungeon_slot("g1_s1", sl, 16864.0, 8032.0, now + 10.0)
    assert h._dungeon_state[210]["phase"] == "EXIT_WAIT"
    assert not sl.sent, "Chưa đủ 10 phút không được gửi lệnh thoát!"
    h._tick_dungeon_slot("g1_s1", sl, 16864.0, 8032.0, now + 605.0)
    assert bytes.fromhex("15df0100") in sl.sent and b"\x1e" in sl.sent, f"Đủ 10p phải gửi lệnh rời cổng: {sl.sent}"


def test_25_bazaar_icon_classifier_and_hdb_restore_0x80() -> None:
    """Kiểm chứng bộ phân loại 9 hạng mục Icon Sạp (bỏ qua ef_gear_*) + lọc user 0x80 vs tool 0x80 (v7.111)."""
    from modules.market_scanner import _classify_bazaar_icon, _pretty_icon_name

    # 1) Bỏ qua 100% trang bị thường ef_gear_* và Linh Văn thường (ef_lv_* không có _do_)
    assert _classify_bazaar_icon("Icons/ef_gear_b_binhkhi_cham_3_pham") is None
    assert _classify_bazaar_icon("Icons/ef_gear_b_hanglien_4_pham") is None
    assert _classify_bazaar_icon("Icons/ef_lv_hut_huyet") is None
    assert _classify_bazaar_icon("Icons/ef_lv_no_sau") is None
    assert _classify_bazaar_icon("Icons/ef_lv_chi_mang") is None
    # 2) Phân loại chính xác các hạng mục unique / hiếm
    assert _classify_bazaar_icon("Icons/ef_lv_do_thien_ly_hanh_van") == "red_rune"
    assert _pretty_icon_name("Icons/ef_lv_do_thien_ly_hanh_van") == "Thien Ly Hanh Van"
    assert _classify_bazaar_icon("Icons/ef_item_do_nghich_menh_lien") == "red_gear"
    assert _classify_bazaar_icon("Icons/ef_item_thu_dan_bach_trach_au_thu") == "beast_egg"
    assert _classify_bazaar_icon("Icons/ef_egg_bach_long_ma") == "beast_egg"
    assert _classify_bazaar_icon("Icons/ef_item_gc_essence_hoa_thuong") == "essence_top"
    assert _classify_bazaar_icon("Icons/ef_item_gc_essence_hoa_trung") is None  # chỉ lấy Thượng
    assert _classify_bazaar_icon("Icons/ef_item_gc_rune_kim_cuong_thuong") == "rune_top"
    assert _classify_bazaar_icon("Icons/ef_item_uyen_tinh") == "craft_rare"
    assert _classify_bazaar_icon("Icons/ef_tk_dao_van_thuong") == "tien_khu"
    assert _classify_bazaar_icon("Icons/ef_item_quy_khu_tran_chau") == "na_boss_mat"
    assert _classify_bazaar_icon("Icons/ef_item_tc_thien_co_luan_hoi_ban") == "treasure_herb"
    assert _classify_bazaar_icon("Icons/ef_herb_u_diem_hoa_bn") == "treasure_herb"
    assert _pretty_icon_name("Icons/ef_item_do_nghich_menh_lien") == "Nghich Menh Lien"


def test_26_grouped_hdb_ct_good_item_alerts() -> None:
    """Thông báo đồ ngon HBĐ & Chợ Trời phải gộp thành đúng 2 trường ('mkt_good_hdb', 'mkt_good_ct') và stack theo số lượng."""
    from types import SimpleNamespace
    from modules.market_scanner import MarketScannerModule

    alerts: List[tuple] = []
    ms = SimpleNamespace(
        context=SimpleNamespace(log=lambda *a, **kw: None, get_open_slots=lambda: []),
        cfg={
            "watchlist": [],
            "watch_red_runes": False,
            "autobuy_red_runes": False,
            "bazaar_min_hdb_price": 200_000,
            "bazaar_min_disc_pct": 25,
            "bazaar_icon_cats": ["red_rune", "beast_egg"],
        },
        _item_names={21001: "Huyết Ngọc Giới", 7710: "Thiên Lý Hành Vân", 5301: "Cổ Anh Tàn Hồn"},
        _name_to_id={},
        _seen_stall_lids=set(),
        _bought_lids=set(),
        _pending_buy={},
        _slot_lt={},
        _price_by_id={5301: 400_000},
        _gear_filters=[
            {"id": "r1", "name": "Giá trần 100K", "enabled": True, "max_price": 100_000, "all_c5": False, "min_c5_count": 0, "groups": []}
        ],
        _bazaar_alerted=set(),
        _bazaar_scanned_ts={},
        _bazaar_fail_ts={},
        _bazaar_pending_close={},
        _bazaar_walk_active=False,
        _bazaar_scan_slot_key="",
        _bazaar_walk_cur_sid=None,
        _bazaar_scan_done_cnt=0,
        _bazaar_scan_total_cnt=0,
        _bazaar_scan_hits=0,
        _bazaar_icon_alerted=set(),
        _bazaar_stalls={
            3: {"seller": "ShopA", "icons": ["Icons/ef_item_lv_thien_ly", "Icons/ef_egg_bach_trach"]},
        },
        market_alert_triggered=SimpleNamespace(emit=lambda *a: alerts.append(a)),
        _append_hit_row=lambda *a, **kw: None,
        _autobuy_miss_seen=set(),
        _append_autobuy_history=lambda *a, **kw: None,
        _get_my_account_names=lambda: set(),
    )

    # 1) HBĐ: 2 món khớp Lọc Đồ -> chỉ 1 thông báo gộp 'mkt_good_hdb' với count=2
    MarketScannerModule.update_stall_listings(
        ms,
        [
            {"listing_id": 3001, "item_id": 21001, "price": 50_000, "flag": 0, "meta": "B0_0..102:5:15"},
            {"listing_id": 3002, "item_id": 21001, "price": 60_000, "flag": 0, "meta": "B0_0..102:5:16"},
        ],
    )
    assert len(alerts) == 1, f"Expected 1 grouped HBĐ alert, got {alerts}"
    assert alerts[0][0] == "mkt_good_hdb" and alerts[0][4] == 2, f"Bad HBĐ alert payload: {alerts[0]}"

    # 2) CT (Chi tiết sạp): 2 món ngon trong 1 sạp -> chỉ 1 thông báo gộp 'mkt_good_ct' với count=2
    MarketScannerModule.handle_bazaar_stall_detail(
        ms,
        "G1S1",
        {
            "stall_id": 5,
            "seller": "ShopB",
            "items": [
                {"lid": 4001, "item_id": 7710, "name": "Thiên Lý Hành Vân", "qty": 1, "price": 500_000, "extra": "U91_0_2097152_0~0.0."},
                {"lid": 4002, "item_id": 5301, "name": "Cổ Anh Tàn Hồn", "qty": 1, "price": 250_000, "extra": ""},
            ],
        },
    )
    assert len(alerts) == 2, f"Expected 1 grouped CT stall alert, got {alerts}"
    assert alerts[1][0] == "mkt_good_ct" and alerts[1][4] == 2, f"Bad CT stall alert payload: {alerts[1]}"


def test_27_market_filled_0x51_and_my_stall_0x81_02() -> None:
    """Kiểm tra giải mã RECV 0x51 khớp lệnh (kể cả SL 1 chữ số) và RECV 0x81 02 đồ đã bán trên sạp cá nhân."""
    from packet_decoder import PacketDecoder

    dec = PacketDecoder()
    # 1) Real RECV 0x51 from ws_Megumi_G1S1_20261229_034735.json #3343.0 (qty='1' single digit!)
    pkt_51 = bytes.fromhex(
        "510254017365727665722e65786368616e67655f736572766963652e66696c6c65642e686f616e5f62616f5f6461695f646f69"
        "0331034de1baa36e682054e1baa16f2048c3b361205468e1baa163680333313734373902"
    )
    res_51 = dec.process_packet("G1S2", "RECV", pkt_51)
    pns = res_51.get("personal_notices") or []
    assert len(pns) == 1 and pns[0]["category"] == "market", f"Expected market personal notice, got {pns}"
    assert "×1" in pns[0]["msg"] and "Mảnh Tạo Hóa Thạch" in pns[0]["msg"] and "317.479 LT" in pns[0]["msg"], (
        f"Unexpected 0x51 market fill msg: {pns[0]['msg']}"
    )

    # 2) Real RECV 0x81 02 sold item (U8 Huyết Nguyệt Vô Thân Y, 6.000.000 LT, status=1 unclaimed) from CS11 capture
    pkt_81_02 = bytes.fromhex(
        "810214a09c01a8b78c0601b6e40bc4ea025555385f305f363239313435365f307e423137302f31332f382f3132373a31352f2d2f30"
        "7e302e332e2e3131313a353a38352b3131303a353a38382b3131373a353a33342b3131393a353a32392b3132373a353a3339"
        "80b6dc0500babc9bb30dba8ebbb30d0180d30ec0fc1500b8d89bb30db8d89bb30d00c0fc15"
    )
    res_81 = dec.process_packet("G1S2", "RECV", pkt_81_02)
    my_st = res_81.get("my_stall_listings") or []
    assert len(my_st) == 1, f"Expected 1 my_stall listing, got {my_st}"
    it0 = my_st[0]
    assert it0["listing_id"] == 96539 and it0["item_id"] == 23202, f"Bad ids: {it0}"
    assert it0["price"] == 6_000_000 and it0["status"] == 1 and it0["unclaimed"] is True, f"Bad status/price: {it0}"
    assert "Huyết Nguyệt Vô Thân Y" in it0["name"], f"Expected unique name U8, got {it0['name']}"


def test_28_stand_still_boss_skill_spam_and_khai_khau_master() -> None:
    """Chế độ Đứng im phải nhận diện Boss dạng dict (không KeyError) & kích hoạt spam skill; Công tắc tổng Khai Khẩu phải khóa sạch."""
    from types import SimpleNamespace
    from modules.auto.boss_combat import AutoBossCombatMixin
    from modules.auto.party_follow import PartyFollowMixin

    tapped_keys: List[str] = []
    released = []
    fake_slot = SimpleNamespace(
        is_open=True,
        is_fishing_active=False,
        release_all_move_keys=lambda: released.append(True),
        tap_skill_key_bg=lambda k: tapped_keys.append(k),
    )
    sc = {"dodge_boss": True, "boss_style": "stand_still", "spam_skill": False}
    helper = SimpleNamespace(
        _slot_cfg=lambda sk: sc,
        _boss_moving={"G1S2": True},
        _boss_auto_engaged=set(),
        _boss_active_slots=set(),
        _get_live_boss_targets=lambda sk, fx, fy, now, max_dist=2000.0: [{"x": 500.0, "y": 500.0, "dist": 200.0}],
        _yield_farm_to_activity=lambda *a, **kw: None,
        is_boss_dodge_master_enabled=lambda: True,
        _skill_spam_next_ts={},
        _skill_spam_idx={},
        _follower_channeling_until={},
        _boss_freeze_until={},
        _parse_slot_key=lambda sk: (0, 1),
        _get_slot_widget=lambda g, s: fake_slot,
        _slot_char={"G1S2": SimpleNamespace(tier=4, hp=5000, map_id=45)},
    )
    ok = AutoBossCombatMixin._tick_boss_dodge_slot(helper, "G1S2", fake_slot, 300.0, 500.0, 100.0, True, False)
    assert ok is True and "G1S2" in helper._boss_active_slots, "stand_still must activate boss slot when Boss is within 1400px"
    assert released, "stand_still must release move keys if previously moving"
    PartyFollowMixin._tick_skill_spammer(helper, {"G1S2": sc}, 100.0)
    assert tapped_keys == ["1"], f"stand_still near Boss must spam skill keys, got {tapped_keys}"


def test_29_tien_khu_radar_bo_0x96_gear_0x47_and_skip_covat() -> None:
    """Kiểm tra giải mã 0x47 (vũ khí bậc + thú cưỡi), 0x96 (vòng Bo) và bỏ qua covat:/vat: vô dụng ở 0x97."""
    from packet_decoder import PacketDecoder

    dec = PacketDecoder()
    # 1) Real RECV 0x47 (pid=38650: pb_kiem_3_pham + can_dau_van)
    pkt_47 = (
        bytes.fromhex("47f4db040f54752073c4a92076c3b42064616e68020c18080232")
        + b"nt_kim_long;nt_kim_long;pb_kiem_3_pham;can_dau_van;long_vu"
    )
    res_47 = dec.process_packet("G1S1", "RECV", pkt_47)
    gears = res_47.get("pvp_player_gear") or []
    assert len(gears) == 1, f"Expected 1 gear entry, got {gears}"
    assert gears[0]["pid"] == 38650 and gears[0]["weapon"] == "Kiếm B3" and gears[0]["mount"] == "Cân Đẩu Vân", (
        f"Unexpected 0x47 parse: {gears[0]}"
    )

    # 2) Real RECV 0x97 containing chest:tien_dien + covat:7107 -> keeps chest_high, skips covat
    pkt_97 = bytes.fromhex(
        "97f4b0bb8b80c0380104"
        "0f902ff01f01000f63686573743a7469656e5f6469656e00000000"
        "17d006d00b01000a636f7661743a3731303700000000"
    )
    res_97 = dec.process_packet("G1S1", "RECV", pkt_97)
    objs = (res_97.get("tien_khu_objects") or {}).get("items") or []
    assert len(objs) == 1 and objs[0]["cat"] == "chest_high", f"Expected only chest_high (covat skipped), got {objs}"

    # 3) RECV 0x96 sub=0x02 (đang xếp hàng ở Thành, len=110 > 80) & sub=0x06 (tổng kết) phải báo tien_khu_inactive=True, KHÔNG bật tien_khu_active!
    pkt_96_queue = bytes([0x96, 0x02]) + b"\x00" * 108
    res_q = dec.process_packet("G1S1", "RECV", pkt_96_queue)
    assert res_q["tien_khu_active"] is False and res_q["tien_khu_inactive"] is True, f"Queue 0x96 02 must be inactive: {res_q}"
    pkt_96_end = bytes([0x96, 0x06]) + b"\x00" * 120
    res_e = dec.process_packet("G1S1", "RECV", pkt_96_end)
    assert res_e["tien_khu_active"] is False and res_e["tien_khu_inactive"] is True, f"End 0x96 06 must be inactive: {res_e}"


def test_30_ignore_own_stalls_and_parse_0x73_05_history() -> None:
    """Không bao giờ báo sạp của chính acc mình (HBĐ & Chợ Trời) + giải mã đúng RECV 0x73 05 (Lịch sử HBĐ)."""
    from types import SimpleNamespace
    from packet_decoder import PacketDecoder
    from modules.market_scanner import MarketScannerModule

    # 1) Bỏ qua sạp Chợ Trời của chính acc mình (MintTea) & listing HBĐ của chính acc mình (lid=90103)
    alerts: List[tuple] = []
    ms = SimpleNamespace(
        context=SimpleNamespace(
            log=lambda *a, **kw: None,
            get_groups=lambda: [SimpleNamespace(slots=[SimpleNamespace(display_name="Megumi"), SimpleNamespace(display_name="MintTea")])],
        ),
        cfg={"watchlist": [], "watch_red_runes": True, "autobuy_red_runes": False, "bazaar_min_hdb_price": 200_000, "bazaar_min_disc_pct": 25},
        _item_names={7704: "Kính Hoa Phản Chiếu", 5301: "Cổ Anh Tàn Hồn"},
        _name_to_id={},
        _seen_stall_lids=set(),
        _bought_lids=set(),
        _pending_buy={},
        _slot_lt={},
        _price_by_id={5301: 500_000},
        _gear_filters=[],
        _my_hdb_lids=set(),
        _bazaar_alerted=set(),
        _bazaar_scanned_ts={},
        _bazaar_fail_ts={},
        _bazaar_pending_close={},
        _bazaar_walk_active=False,
        _bazaar_scan_slot_key="",
        _bazaar_walk_cur_sid=None,
        _bazaar_scan_done_cnt=0,
        _bazaar_scan_total_cnt=0,
        _bazaar_scan_hits=0,
        market_alert_triggered=SimpleNamespace(emit=lambda *a: alerts.append(a)),
        _append_hit_row=lambda *a, **kw: None,
        _autobuy_miss_seen=set(),
        _append_autobuy_history=lambda *a, **kw: None,
        _get_my_account_names=lambda: set(),
    )
    ms._get_my_account_names = lambda: MarketScannerModule._get_my_account_names(ms)
    MarketScannerModule.record_my_hdb_listings(ms, [{"listing_id": 82761, "item_id": 7704}])
    MarketScannerModule.update_stall_listings(ms, [{"listing_id": 82761, "item_id": 7704, "price": 500_000, "flag": 0, "meta": "U4_0"}])
    MarketScannerModule.handle_bazaar_stall_detail(
        ms,
        "G1S1",
        {"stall_id": 2, "seller": "MintTea", "items": [{"lid": 1, "item_id": 5301, "name": "Cổ Anh Tàn Hồn", "qty": 1, "price": 100_000, "extra": ""}]},
    )
    assert len(alerts) == 0, f"Must NEVER alert on own HDB listing or own Bazaar stall, got {alerts}"

    # 2) Giải mã RECV 0x73 05 (1 giao dịch bán x6 item 6200 giá 62.988 LT từ gói thật Megumi #118.4)
    dec = PacketDecoder()
    pkt_73_05 = bytes.fromhex("730501f6859cb30d0000f060000c98d807009c3100")
    res_h = dec.process_packet("G1S1", "RECV", pkt_73_05)
    mh = res_h.get("market_history") or []
    assert len(mh) == 1 and mh[0]["side"] == "sell" and mh[0]["item_id"] == 6200 and mh[0]["qty"] == 6 and mh[0]["total_price"] == 62988, (
        f"Unexpected 0x73 05 parse: {mh}"
    )


ALL_TESTS = [
    test_01_kpm2_map76_wall_detour_and_rift_choice,
    test_02_kpm2_los_corner_clearance_and_snap,
    test_03_kpm2_map5_rifts_reachable,
    test_04_packet_0x1e_diem_vuc_alert_only_no_khai_khau,
    test_05_packet_0x7b_thuong_gioi_real_channel,
    test_06_packet_0x7f_syncs_dungeon_map_id,
    test_07_packet_0x11_and_0x51_update_channel,
    test_08_packet_0x49_0x46_filters_summoned_beast_boss,
    test_09_packet_0x7b_map_event_completion_120pts,
    test_10_packet_0x49_real_capture_boss_spawns,
    test_11_gear_filter_engine_composable,
    test_12_knowledge_2hop_routes_and_doors,
    test_13_storage_atomic_corrupt_backup_and_prune,
    test_14_diag_log_suppressed_rate_limit,
    test_15_all_in_dash_charge_invariants,
    test_16_wild_beast_persistent_ignore,
    test_17_uyen_khich_channel_strict_no_cross_channel,
    test_18_fishing_mg_recorder_4layer_session,
    test_19_market_autobuy_safety_and_prices,
    test_20_fishing_mg_cv_solvers_synthetic,
    test_21_compute_worker_coalescing_and_nav_prefetch,
    test_22_gear_card_and_hdb_locate_0x80,
    test_23_boss_loot_demo_filter_0x4e,
    test_24_dungeon_7phase_500pt_lock_and_4minigames,
    test_25_bazaar_icon_classifier_and_hdb_restore_0x80,
    test_26_grouped_hdb_ct_good_item_alerts,
    test_27_market_filled_0x51_and_my_stall_0x81_02,
    test_28_stand_still_boss_skill_spam_and_khai_khau_master,
    test_29_tien_khu_radar_bo_0x96_gear_0x47_and_skip_covat,
    test_30_ignore_own_stalls_and_parse_0x73_05_history,
]


def run_all_behavior_tests() -> List[str]:
    errors: List[str] = []
    for fn in ALL_TESTS:
        try:
            fn()
        except Exception as exc:
            errors.append(f"BEHAVIOR FAIL {fn.__name__}: {type(exc).__name__}: {exc}")
    print(f"[5/5] Behavioral Unit Tests: {len(ALL_TESTS) - len(errors)}/{len(ALL_TESTS)} passed, {len(errors)} errors")
    return errors


if __name__ == "__main__":
    errs = run_all_behavior_tests()
    if errs:
        for e in errs:
            print("  ERROR:", e)
        raise SystemExit(1)
    raise SystemExit(0)
