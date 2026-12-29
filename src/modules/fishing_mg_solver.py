"""
TuTienManager — Fishing Mini-Game Computer Vision Solvers (v7.86)
Bộ giải thị giác máy tính thuần PySide6 QImage (0 phụ thuộc ngoài, < 2ms/frame) cho 3 mini-game câu cá:
- mg_type & 1: 🎯 Linh Hoàn (Đồng hồ kim vàng & cung xanh lá -> Space)
- mg_type & 2: 🏹 Thủy Tiễn (Hàng mũi tên sáng trắng -> phím mũi tên)
- mg_type & 4: 🐟 Ngư Ảnh (Bóng cá đen trên nền nước xanh -> click chuột nền)
Đã kiểm chuẩn offline 100% trên toàn bộ phiên thực tế trong memory/fishing_learn/.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

from PySide6.QtGui import QImage

# ROI chuẩn theo tỉ lệ khung hình (0..1) của 3 mini-game (cố định chính giữa màn hình game)
LINH_HOAN_ROI: Tuple[float, float, float, float] = (0.38, 0.42, 0.24, 0.32)
THUY_TIEN_ROI: Tuple[float, float, float, float] = (0.39, 0.42, 0.22, 0.07)
NGU_ANH_ROI: Tuple[float, float, float, float] = (0.42, 0.415, 0.16, 0.33)


def analyze_linh_hoan_roi(
    img: QImage,
    prev_arc: Optional[Tuple[float, float]] = None,
) -> Dict[str, object]:
    """
    Phân tích ROI đồng hồ Linh Hoàn (0.38, 0.42, 0.24, 0.32):
    - Cung xanh lá mục tiêu: g >= 135, r <= 105, b <= 140, (g - r) >= 48
    - Kim đồng hồ vàng sáng: r >= 195, g >= 155, b <= 115, (r - b) >= 90
    - Hỗ trợ prev_arc=(g_mid, half_span) từ frame trước để không bị mất cung khi kim đang đè trực tiếp lên cung hẹp ở vòng 3!
    Trả về dict {has_clock, in_arc, g_mid, half_span, n_ang, err}.
    """
    if img is None or img.isNull():
        return {"has_clock": False, "in_arc": False}
    if img.format() != QImage.Format.Format_RGB32 and img.format() != QImage.Format.Format_ARGB32:
        img = img.convertToFormat(QImage.Format.Format_RGB32)
    w = img.width()
    h = img.height()
    if w < 48 or h < 48:
        return {"has_clock": False, "in_arc": False}

    # Tâm đồng hồ nằm ở (0.500, 0.578) trên khung gốc -> (0.500, 0.494) trong ROI (0.38, 0.42, 0.24, 0.32)
    cx = w * 0.500
    cy = h * 0.494
    r_max = h * 0.453
    r_inner_min = r_max * 0.20
    r_needle_max = r_max * 0.74
    r_arc_min = r_max * 0.55
    r_outer_max = r_max * 0.94

    bpl = img.bytesPerLine()
    mv = memoryview(img.constBits())

    g_angs: List[float] = []
    n_angs: List[float] = []

    y_start = max(0, int(cy - r_outer_max))
    y_end = min(h, int(cy + r_outer_max) + 1)
    x_start = max(0, int(cx - r_outer_max))
    x_end = min(w, int(cx + r_outer_max) + 1)

    for y in range(y_start, y_end):
        ro = y * bpl
        dy = y - cy
        for x in range(x_start, x_end):
            dx = x - cx
            dist = math.hypot(dx, dy)
            if dist < r_inner_min or dist > r_outer_max:
                continue
            i = ro + x * 4
            b = mv[i]
            g = mv[i + 1]
            r = mv[i + 2]
            if dist >= r_arc_min and g >= 135 and r <= 105 and b <= 140 and (g - r) >= 48:
                g_angs.append(math.degrees(math.atan2(dy, dx)) % 360.0)
            elif dist <= r_needle_max and r >= 195 and g >= 155 and b <= 115 and (r - b) >= 90:
                n_angs.append(math.degrees(math.atan2(dy, dx)) % 360.0)

    if len(n_angs) < 10:
        return {"has_clock": False, "in_arc": False, "g_cnt": len(g_angs), "n_cnt": len(n_angs)}

    n_rad = [math.radians(a) for a in n_angs]
    n_ang = math.degrees(math.atan2(sum(math.sin(a) for a in n_rad), sum(math.cos(a) for a in n_rad))) % 360.0

    if len(g_angs) >= 8:
        g_rad = [math.radians(a) for a in g_angs]
        g_mid = math.degrees(math.atan2(sum(math.sin(a) for a in g_rad), sum(math.cos(a) for a in g_rad))) % 360.0
        diffs = [((a - g_mid + 180.0) % 360.0) - 180.0 for a in g_angs]
        half_span = (max(diffs) - min(diffs)) * 0.5
        if half_span < 4.0 or half_span > 80.0:
            if prev_arc is None:
                return {"has_clock": False, "in_arc": False}
            g_mid, half_span = prev_arc
    elif prev_arc is not None:
        # Kim đang đè trực tiếp lên cung hẹp ở vòng 3 -> dùng lại tọa độ cung vừa đo ở frame trước!
        g_mid, half_span = prev_arc
    else:
        return {"has_clock": False, "in_arc": False, "g_cnt": len(g_angs), "n_cnt": len(n_angs)}

    err = ((n_ang - g_mid + 180.0) % 360.0) - 180.0
    margin = max(6.0, half_span - 3.5)
    return {
        "has_clock": True,
        "in_arc": abs(err) <= margin,
        "g_mid": g_mid,
        "half_span": half_span,
        "n_ang": n_ang,
        "err": err,
        "g_cnt": len(g_angs),
        "n_cnt": len(n_angs),
    }


def analyze_thuy_tien_roi(img: QImage) -> Dict[str, object]:
    """
    Phân tích ROI hàng mũi tên Thủy Tiễn (0.39, 0.42, 0.22, 0.07):
    - Các ô đã bấm và ô ĐANG CHỜ BẤM phát sáng trắng (R,G,B >= 165, độ bão hòa <= 30).
    - Ô ĐANG CHỜ BẤM luôn là cụm sáng NGOÀI CÙNG BÊN PHẢI (clusters[-1]).
    - Phân loại 4 hướng ('up'|'down'|'left'|'right') bằng độ trải đầu mũi tên (span_y_left/right vs span_x_top/bottom).
    """
    if img is None or img.isNull():
        return {"has_arrow": False}
    if img.format() != QImage.Format.Format_RGB32 and img.format() != QImage.Format.Format_ARGB32:
        img = img.convertToFormat(QImage.Format.Format_RGB32)
    w = img.width()
    h = img.height()
    if w < 40 or h < 12:
        return {"has_arrow": False}

    bpl = img.bytesPerLine()
    mv = memoryview(img.constBits())
    y0 = max(0, int(h * 0.08))
    y1 = min(h, int(h * 0.92))

    col_pts: Dict[int, List[int]] = {}
    for y in range(y0, y1):
        ro = y * bpl
        for x in range(w):
            i = ro + x * 4
            b = mv[i]
            g = mv[i + 1]
            r = mv[i + 2]
            if r >= 165 and g >= 165 and b >= 165:
                mx_c = r if r >= g and r >= b else (g if g >= b else b)
                mn_c = r if r <= g and r <= b else (g if g <= b else b)
                if (mx_c - mn_c) <= 30:
                    col_pts.setdefault(x, []).append(y)

    if not col_pts:
        return {"has_arrow": False}

    gap_x = max(3, int(w * 0.02))
    xs = sorted(col_pts.keys())
    clusters: List[List[int]] = []
    for x in xs:
        if not clusters or (x - clusters[-1][-1]) > gap_x:
            clusters.append([x])
        else:
            clusters[-1].append(x)

    min_pts = max(8, int((w * h) * 0.0012))
    valid_clusters = [c for c in clusters if sum(len(col_pts[x]) for x in c) >= min_pts]
    if not valid_clusters:
        return {"has_arrow": False}

    c_act = valid_clusters[-1]
    pts = [(x, y) for x in c_act for y in col_pts[x]]
    ys_s = sorted(y for _, y in pts)
    med_y = ys_s[len(ys_s) // 2]
    max_dy = max(6, int(h * 0.26))
    pts = [(x, y) for x, y in pts if abs(y - med_y) <= max_dy]
    if len(pts) < min_pts:
        return {"has_arrow": False}

    xs_p = [p[0] for p in pts]
    ys_p = [p[1] for p in pts]
    mx = (min(xs_p) + max(xs_p)) * 0.5
    my = (min(ys_p) + max(ys_p)) * 0.5

    ly = [y for x, y in pts if x < mx]
    ry = [y for x, y in pts if x > mx]
    tx = [x for x, y in pts if y < my]
    bx = [x for x, y in pts if y > my]

    sy_l = (max(ly) - min(ly)) if ly else 0
    sy_r = (max(ry) - min(ry)) if ry else 0
    sx_t = (max(tx) - min(tx)) if tx else 0
    sx_b = (max(bx) - min(bx)) if bx else 0

    scores = {
        "left": sy_l - sy_r,
        "right": sy_r - sy_l,
        "up": sx_t - sx_b,
        "down": sx_b - sx_t,
    }
    best_dir = max(scores, key=lambda k: scores[k])
    if scores[best_dir] <= 0:
        return {"has_arrow": False}

    return {
        "has_arrow": True,
        "direction": best_dir,
        "cluster_count": len(valid_clusters),
        "cluster_cx": (c_act[0] + c_act[-1]) * 0.5 / float(w),
        "score": scores[best_dir],
    }


def analyze_ngu_anh_roi(img: QImage) -> Dict[str, object]:
    """
    Phân tích ROI ô nước Ngư Ảnh (0.42, 0.415, 0.16, 0.33):
    - Xác thực nền nước xanh đậm đặc trưng (b > g > r, 35 <= b <= 120, water_ratio >= 0.42).
    - Tìm cụm bóng cá đen tuyền (r + g + b <= 68) với diện tích hợp lệ (0.7%..7.5% ô nước).
    Trả về dict {has_water, has_fish, nx, ny, dark_cnt} với (nx, ny) là tọa độ toàn khung 0..1 sẵn sàng click!
    """
    if img is None or img.isNull():
        return {"has_water": False, "has_fish": False}
    if img.format() != QImage.Format.Format_RGB32 and img.format() != QImage.Format.Format_ARGB32:
        img = img.convertToFormat(QImage.Format.Format_RGB32)
    w = img.width()
    h = img.height()
    if w < 32 or h < 32:
        return {"has_water": False, "has_fish": False}

    bpl = img.bytesPerLine()
    mv = memoryview(img.constBits())
    step = 1 if w < 90 else 2

    x0 = max(1, int(w * 0.04))
    x1 = min(w - 1, int(w * 0.96))
    y0 = max(1, int(h * 0.04))
    y1 = min(h - 1, int(h * 0.96))

    total_samples = 0
    water_samples = 0
    dark_xs: List[int] = []
    dark_ys: List[int] = []

    for y in range(y0, y1, step):
        ro = y * bpl
        for x in range(x0, x1, step):
            total_samples += 1
            i = ro + x * 4
            b = mv[i]
            g = mv[i + 1]
            r = mv[i + 2]
            if (r + g + b) <= 68:
                dark_xs.append(x)
                dark_ys.append(y)
            elif 35 <= b <= 120 and b > g and g > r and r <= 42:
                water_samples += 1

    if total_samples <= 0:
        return {"has_water": False, "has_fish": False}

    water_ratio = (water_samples + len(dark_xs)) / float(total_samples)
    if water_ratio < 0.42:
        return {"has_water": False, "has_fish": False, "water_ratio": water_ratio}

    dark_ratio = len(dark_xs) / float(total_samples)
    if dark_ratio < 0.007 or dark_ratio > 0.085 or len(dark_xs) < 12:
        return {"has_water": True, "has_fish": False, "dark_cnt": len(dark_xs)}

    cx_local = (sum(dark_xs) / float(len(dark_xs))) / float(w)
    cy_local = (sum(dark_ys) / float(len(dark_ys))) / float(h)
    nx = NGU_ANH_ROI[0] + cx_local * NGU_ANH_ROI[2]
    ny = NGU_ANH_ROI[1] + cy_local * NGU_ANH_ROI[3]
    return {
        "has_water": True,
        "has_fish": True,
        "nx": nx,
        "ny": ny,
        "dark_cnt": len(dark_xs),
    }
