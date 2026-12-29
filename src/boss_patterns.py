"""
Boss Pattern Database (Single Source of Truth) cho TuTienManager.

Cấu trúc phân tầng rõ ràng để mọi chức năng (Né Boss, Kiting Boss, Về Boss,
Cảnh báo Tuyệt Sát, hoặc các module mới về sau) đều có thể truy vấn trực tiếp:
  1. COMMON_BOSS_RULES : Quy tắc CHUNG áp dụng cho mọi Boss trong game.
  2. MECH_DATABASE     : Từ điển toàn bộ cơ chế (mech_id) từ RECV 0x5a.
  3. BOSS_PATTERNS     : Hồ sơ RIÊNG & LƯU Ý thực chiến từng Boss (Uyên / Thượng Giới / Hạ Giới / Thế Giới).
  4. API khai thác     : get_boss_pattern(), get_kite_profile(), get_mech_info(),
                         get_all_summon_kinds(), list_boss_patterns().
"""

from typing import Any, Dict, List, Optional, Set, Tuple

# ==============================================================================
# 1. QUY TẮC CHUNG (COMMON) — ÁP DỤNG MẶC ĐỊNH CHO MỌI BOSS
# ==============================================================================
COMMON_BOSS_RULES: Dict[str, Any] = {
    "dodge": {
        "safe_zone_flags": (2, 4),        # 2=vòng/quạt/dải bóng an toàn, 4=vòng đứng chung (soak)
        "safe_spot_max_dist": 1200.0,     # Tầm tối đa chạy tới vòng sáng an toàn (sửa lỗi Megumi Kiting > 480px không né!)
        "freeze_flag": 3,                 # 3=vùng cấm di chuyển -> khóa đứng yên tuyệt đối
        "lethal_ult_beam_pad": 34.0,      # Biên an toàn cộng thêm cho tuyệt sát dải thẳng (flag_safe=1, style=3)
        "lethal_ult_circle_max_r1": 260.0,# Vùng tròn tuyệt sát flag_safe=1 không có vòng sáng (r1 <= 260px) -> né ra ngoài
        "narrow_ring_r2_max": 105.0,      # Nhẫn (style=2) có lõi trong r2 <= 105px -> ưu tiên thoát RA NGOÀI r1
        "delayed_echo_dur_min": 3.0,      # AoE hẹn giờ nổ chậm (dur >= 3.0s, không phải vũng cháy) -> né trong 1.65s cuối
        "delayed_echo_window_sec": 1.65,
        "gravity_pull_r1_min": 320.0,     # Vòng hút >= 320px kèm lõi <= 60px đồng tâm -> Dash thoát > 210px
        "gravity_core_r1_max": 60.0,
        "gravity_escape_r": 210.0,
        "multi_cone_count": 3,            # >= 3 hình quạt (style=1) cùng lúc -> kích Shift Dash thoát ngoài r1+60px
        "portal_danger_pad": 340.0,       # Tránh né/Dash văng vào cổng chuyển map
    },
    "kiting": {
        "base_margin_px": 75.0,           # safe_min_r = reach + 75 + extra_kite_pad
        "orbit_band_px": 95.0,            # safe_max_r = max(safe_min_r + 95, 240 + extra_kite_pad)
        "min_safe_max_px": 240.0,
        "retreat_angle_deg": 135.0,       # Lùi chéo 135° khi Boss áp sát vào dưới safe_min_r
        "dash_trigger_margin_px": 35.0,   # Boss áp vào < reach + 35 (+ extra_kite_pad) -> kích Shift Dash lùi
    },
    "targeting": {
        "detect_range_px": 2000.0,        # Tầm phát hiện Boss bình thường
        "engage_range_px": 1300.0,        # Tầm tự xác nhận tham gia đánh Boss
        "leash_range_px": 3200.0,         # Tầm giữ bám & tự chạy quay lại Boss sau khi né xa
        "combat_priority_range_px": 1400.0,  # Tầm ưu tiên Boss > Sự kiện / Farm
        "death_return_range_px": 1900.0,  # Tầm nhận diện đang đánh Boss khi tử vong (Về Boss)
        "return_search_range_px": 6000.0, # Tầm quét tìm lại Boss trên map khi đang chạy Về Boss
    },
}

# ==============================================================================
# 2. TỪ ĐIỂN CƠ CHẾ (MECH_ID từ RECV 0x5a boss_na.mech_warn / uyen_boss.roar)
# ==============================================================================
MECH_DATABASE: Dict[int, Dict[str, str]] = {
    1:  {"name": "Cương Phong Đẩy",       "hint": "Đứng vào Định Phong Ấn!",                       "action": "stand_anchor"},
    2:  {"name": "Thuấn Di Ấn (Bom vòng đỏ)", "hint": "Tách nhau mỗi người 1 góc, Dash thoát vòng 120px!", "action": "spread_bomb"},
    3:  {"name": "Côn Bằng Giáng Thế",    "hint": "Boss bay lên trời — chạy xa khỏi cái bóng (>= 300px)!",  "action": "flee_air_shadow"},
    4:  {"name": "Ma Tạng Hồn Ấn",        "hint": "Né tia Ma Tạng & sóng nhẫn lan!",               "action": "dodge_waves"},
    6:  {"name": "Cốt Lung Thu Hẹp",      "hint": "Đứng TRONG lồng, ngoài lồng mất 8% HP/s!",      "action": "clamp_arena"},
    7:  {"name": "Ngự Thú Hống",          "hint": "Thu thú hoặc bước ra ngoài 240px!",             "action": "out_240"},
    9:  {"name": "Hư Không Hấp Lực",      "hint": "Phá Hấp Lực Hạch, tránh lõi!",                  "action": "dash_gravity"},
    11: {"name": "Hư Không Dư Chấn",      "hint": "Chiêu nổ lặp lại sau 6 giây tại vị trí cũ!",    "action": "delayed_echo"},
    12: {"name": "Hải Triều Đẩy",         "hint": "Nhặt Định Hải Châu, ra khỏi mắt xoáy!",         "action": "anti_knockback"},
    13: {"name": "Quy Khư Toàn",          "hint": "Bước ngược lực hút, tránh tâm xoáy!",           "action": "dash_gravity"},
    14: {"name": "Đoạt Vận",              "hint": "Giữ sống 15 giây khi mang Vận Mục!",            "action": "survive_mark"},
    40: {"name": "Lư Khuynh Chấn",        "hint": "Né vòng dậm & vũng dung nham!",                 "action": "dodge_slam"},
    41: {"name": "Hương Yên Trôi",        "hint": "Bước ngang khỏi dải khói!",                     "action": "sidestep_line"},
    42: {"name": "Lư Đỉnh Trấn",          "hint": "Tránh đoạn thẳng nối Boss và Lư hương!",        "action": "avoid_tether"},
    43: {"name": "Nộ Hống (Pha 2)",       "hint": "Boss cường hóa chiêu — cẩn thận dậm 2 lần!",    "action": "phase2_alert"},
}

# ==============================================================================
# 3. HỒ SƠ RIÊNG & LƯU Ý TỪNG BOSS (BOSS_PATTERNS)
#    Phân nhóm: "uyen" | "thuong_gioi" | "ha_gioi" | "the_gioi"
# ==============================================================================
BOSS_PATTERNS: Dict[int, Dict[str, Any]] = {
    # -------------------- NHÓM 1: BOSS UYÊN --------------------
    1064: {
        "boss_id": 1064,
        "name": "Uyên Hạch Độc Tôn",
        "category": "uyen",
        "map_id": 227,
        "reach_px": 80.0,
        "movement": {
            "stationary": True,
            "avg_speed": 0.0,
            "peak_speed": 0.0,
            "fast_dasher": False,
            "extra_kite_pad": 10.0,
        },
        "mechanics": [],
        "skills": [
            {"name": "Độc Vòng Uyên Hạch", "style": 2, "flag_safe": 0, "r1": 280, "r2": 70, "w": 0, "dur": 1.45,
             "note": "Vành khăn lõi hẹp 70px (< reach 80px) -> BẮT BUỘC thoát RA NGOÀI 280px, không chui vào tâm!"},
        ],
        "summons": [],
        "notes": [
            "Boss đứng cố định tại tâm phòng Uyên Hạch (Map 227, tọa độ ~1952, 1952).",
            "Kiting cực dễ: đứng ngoài vành đai 165–260px, khi ra vòng nhẫn 280/70 thì bước/Dash hẳn ra ngoài 305px.",
            "Sau khi hạ thưởng 90 Hồn Điểm; đứng yên 2 giây để rời Uyên Hạch.",
        ],
    },
    1063: {
        "boss_id": 1063,
        "name": "Bích Diễm Toan Nghê",
        "category": "uyen",
        "map_id": 80,
        "reach_px": 70.0,
        "movement": {
            "stationary": False,
            "avg_speed": 220.0,
            "peak_speed": 520.0,
            "fast_dasher": False,
            "extra_kite_pad": 0.0,
        },
        "mechanics": [40, 41, 42, 43],
        "skills": [
            {"name": "Lư Khuynh Chấn", "style": 0, "flag_safe": 0, "r1": 160, "r2": 0, "w": 0, "dur": 1.4,
             "note": "Vòng dậm + vũng dung nham; Pha 2 dậm 2 lần liên tiếp."},
            {"name": "Hương Yên Trôi", "style": 3, "flag_safe": 0, "r1": 360, "r2": 0, "w": 36, "dur": 1.2,
             "note": "Dải khói thẳng -> bước ngang vuông góc."},
            {"name": "Lư Đỉnh Trấn", "style": 3, "flag_safe": 0, "r1": 420, "r2": 0, "w": 28, "dur": 1.4,
             "note": "Dải lửa nối Boss và Lư hương -> tránh đường nối thẳng."},
        ],
        "summons": [],
        "notes": [
            "Thường xuất hiện ở kênh cao (Khu 24) nên chỉ bám tọa độ 10Hz (0x49+0x46), không tin tọa độ ô 0x58.",
            "Pha 2 (Nộ Hống mech.43) cường hóa chiêu dậm 2 lần — giữ Dash sẵn.",
        ],
    },
    1062: {
        "boss_id": 1062,
        "name": "Khích Nhãn Yêu",
        "category": "uyen",
        "map_id": -1,
        "reach_px": 60.0,
        "movement": {
            "stationary": False,
            "avg_speed": 200.0,
            "peak_speed": 450.0,
            "fast_dasher": False,
            "extra_kite_pad": 0.0,
        },
        "mechanics": [],
        "skills": [
            {"name": "Ánh Nhãn Quét", "style": 3, "flag_safe": 0, "r1": 360, "r2": 0, "w": 24, "dur": 1.1,
             "note": "Tia thẳng từ Boss -> né ngang."},
        ],
        "summons": [],
        "notes": [
            "Boss Pha 2 sự kiện Uyên Khích; hạ xong xuất hiện Rương Uyên Khích (tự bấm Enter mở, tránh bước vào Uyên Môn).",
        ],
    },

    # -------------------- NHÓM 2: 6 BOSS THƯỢNG GIỚI (NGUYÊN ANH) --------------------
    1040: {
        "boss_id": 1040,
        "name": "Côn Bằng Tàn Hồn",
        "category": "thuong_gioi",
        "map_id": 41,
        "reach_px": 48.0,
        "movement": {
            "stationary": False,
            "avg_speed": 353.0,
            "peak_speed": 1072.0,
            "fast_dasher": True,
            "extra_kite_pad": 25.0,
        },
        "mechanics": [1, 2, 3],
        "skills": [
            {"name": "Tia Phong Nhận", "style": 3, "flag_safe": 0, "r1": 420, "r2": 0, "w": 24, "dur": 1.2,
             "note": "Tia dài 420px bay nhanh."},
            {"name": "Quạt Vũ Dực", "style": 1, "flag_safe": 0, "r1": 140, "r2": 0, "w": 0, "dur": 1.2,
             "note": "Quạt rộng trước mặt Boss."},
            {"name": "Phong Bạo Liên Hoàn", "style": 0, "flag_safe": 0, "r1": 50, "r2": 0, "w": 0, "dur": 1.15,
             "note": "6 vòng 50px đặt theo vị trí người chơi, nổ nối tiếp cách nhau 0.1s (1.15s -> 1.65s)."},
            {"name": "Thuấn Di Ấn (Bay lên đáp xuống)", "style": 0, "flag_safe": 0, "r1": 120, "r2": 0, "w": 0, "dur": 0.85,
             "note": "Bay lên cao rồi đáp liên tiếp 4 vòng r1=120px (0.81–0.90s, cực nhanh -> kích Shift Dash thoát ngay!) + vòng đáp 150px (1.2s)."},
            {"name": "Cương Phong Đẩy (Định Phong Ấn)", "style": 0, "flag_safe": 2, "r1": 40, "r2": 0, "w": 0, "dur": 2.5,
             "note": "3–4 vòng sáng an toàn r1=40px (2 nhịp 2.5s -> 3.96s); né tia 420px sắp nổ trước rồi mới chạy vào vòng sáng."},
        ],
        "summons": [],
        "notes": [
            "Boss cơ động nhanh nhất (đỉnh 1.072 px/s) -> cộng thêm +25px khoảng đệm Kiting (safe_min_r = 148px).",
            "Chú ý mech.1 (đứng vào Định Phong Ấn) và mech.3 (đẩy lùi — tránh lưng tựa cổng map).",
        ],
    },
    1041: {
        "boss_id": 1041,
        "name": "Thần Tâm Ma Tạng",
        "category": "thuong_gioi",
        "map_id": 42,
        "reach_px": 56.0,
        "movement": {
            "stationary": False,
            "avg_speed": 210.0,
            "peak_speed": 480.0,
            "fast_dasher": False,
            "extra_kite_pad": 0.0,
        },
        "mechanics": [4, 6],
        "skills": [
            {"name": "Tia Ma Tạng", "style": 3, "flag_safe": 0, "r1": 320, "r2": 0, "w": 26, "dur": 1.15,
             "note": "Loạt tia dài 320px, rộng 26px."},
            {"name": "Sóng Nhẫn Ma Tạng", "style": 2, "flag_safe": 0, "r1": 200, "r2": 140, "w": 60, "dur": 0.9,
             "note": "Sóng nhẫn lan bề rộng 60px (140/80 -> 200/140) -> cho phép bước ngược vào lõi vừa nổ."},
            {"name": "Cốt Lung Thu Hẹp", "style": 0, "flag_safe": 0, "r1": 280, "r2": 0, "w": 0, "dur": 12.0,
             "note": "Pha 3 khóa lồng (mech.6) — tự động kẹp điểm né BÊN TRONG lồng, ra ngoài mất 8% HP/s."},
        ],
        "summons": [],
        "notes": [
            "Khi mech.6 kích hoạt, tuyệt đối không Dash ra ngoài bán kính Cốt Lung.",
        ],
    },
    1042: {
        "boss_id": 1042,
        "name": "Bạch Trạch Yêu Hoàng",
        "category": "thuong_gioi",
        "map_id": 45,
        "reach_px": 56.0,
        "movement": {
            "stationary": False,
            "avg_speed": 230.0,
            "peak_speed": 520.0,
            "fast_dasher": False,
            "extra_kite_pad": 0.0,
        },
        "mechanics": [7],
        "skills": [
            {"name": "Lục Phiến Yêu Phong", "style": 1, "flag_safe": 0, "r1": 200, "r2": 0, "w": 0, "dur": 1.1,
             "note": "6 cánh quạt 30° quanh Boss -> kích Shift Dash thoát ngoài 260px trong 1 nhịp."},
        ],
        "summons": [1048, 1049],  # Hồ Tướng, Hổ Tướng (1.56M HP)
        "notes": [
            "Khi mech.7 (Ngự Thú Hống) xuất hiện: đứng ngoài 240px hoặc thu linh thú.",
            "Lọc bỏ 2 yêu tướng triệu hồi Hồ Tướng (1048) & Hổ Tướng (1049) khỏi danh sách Boss thật.",
        ],
    },
    1043: {
        "boss_id": 1043,
        "name": "Hư Không Thôn Thiên Ma",
        "category": "thuong_gioi",
        "map_id": 43,
        "reach_px": 52.0,
        "movement": {
            "stationary": False,
            "avg_speed": 243.0,
            "peak_speed": 908.0,
            "fast_dasher": False,
            "extra_kite_pad": 10.0,
        },
        "mechanics": [9, 11],
        "skills": [
            {"name": "Tia Hư Không Đôi", "style": 3, "flag_safe": 0, "r1": 440, "r2": 0, "w": 26, "dur": 1.2,
             "note": "2 tia song song/chéo dài 440px."},
            {"name": "Liệt Không Điểm", "style": 0, "flag_safe": 0, "r1": 44, "r2": 0, "w": 0, "dur": 1.15,
             "note": "Vòng nổ nhỏ dưới chân."},
            {"name": "Hư Không Bạo Tạc", "style": 0, "flag_safe": 0, "r1": 160, "r2": 0, "w": 0, "dur": 1.9,
             "note": "Vòng nổ lớn 160px."},
            {"name": "Hư Không Hấp Lực", "style": 0, "flag_safe": 0, "r1": 360, "r2": 48, "w": 0, "dur": 1.5,
             "note": "Vòng hút 360px + lõi Hố Đen 48px -> Dash thoát ngược lực hút > 210px!"},
        ],
        "summons": [1050],  # Hấp Lực Hạch
        "notes": [
            "Pha 2 (mech.11 Hư Không Dư Chấn): mọi chiêu 0x59 tạo bản sao nổ lại sau +6.0s (dur=7.1–7.85s) -> tự gắn _run_away_window=1.65s.",
            "Lọc bỏ Hấp Lực Hạch (1050) khỏi danh sách Boss thật.",
        ],
    },
    1044: {
        "boss_id": 1044,
        "name": "Quy Khư Hải Hoàng",
        "category": "thuong_gioi",
        "map_id": 44,
        "reach_px": 50.0,
        "movement": {
            "stationary": False,
            "avg_speed": 220.0,
            "peak_speed": 500.0,
            "fast_dasher": False,
            "extra_kite_pad": 0.0,
        },
        "mechanics": [12, 13, 14],
        "skills": [
            {"name": "Băng Triều", "style": 2, "flag_safe": 0, "r1": 240, "r2": 90, "w": 0, "dur": 1.3,
             "note": "Nhẫn lõi hẹp 90px -> ưu tiên thoát RA NGOÀI 240px thay vì chui vào chân Boss."},
            {"name": "Hải Mâu", "style": 3, "flag_safe": 0, "r1": 340, "r2": 0, "w": 26, "dur": 1.2,
             "note": "Tia lao thẳng 340px."},
            {"name": "Thủy Bào", "style": 0, "flag_safe": 0, "r1": 35, "r2": 0, "w": 0, "dur": 1.6,
             "note": "Loạt bọt nước nhỏ rải sân."},
        ],
        "summons": [],
        "notes": [
            "Chú ý mech.12 (nhặt Định Hải Châu), mech.13 (Quy Khư Toàn hút xoáy), mech.14 (Đoạt Vận giữ sống 15s).",
        ],
    },
    1046: {
        "boss_id": 1046,
        "name": "Huyết Anh Lão Tổ",
        "category": "thuong_gioi",
        "map_id": 46,
        "reach_px": 58.0,
        "movement": {
            "stationary": False,
            "avg_speed": 215.0,
            "peak_speed": 460.0,
            "fast_dasher": False,
            "extra_kite_pad": 0.0,
        },
        "mechanics": [],
        "skills": [
            {"name": "Huyết Bộc Rải Sân", "style": 0, "flag_safe": 0, "r1": 55, "r2": 0, "w": 0, "dur": 1.2,
             "note": "Rải nhiều vòng AoE ngẫu nhiên cách Boss 1000–1800px (không dùng làm tâm Boss)."},
            {"name": "Huyết Hoàn", "style": 2, "flag_safe": 0, "r1": 240, "r2": 80, "w": 0, "dur": 1.4,
             "note": "Nhẫn quanh Boss -> ưu tiên thoát ngoài r1."},
        ],
        "summons": [1051],  # Huyết Anh Nguyên Anh (1.8M HP)
        "notes": [
            "Lọc bỏ phân thân Huyết Anh Nguyên Anh (1051) khỏi danh sách Boss thật.",
        ],
    },

    # -------------------- NHÓM 3: BOSS THẾ GIỚI / HẠ GIỚI / PHÓ BẢN ĐẶC THÙ --------------------
    1023: {
        "boss_id": 1023,
        "name": "Hộ Dược Yêu Vương",
        "category": "ha_gioi",
        "map_id": -1,
        "reach_px": 60.0,
        "movement": {"stationary": False, "avg_speed": 200.0, "peak_speed": 450.0, "fast_dasher": False, "extra_kite_pad": 0.0},
        "mechanics": [],
        "skills": [
            {"name": "Yêu Vương Quạt", "style": 1, "flag_safe": 0, "r1": 200, "r2": 0, "w": 0, "dur": 0.9,
             "note": "Quạt 200px nhanh."},
            {"name": "Yêu Vương Tia", "style": 3, "flag_safe": 0, "r1": 260, "r2": 0, "w": 18, "dur": 0.7,
             "note": "Tia thẳng 260px, rộng 18px."},
            {"name": "Mưa Linh Độc", "style": 0, "flag_safe": 0, "r1": 35, "r2": 0, "w": 0, "dur": 1.1,
             "note": "Mưa vòng nhỏ 35px quanh khu vực."},
        ],
        "summons": [],
        "notes": ["Boss sự kiện Hộ Dược Yêu Vương (4.24M HP), chiêu tốc độ nhanh 0.7–0.9s."],
    },
    979: {
        "boss_id": 979,
        "name": "Thanh Tiêu Tinh Long",
        "category": "the_gioi",
        "map_id": -1,
        "reach_px": 70.0,
        "movement": {"stationary": False, "avg_speed": 230.0, "peak_speed": 600.0, "fast_dasher": False, "extra_kite_pad": 10.0},
        "mechanics": [],
        "skills": [
            {"name": "Long Hồn Phá Thiên", "style": 3, "flag_safe": 1, "r1": 210, "r2": 0, "w": 36, "dur": 5.7,
             "note": "3 dải đường bóng rồng tuyệt sát (flag_safe=1, không vòng sáng) -> BẮT BUỘC bước/Dash ngang ra ngoài w+34px!"},
            {"name": "Tinh Hà Bàn Long", "style": 2, "flag_safe": 1, "r1": 360, "r2": 120, "w": 0, "dur": 5.0,
             "note": "Lách ra qua khe sáng giữa đầu và đuôi trước khi vòng khép."},
        ],
        "summons": [],
        "notes": ["Long Hồn Phá Thiên dùng flag_safe=1 style=3 (KHÔNG có flag_safe=2) — tuyệt đối không gán làm tâm Boss!"],
    },
    947: {
        "boss_id": 947,
        "name": "Long Uyên Hắc Long",
        "category": "the_gioi",
        "map_id": 17,
        "reach_px": 80.0,
        "movement": {"stationary": False, "avg_speed": 180.0, "peak_speed": 400.0, "fast_dasher": False, "extra_kite_pad": 0.0},
        "mechanics": [],
        "skills": [
            {"name": "Hắc Lân Vĩ Tảo", "style": 2, "flag_safe": 0, "r1": 270, "r2": 81, "w": 0, "dur": 1.75,
             "note": "Nhẫn lõi hẹp 81px -> thoát ngoài 270px."},
            {"name": "Hắc Long Diệt Thế", "style": 0, "flag_safe": 4, "r1": 90, "r2": 0, "w": 0, "dur": 6.0,
             "note": "Tuyệt sát đứng chung (flag_safe=4, tối đa 6 người) -> tự chạy vào vòng đứng chung."},
        ],
        "summons": [],
        "notes": ["Tuyệt sát xuyên mọi khiên/hồi sinh — bắt buộc đứng chung vòng soak (flag_safe=4)."],
    },
    1190: {
        "boss_id": 1190,
        "name": "Tuyết Kình",
        "category": "ha_gioi",
        "map_id": -1,
        "reach_px": 110.0,
        "movement": {"stationary": False, "avg_speed": 210.0, "peak_speed": 550.0, "fast_dasher": False, "extra_kite_pad": 15.0},
        "mechanics": [],
        "skills": [
            {"name": "Hải Khiếu Triều", "style": 1, "flag_safe": 0, "r1": 420, "r2": 0, "w": 0, "dur": 2.0,
             "note": "Quạt 80° dài 420px, hất văng 110px."},
            {"name": "Vạn Lưu Toàn Qua", "style": 0, "flag_safe": 0, "r1": 220, "r2": 0, "w": 0, "dur": 2.6,
             "note": "Hút 90px về phía Boss."},
        ],
        "summons": [],
        "notes": ["Tầm đánh thường rất dài (reach=110px) -> giữ Kiting tối thiểu 200px."],
    },
    1093: {
        "boss_id": 1093,
        "name": "Thiên Ma Lão Tổ (phân thân)",
        "category": "ha_gioi",
        "map_id": -1,
        "reach_px": 56.0,
        "movement": {"stationary": False, "avg_speed": 240.0, "peak_speed": 520.0, "fast_dasher": False, "extra_kite_pad": 0.0},
        "mechanics": [],
        "skills": [
            {"name": "Đa Phiến Ma Phong", "style": 1, "flag_safe": 0, "r1": 200, "r2": 0, "w": 0, "dur": 1.1,
             "note": "Chùm nhiều quạt 200px -> Shift Dash thoát ngoài 260px."},
            {"name": "Sóng Nhẫn Lan", "style": 2, "flag_safe": 0, "r1": 225, "r2": 170, "w": 56, "dur": 1.0,
             "note": "Sóng nhẫn lan 4 đợt (55 -> 110 -> 170 -> 225px)."},
        ],
        "summons": [],
        "notes": ["Kết hợp chùm quạt 200px và sóng nhẫn lan nhiều đợt."],
    },
    1099: {
        "boss_id": 1099,
        "name": "Tiên Ma Đồng Thể",
        "category": "ha_gioi",
        "map_id": -1,
        "reach_px": 46.0,
        "movement": {"stationary": False, "avg_speed": 220.0, "peak_speed": 500.0, "fast_dasher": False, "extra_kite_pad": 0.0},
        "mechanics": [],
        "skills": [
            {"name": "Sóng Nhẫn Lan 4 Đợt", "style": 2, "flag_safe": 0, "r1": 249, "r2": 194, "w": 55, "dur": 0.78,
             "note": "Sóng nhẫn bề rộng 55px lan 84->139->194->249px cách 0.35s -> bước/Dash ngược vào vùng vừa nổ xong!"},
            {"name": "Âm Dương Kiếm Khí", "style": 3, "flag_safe": 0, "r1": 280, "r2": 0, "w": 14, "dur": 0.65,
             "note": "5 tia thẳng dài 280px."},
        ],
        "summons": [],
        "notes": ["Sóng nhẫn bề rộng hẹp 55px (r1-r2 <= 80px) -> cho phép bước ngược vào trong lõi an toàn."],
    },
    1269: {
        "boss_id": 1269,
        "name": "Oán Kiếm Vương · Kim Đan",
        "category": "ha_gioi",
        "map_id": -1,
        "reach_px": 56.0,
        "movement": {"stationary": False, "avg_speed": 230.0, "peak_speed": 500.0, "fast_dasher": False, "extra_kite_pad": 0.0},
        "mechanics": [],
        "skills": [
            {"name": "Kiếm Trủng Tam Phong", "style": 0, "flag_safe": 2, "r1": 45, "r2": 0, "w": 0, "dur": 5.0,
             "note": "Tuyệt sát 3 đợt vòng sáng r1=45px nối tiếp cách 1.8s (5.0s -> 6.8s -> 8.6s)."},
            {"name": "Oán Kiếm Quạt", "style": 1, "flag_safe": 0, "r1": 200, "r2": 0, "w": 0, "dur": 0.85,
             "note": "Quạt 200px nhanh + mưa vòng 40px."},
        ],
        "summons": [],
        "notes": ["Tuyệt sát 3 đợt liên tiếp tương tự Địa Hỏa Tam Hoàn — đón đầu mép hướng đợt kế tiếp."],
    },
}


# ==============================================================================
# 4. API KHAI THÁC DỄ DÀNG CHO MỌI CHỨC NĂNG
# ==============================================================================

def get_mech_info(mech_id: int) -> Tuple[str, str]:
    """Trả về (tên_cơ_chế, gợi_ý) cho mech_id từ RECV 0x5a."""
    rec = MECH_DATABASE.get(int(mech_id or 0))
    if rec:
        return rec["name"], rec["hint"]
    return (f"Cơ chế #{mech_id}" if mech_id else "Cơ chế Boss", "")


def get_boss_pattern(boss_id: int, default_reach: float = 60.0, boss_name: str = "") -> Dict[str, Any]:
    """
    Trả về hồ sơ chuẩn của Boss theo boss_id.
    Nếu là Boss mới chưa ghi tay trong BOSS_PATTERNS -> tự tạo hồ sơ mặc định từ COMMON_BOSS_RULES!
    """
    bid = int(boss_id or 0)
    if bid in BOSS_PATTERNS:
        return BOSS_PATTERNS[bid]
    return {
        "boss_id": bid,
        "name": boss_name or (f"Boss #{bid}" if bid else "Boss"),
        "category": "general",
        "map_id": -1,
        "reach_px": float(default_reach or 60.0),
        "movement": {
            "stationary": False,
            "avg_speed": 200.0,
            "peak_speed": 450.0,
            "fast_dasher": False,
            "extra_kite_pad": 0.0,
        },
        "mechanics": [],
        "skills": [],
        "summons": [],
        "notes": [],
    }


def get_kite_profile(boss_id: int, fallback_reach: float = 60.0) -> Dict[str, Any]:
    """
    Tính sẵn toàn bộ thông số Kiting chuẩn cho 1 Boss (dùng trực tiếp trong AutoHelper):
      - reach, safe_min_r, safe_max_r, ideal_r, dash_trigger_r, stationary, fast_dasher
    """
    pat = get_boss_pattern(boss_id, default_reach=fallback_reach)
    mv = pat.get("movement") or {}
    kr = COMMON_BOSS_RULES["kiting"]
    reach = float(pat.get("reach_px") or fallback_reach or 60.0)
    extra_pad = float(mv.get("extra_kite_pad", 0.0) or 0.0)
    safe_min_r = reach + float(kr["base_margin_px"]) + extra_pad
    safe_max_r = max(safe_min_r + float(kr["orbit_band_px"]), float(kr["min_safe_max_px"]) + extra_pad)
    return {
        "reach": reach,
        "safe_min_r": safe_min_r,
        "safe_max_r": safe_max_r,
        "ideal_r": (safe_min_r + safe_max_r) * 0.5,
        "dash_trigger_r": reach + float(kr["dash_trigger_margin_px"]) + extra_pad,
        "stationary": bool(mv.get("stationary", False)),
        "fast_dasher": bool(mv.get("fast_dasher", False)),
    }


def get_all_summon_kinds() -> Set[int]:
    """Tổng hợp tự động mọi kind vật triệu hồi của Boss từ BOSS_PATTERNS + danh sách nền."""
    out: Set[int] = {1048, 1049, 1050, 1051, 1141}
    for pat in BOSS_PATTERNS.values():
        for sid in (pat.get("summons") or []):
            out.add(int(sid))
    return out


def list_boss_patterns(category: Optional[str] = None) -> List[Dict[str, Any]]:
    """Liệt kê danh sách Boss trong database (lọc tùy chọn theo category: 'uyen', 'thuong_gioi', 'ha_gioi', 'the_gioi')."""
    items = list(BOSS_PATTERNS.values())
    if category:
        items = [p for p in items if p.get("category") == category]
    return sorted(items, key=lambda p: (p.get("category", ""), p.get("boss_id", 0)))


# ==================== 5. TẦM ĐÁNH THƯỜNG THEO VŨ KHÍ (TỰ ĐỘNG TỪ GAME 0x5f & WIKI combat.json) ====================
# Trích xuất trực tiếp từ https://bathoangluc.online/wiki/data/combat.json:
# weapon_kind (0..9, -1=Tay không) -> {name, normal_range_px, mode ('melee'|'ranged')}
WEAPON_RANGE_DB: Dict[int, Dict[str, Any]] = {
    0: {"name": "Kiếm", "range": 46.0, "mode": "melee"},
    7: {"name": "Liêm", "range": 60.0, "mode": "melee"},
    1: {"name": "Đao", "range": 84.0, "mode": "melee"},
    -1: {"name": "Tay không", "range": 108.0, "mode": "melee"},
    5: {"name": "Quạt", "range": 190.0, "mode": "ranged"},
    2: {"name": "Trượng", "range": 210.0, "mode": "ranged"},
    4: {"name": "Cung", "range": 210.0, "mode": "ranged"},
    3: {"name": "Quyền", "range": 240.0, "mode": "ranged"},
    8: {"name": "Hồn Phiên", "range": 280.0, "mode": "ranged"},
    9: {"name": "Châm", "range": 280.0, "mode": "ranged"},
    6: {"name": "Bút", "range": 380.0, "mode": "ranged"},
}

# Bảng ánh xạ skill_id đặc thù của từng dòng binh khí (từ RECV 0x5f -> nhận diện tự động vũ khí đang cầm)
_WEAPON_SKILL_IDS: Dict[int, tuple] = {
    0: (1, 2, 3, 4, 7, 9, 101, 103, 104, 105, 107, 108, 110, 650, 651),
    1: (201, 202, 203, 204, 205, 206, 207, 208, 209, 210, 211, 212, 652, 653),
    2: (301, 303, 304, 305, 306, 308, 309, 311, 312, 315, 316, 317, 654, 655),
    3: (401, 403, 404, 405, 406, 407, 408, 409, 410, 411, 412, 413, 415, 416, 417, 418, 656, 657),
    4: (501, 505, 506, 508, 511, 512, 513, 515, 516, 517, 658, 659),
    5: (660, 661, 901, 902, 903, 904, 905, 906, 907, 909, 910, 911, 912, 917, 918, 920),
    6: (722, 723, 724, 725, 729, 730, 731, 732, 733, 734, 736, 739, 740, 741),
    7: (530, 531, 532, 533, 534, 535, 536, 537, 538, 539, 548, 549, 590, 592, 593),
    8: (550, 551, 552, 553, 554, 555, 556, 557, 558, 559, 568, 569, 596, 597, 598),
    9: (570, 571, 572, 573, 574, 575, 576, 577, 578, 579, 588, 589, 591, 594, 595),
}

# Đòn đánh thường (ĐỘC QUYỀN 100% của vũ khí chính đang cầm — công pháp phụ tu KHÔNG BAO GIỜ có đòn thường!)
NORMAL_ATTACK_TO_WEAPON: Dict[int, int] = {
    101: 0,  # Kiếm Chém
    201: 1,  # Chém (Đao)
    301: 2,  # Hàn Băng Tiễn (Trượng)
    401: 3,  # Thiết quyền (Quyền)
    501: 4,  # Bắn thường (Cung)
    901: 5,  # Phiến Phong (Quạt)
    739: 6,  # Điểm Mặc (Bút)
    530: 7,  # Huyết Nguyệt Trảm (Liêm)
    550: 8,  # Oan Hồn Phệ (Hồn Phiên)
    570: 9,  # Phi Châm (Châm)
}

SKILL_ID_TO_WEAPON: Dict[int, int] = {
    sid: w for w, sids in _WEAPON_SKILL_IDS.items() for sid in sids
}


# Bán kính thân (body_r, px) từ TÂM Boss ra MÉP THÂN Boss cho các Boss kích thước lớn.
# Game tính tầm chiêu đánh xa (vd Trượng/Cung 210px, Quạt 190px) từ nhân vật tới MÉP THÂN Boss -> cự ly tâm = weapon_range + body_r!
BOSS_BODY_RADIUS_OVERRIDES: Dict[int, float] = {
    1063: 110.0,  # Bích Diễm Toan Nghê (thân rất lớn, thực đo CS11 bắn trúng đều ở 317-340px tâm)
    979: 105.0,   # Thanh Tiêu Tinh Long (draw 2.7)
    1088: 105.0,  # Tử Tiêu Tinh Long (draw 2.7)
    949: 125.0,   # Huyền Tinh Chu Mẫu (reach 135)
    943: 95.0,    # Viêm Ngục Xích Long
    947: 95.0,    # Long Uyên Hắc Long
    1180: 95.0,   # Phệ Mạch Tinh Hống
    1041: 90.0,   # Thần Tâm Ma Tạng
    1075: 90.0,   # Trúc Đảo Huyền Quy
    1076: 90.0,   # Thôn Câu Niêm Vương
    1040: 75.0,   # Côn Bằng Tàn Hồn
    1042: 75.0,   # Bạch Trạch Yêu Hoàng
    1043: 75.0,   # Hư Không Thôn Thiên Ma
    1044: 75.0,   # Quy Khư Hải Hoàng
}


def get_boss_body_radius(boss_id: int = 0, boss_reach: float = 60.0) -> float:
    """Ước lượng bán kính thân (từ tâm ra mép thân Boss) để cộng vào tầm đánh vũ khí tầm xa."""
    if boss_id and boss_id in BOSS_BODY_RADIUS_OVERRIDES:
        return float(BOSS_BODY_RADIUS_OVERRIDES[boss_id])
    return max(58.0, min(125.0, float(boss_reach or 60.0) * 1.35))


def get_weapon_combat_band(
    weapon_kind: Optional[int],
    boss_reach: float = 60.0,
    boss_id: int = 0,
    forced_mode: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Tính vành đai đứng đánh Boss (min_r, ideal_r, max_r, stop_r):
    - Nếu có forced_mode ('melee' | 'ranged') do người dùng chọn thủ công -> ưu tiên tuyệt đối, bỏ qua tự nhận diện vũ khí!
    - Đánh gần ('melee'): giữ sát đủ trúng đòn thường + skill cận chiến (min=56, ideal=88, max=116px).
    - Đánh xa ('ranged'): giữ khoảng cách an toàn 420px + bán kính thân Boss (body_r).
    """
    body_r = get_boss_body_radius(boss_id=boss_id, boss_reach=boss_reach)
    if forced_mode == "melee":
        return {
            "name": "Cận chiến",
            "mode": "melee",
            "normal_range": 140.0,
            "body_r": 0.0,
            "min_r": 110.0,
            "ideal_r": 140.0,
            "max_r": 168.0,
            "stop_r": 185.0,
            "dash_min_r": 100.0,
            "dash_max_r": 190.0,
        }
    if forced_mode == "ranged":
        base_r = min(740.0, max(380.0, 420.0 + body_r))
        min_r = max(body_r + 220.0, base_r - 60.0)
        max_r = min(820.0, base_r + 70.0)
        return {
            "name": "Đánh xa",
            "mode": "ranged",
            "normal_range": 210.0,
            "body_r": body_r,
            "min_r": min_r,
            "ideal_r": base_r,
            "max_r": max_r,
            "stop_r": max_r + 20.0,
            "dash_min_r": min_r,
            "dash_max_r": max_r + 35.0,
        }
    if weapon_kind is None or weapon_kind not in WEAPON_RANGE_DB:
        # Mặc định an toàn trước khi nhận gói 0x5f đầu tiên
        base_r = 400.0 + body_r
        return {
            "name": "Mặc định",
            "mode": "ranged",
            "normal_range": 200.0,
            "body_r": body_r,
            "min_r": base_r - 60.0,
            "ideal_r": base_r,
            "max_r": base_r + 70.0,
            "stop_r": base_r + 90.0,
            "dash_min_r": base_r - 60.0,
            "dash_max_r": base_r + 90.0,
        }
    info = WEAPON_RANGE_DB[weapon_kind]
    nr = float(info["range"])
    mode = str(info["mode"])
    if mode == "melee":
        # CASE 1 — Cận chiến (GIỮ NGUYÊN): tâm lý tưởng ngay sát tầm đánh thường + buffer nhẹ (46->66px, 60->72px, 84->92px, 108->108px)
        ideal_r = max(62.0, min(110.0, nr + 8.0))
        min_r = max(42.0, ideal_r - 24.0)
        max_r = ideal_r + 28.0
        stop_r = max_r + 18.0
        return {
            "name": info["name"],
            "mode": "melee",
            "normal_range": nr,
            "body_r": 0.0,
            "min_r": min_r,
            "ideal_r": ideal_r,
            "max_r": max_r,
            "stop_r": stop_r,
            "dash_min_r": max(45.0, min_r),
            "dash_max_r": max_r + 20.0,
        }
    # CASE 2 — Đánh xa (v6.18): GẤP ĐÔI khoảng cách tới Boss (2 * weapon_range + body_r) + vùng đệm rộng để đứng yên hạn chế di chuyển!
    # Vd Cung/Trượng (210px): vs Boss Thượng Giới (body 75px) -> min=435, ideal=495, max=565px;
    #                         vs Toan Nghê (body 110px)       -> min=470, ideal=530, max=600px!
    #    Quạt (190px):        vs Boss Thượng Giới (body 75px) -> min=395, ideal=455, max=525px!
    ideal_r = min(740.0, max(380.0, nr * 2.0 + body_r))
    min_r = max(body_r + 220.0, ideal_r - 60.0)
    max_r = min(820.0, ideal_r + 70.0)
    stop_r = max_r + 20.0
    return {
        "name": info["name"],
        "mode": "ranged",
        "normal_range": nr,
        "body_r": body_r,
        "min_r": min_r,
        "ideal_r": ideal_r,
        "max_r": max_r,
        "stop_r": stop_r,
        "dash_min_r": min_r,
        "dash_max_r": max_r + 35.0,
    }
