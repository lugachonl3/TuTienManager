from diag_logger import log_suppressed
from datetime import datetime
import math
import os
import random
import time
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QGridLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app_context import AppContext
from compute_worker import get_compute_worker
from diag_logger import diag_log
from feature_verifier import get_verifier
from modules.base_module import BaseModule
from modules import fishing_mg_solver as _mg_cv

_FISH_LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "memory", "logs")
_FISH_DBG_DIR = os.path.join(_FISH_LOG_DIR, "fishing_debug")
_FISH_LOG_DAY = ""
_FISH_LOG_FH = None


def _fish_log(msg: str) -> None:
    """Ghi nhật ký câu cá chuyên sâu (trạng thái + phán đoán hình ảnh CV) vào memory/logs/fishing_YYYYMMDD.log."""
    global _FISH_LOG_DAY, _FISH_LOG_FH
    try:
        os.makedirs(_FISH_LOG_DIR, exist_ok=True)
        today = datetime.now().strftime("%Y%m%d")
        if today != _FISH_LOG_DAY or _FISH_LOG_FH is None:
            if _FISH_LOG_FH is not None:
                try:
                    _FISH_LOG_FH.close()
                except Exception as _exc:
                    log_suppressed('fishing_helper._fish_log', _exc)
            _FISH_LOG_DAY = today
            _FISH_LOG_FH = open(os.path.join(_FISH_LOG_DIR, f"fishing_{today}.log"), "a", encoding="utf-8", buffering=1)
        ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        _FISH_LOG_FH.write(f"[{ts}] {msg}\n")
    except Exception as _exc:
        log_suppressed('fishing_helper._fish_log', _exc)


def _save_fishing_debug_img(img: Optional[QImage], slot_name: str, tag: str) -> str:
    """Lưu ảnh vùng ROI thanh kéo cá khi gặp lỗi (no_bar / hụt khi kéo), tự giữ tối đa 40 ảnh mới nhất."""
    if img is None or img.isNull():
        return ""
    try:
        os.makedirs(_FISH_DBG_DIR, exist_ok=True)
        safe_nm = "".join(c if c.isalnum() else "_" for c in slot_name)[:20] or "slot"
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        fname = f"{ts}_{safe_nm}_{tag}.png"
        fpath = os.path.join(_FISH_DBG_DIR, fname)
        img.save(fpath)
        files = sorted(
            [os.path.join(_FISH_DBG_DIR, f) for f in os.listdir(_FISH_DBG_DIR) if f.endswith(".png")],
            key=os.path.getmtime,
        )
        for old_p in files[:-40]:
            try:
                os.remove(old_p)
            except Exception as _exc:
                log_suppressed('fishing_helper._save_fishing_debug_img', _exc)
        return fname
    except Exception:
        return ""


def analyze_fishing_roi(img: QImage, prev_needle_x: Optional[float] = None) -> dict:
    """
    Phân tích ảnh ROI đáy-giữa khung game (RGB32) để nhận diện trạng thái câu cá:
    - orange_btn_hits: số điểm màu cam sáng ở nút bên phải ('Giật!' / 'Giữ Space để quăng' / 'Đang kéo...')
    - has_bar: True nếu thấy thanh kéo Đỏ–Xanh đen–Xanh lá–Xanh đen–Đỏ liền mạch
    - green_left, green_right, green_mid, bar_left, bar_right, needle_x: tọa độ pixel theo chiều ngang ROI
    """
    w = img.width()
    h = img.height()
    if w < 40 or h < 20:
        return {"orange_btn_hits": 0, "has_bar": False}

    bpl = img.bytesPerLine()
    ptr = img.constBits()
    mv = memoryview(ptr)

    # 1. Đếm điểm CAM RỰC SÁNG ở nút góc dưới-phải ('BẤM!' Hình 4 vs nút nâu trầm 'Chờ cá cắn' Hình 3)
    # Format_RGB32 trên Windows little-endian có thứ tự byte: [B, G, R, A]
    btn_x0 = int(w * 0.66)
    btn_y0 = int(h * 0.52)
    orange_hits = 0
    for y in range(btn_y0, h - 2, 2):
        row_off = y * bpl
        for x in range(btn_x0, w - 2, 2):
            idx = row_off + x * 4
            b = mv[idx]
            g = mv[idx + 1]
            r = mv[idx + 2]
            if r >= 205 and 105 <= g <= 175 and b <= 60 and (r - b) >= 160:
                orange_hits += 1

    # 2. Quét đúng khung HUD thanh kéo đáy-giữa (x trong [32%..65%], y trong [42%..98%] của ROI đáy)
    # Thanh kéo thật luôn nằm giữa màn hình [34%..61%], dải xanh lá trong [37%..59%]; thu hẹp bar_x0 giúp loại 100% bụi tre trái!
    bar_x0 = int(w * 0.32)
    bar_x1 = int(w * 0.65)
    g_min_x = int(w * 0.37)
    g_max_x = int(w * 0.59)
    best_y = -1
    best_score = 0
    best_g_left = 0
    best_g_right = 0
    best_bar_l = 0
    best_bar_r = 0

    step_x = 1 if w < 360 else 2
    min_g = 4 if w < 360 else 10
    min_side_r = 2 if w < 360 else 3
    min_span = 8 if w < 360 else 36
    gap_tol = 6 if w < 360 else 12
    min_bar_w = int(w * 0.18)
    max_bar_w = int(w * 0.34)
    max_track_gap = 6  # cho phép phao (viền đen + thân đỏ-trắng ~12px) đè đúng mép vùng xanh mà không cắt đứt lòng thanh!

    def _classify_bar_px(r: int, g: int, b: int) -> int:
        # 1=green, 2=red, 3=navy track, 4=white/bobber outline, 0=outside bar
        if g >= 125 and (g - r) >= 35 and (g - b) >= 15:
            return 1
        if r >= 95 and (r - g) >= 28 and (r - b) >= 25:
            return 2
        if r <= 55 and g <= 75 and 45 <= b <= 135 and (b - r) >= 15:
            return 3
        if (r >= 195 and g >= 195 and b >= 180) or (r <= 42 and g <= 42 and b <= 52):
            return 4
        return 0

    for y in range(int(h * 0.42), h - 2, 1):
        row_off = y * bpl
        greens: List[int] = []
        for x in range(bar_x0, bar_x1, step_x):
            idx = row_off + x * 4
            b = mv[idx]
            g = mv[idx + 1]
            r = mv[idx + 2]
            if g >= 125 and (g - r) >= 35 and (g - b) >= 15:
                greens.append(x)
        if len(greens) < min_g:
            continue
        # Tách cụm xanh lá liên tục dài nhất (cho phép khe cho vạch kim trắng cắt ngang)
        best_run_l = best_run_r = greens[0]
        cur_l = cur_r = greens[0]
        cur_cnt = best_cnt = 1
        for gx in greens[1:]:
            if gx - cur_r <= gap_tol:
                cur_r = gx
                cur_cnt += 1
            else:
                if cur_cnt > best_cnt:
                    best_cnt, best_run_l, best_run_r = cur_cnt, cur_l, cur_r
                cur_l = cur_r = gx
                cur_cnt = 1
        if cur_cnt > best_cnt:
            best_cnt, best_run_l, best_run_r = cur_cnt, cur_l, cur_r

        g_span = best_run_r - best_run_l
        if best_cnt < min_g or g_span < min_span or g_span > int(w * 0.28):
            continue
        if best_run_l < g_min_x or best_run_r > g_max_x:
            continue

        # Dò liền mạch sang TRÁI và sang PHẢI dọc theo lòng thanh (navy/đỏ/xanh/kim) để khóa đúng [bar_l..bar_r]
        # Loại 100% bụi tre xanh bên ngoài (không có đầu đỏ trái) và cánh nhân vật ngoài mép phải!
        left_reds = 0
        bar_l = best_run_l
        gap = 0
        x_cur = best_run_l - step_x
        while x_cur >= bar_x0:
            idx = row_off + x_cur * 4
            cls = _classify_bar_px(mv[idx + 2], mv[idx + 1], mv[idx])
            if cls != 0:
                gap = 0
                if cls == 2:
                    left_reds += 1
                    bar_l = x_cur
            else:
                gap += 1
                if gap > max_track_gap:
                    break
            x_cur -= step_x

        right_reds = 0
        bar_r = best_run_r
        gap = 0
        x_cur = best_run_r + step_x
        while x_cur < bar_x1:
            idx = row_off + x_cur * 4
            cls = _classify_bar_px(mv[idx + 2], mv[idx + 1], mv[idx])
            if cls != 0:
                gap = 0
                if cls == 2:
                    right_reds += 1
                    bar_r = x_cur
            else:
                gap += 1
                if gap > max_track_gap:
                    break
            x_cur += step_x

        bar_w = bar_r - bar_l
        if left_reds < min_side_r or right_reds < min_side_r or bar_w < min_bar_w or bar_w > max_bar_w:
            continue

        score = best_cnt * 6 + left_reds + right_reds
        if score > best_score:
            best_score = score
            best_y = y
            best_g_left = best_run_l
            best_g_right = best_run_r
            best_bar_l = bar_l
            best_bar_r = bar_r

    if best_y < 0:
        return {"orange_btn_hits": orange_hits, "has_bar": False}

    # 3. Xác định chính xác mép xanh và vị trí con trỏ trắng dọc NẰM GỌN TRONG [bar_l..bar_r]
    g_left = float(best_g_left)
    g_right = float(best_g_right)
    g_mid = (g_left + g_right) * 0.5
    bar_l = int(best_bar_l)
    bar_r = int(best_bar_r)

    white_cols: Dict[int, int] = {}
    scan_l = max(0, bar_l + 2)
    scan_r = min(w, bar_r - 1)
    for dy in (-2, -1, 0, 1, 2):
        yy = best_y + dy
        if 0 <= yy < h:
            row_off = yy * bpl
            for x in range(scan_l, scan_r):
                idx = row_off + x * 4
                b = mv[idx]
                g = mv[idx + 1]
                r = mv[idx + 2]
                if r >= 200 and g >= 200 and b >= 185:
                    white_cols[x] = white_cols.get(x, 0) + 1

    needle_x: Optional[float] = None
    if white_cols:
        xs_sorted = sorted(white_cols.keys())
        runs: List[List[int]] = []
        cur = [xs_sorted[0]]
        for x in xs_sorted[1:]:
            if x - cur[-1] <= 2:
                cur.append(x)
            else:
                runs.append(cur)
                cur = [x]
        runs.append(cur)
        # Kim kéo là vạch trắng dọc hẹp (<= 10px); nếu có prev_needle_x thì ưu tiên ứng viên liên tục (không nhảy cóc)
        narrow = [r for r in runs if (r[-1] - r[0]) <= 10]
        pool = narrow if narrow else runs
        if prev_needle_x is not None:
            max_jump = max(75.0, float(bar_r - bar_l) * 0.30)
            near_prev = [r for r in pool if abs((r[0] + r[-1]) * 0.5 - prev_needle_x) <= max_jump]
            if near_prev:
                pool = near_prev
        ref_x = prev_needle_x if prev_needle_x is not None else g_mid
        best_run = max(pool, key=lambda r: (sum(white_cols[x] for x in r), -abs((r[0] + r[-1]) * 0.5 - ref_x)))
        needle_x = (best_run[0] + best_run[-1]) * 0.5

    return {
        "orange_btn_hits": orange_hits,
        "has_bar": True,
        "bar_y": best_y,
        "bar_left": float(bar_l),
        "bar_right": float(bar_r),
        "green_left": g_left,
        "green_right": g_right,
        "green_mid": g_mid,
        "needle_x": needle_x,
    }


def analyze_linh_dang_roi(img: QImage) -> Tuple[int, int, int]:
    """
    Đếm số pixel vòng sáng vàng-trắng lóe ở 3 ô chuông (1, 2, 3) trong dải ROI (0.40, 0.56, 0.20, 0.07).
    Khi chuông chưa chạm đáy -> 0 px; khi chuông chạm đáy 90° -> vòng sáng lóe 8..24 px (cửa sổ chính) hoặc 2..6 px (Mini).
    """
    w = img.width()
    h = img.height()
    if w < 24 or h < 8:
        return (0, 0, 0)
    bpl = img.bytesPerLine()
    mv = memoryview(img.constBits())
    y0 = int(h * 0.14)
    y1 = max(y0 + 1, int(h * 0.88))
    counts = [0, 0, 0]
    is_mini = (w < 120)
    r_min = 125 if is_mini else 210
    g_min = 105 if is_mini else 180
    rb_min = 28 if is_mini else 40
    for bi, cx_f in enumerate((0.164, 0.500, 0.836)):
        x0 = max(0, int(w * (cx_f - 0.092)))
        x1 = min(w, int(w * (cx_f + 0.092)))
        c = 0
        for y in range(y0, y1):
            ro = y * bpl
            for x in range(x0, x1):
                i = ro + x * 4
                b = mv[i]
                g = mv[i + 1]
                r = mv[i + 2]
                if r >= r_min and g >= g_min and b <= 190 and (r - b) >= rb_min:
                    c += 1
        counts[bi] = c
    return (counts[0], counts[1], counts[2])


def analyze_ca_kinh_roi(img: QImage, prev_needle_x: Optional[float] = None) -> dict:
    """
    Nhận diện thanh Kéo Cá Kình (Tuyết Kình) ở phía trên-giữa màn hình (ROI 0.26, 0.22, 0.40, 0.10):
    - Đồ họa giống thanh câu cá (lòng xanh đen + dải xanh lá di chuyển/co giãn + kim phao đỏ-trắng) nhưng KHÔNG có 2 đầu đỏ.
    - Bắt buộc dải xanh lá nằm lọt trong lòng xanh đen liền mạch (left_navy + right_navy >= min_navy) và bề rộng thanh hợp lệ
      để chống 100% báo giả từ cây cỏ/bụi tre bản đồ.
    """
    w = img.width()
    h = img.height()
    if w < 40 or h < 12:
        return {"has_bar": False}

    bpl = img.bytesPerLine()
    mv = memoryview(img.constBits())

    step_x = 1 if w < 220 else 2
    min_g = 4 if w < 220 else 6
    min_navy = 8 if w < 220 else 20
    min_span = 5 if w < 220 else 10
    gap_tol = 6 if w < 220 else 12
    min_bar_w = int(w * 0.42)
    max_bar_w = int(w * 0.92)
    max_track_gap = 3

    def _cls_ck(r: int, g: int, b: int) -> int:
        # 1=green zone, 2=navy track, 3=white/red bobber stem, 0=outside
        if g >= 130 and (g - r) >= 38 and (g - b) >= 18:
            return 1
        if r <= 58 and g <= 78 and 45 <= b <= 140 and (b - r) >= 15:
            return 2
        if (r >= 195 and g >= 195 and b >= 180) or (r >= 165 and g <= 75 and b <= 75):
            return 3
        return 0

    best_y = -1
    best_score = 0
    best_gl = best_gr = best_bl = best_br = 0

    for y in range(int(h * 0.10), h - 2, 1):
        ro = y * bpl
        greens: List[int] = []
        for x in range(2, w - 2, step_x):
            i = ro + x * 4
            b, g, r = mv[i], mv[i + 1], mv[i + 2]
            if g >= 130 and (g - r) >= 38 and (g - b) >= 18:
                greens.append(x)
        if len(greens) < min_g:
            continue

        # Tách cụm xanh lá dài nhất
        bl = br = cl = cr = greens[0]
        bc = cc = 1
        for gx in greens[1:]:
            if gx - cr <= gap_tol:
                cr = gx
                cc += 1
            else:
                if cc > bc:
                    bc, bl, br = cc, cl, cr
                cl = cr = gx
                cc = 1
        if cc > bc:
            bc, bl, br = cc, cl, cr

        g_span = br - bl
        if bc < min_g or g_span < min_span or g_span > int(w * 0.55):
            continue

        # Dò liền mạch sang trái & phải dọc theo lòng xanh đen
        navy_cnt = 0
        bar_l = bl
        gap = 0
        xc = bl - step_x
        while xc >= 2:
            i = ro + xc * 4
            c = _cls_ck(mv[i + 2], mv[i + 1], mv[i])
            if c != 0:
                gap = 0
                if c == 2:
                    navy_cnt += 1
                    bar_l = xc
            else:
                gap += 1
                if gap > max_track_gap:
                    break
            xc -= step_x

        bar_r = br
        gap = 0
        xc = br + step_x
        while xc < w - 2:
            i = ro + xc * 4
            c = _cls_ck(mv[i + 2], mv[i + 1], mv[i])
            if c != 0:
                gap = 0
                if c == 2:
                    navy_cnt += 1
                    bar_r = xc
            else:
                gap += 1
                if gap > max_track_gap:
                    break
            xc += step_x

        bar_w = bar_r - bar_l
        if navy_cnt < min_navy or bar_w < min_bar_w or bar_w > max_bar_w:
            continue

        score = bc * 2 + navy_cnt
        if score > best_score:
            best_score = score
            best_y = y
            best_gl = bl
            best_gr = br
            best_bl = bar_l
            best_br = bar_r

    if best_y < 0:
        return {"has_bar": False}

    g_left = float(best_gl)
    g_right = float(best_gr)
    g_mid = (g_left + g_right) * 0.5

    # Tìm phao đỏ-trắng dọc nằm gọn trong [best_bl..best_br] (thanh Kéo Kình không có 2 đầu đỏ nên cả phần đỏ & trắng đều là phao!)
    white_cols: Dict[int, int] = {}
    scan_l = max(0, best_bl + 2)
    scan_r = min(w, best_br - 1)
    dy_lo = -2 if w < 220 else -5
    dy_hi = 3 if w < 220 else 7
    for dy in range(dy_lo, dy_hi):
        yy = best_y + dy
        if 0 <= yy < h:
            ro = yy * bpl
            for x in range(scan_l, scan_r):
                i = ro + x * 4
                b, g, r = mv[i], mv[i + 1], mv[i + 2]
                if (r >= 195 and g >= 195 and b >= 180) or (r >= 185 and g <= 80 and b <= 80):
                    white_cols[x] = white_cols.get(x, 0) + 1

    needle_x: Optional[float] = None
    if white_cols:
        xs_sorted = sorted(white_cols.keys())
        runs: List[List[int]] = []
        cur = [xs_sorted[0]]
        for x in xs_sorted[1:]:
            if x - cur[-1] <= 2:
                cur.append(x)
            else:
                runs.append(cur)
                cur = [x]
        runs.append(cur)
        narrow = [r for r in runs if (r[-1] - r[0]) <= 10]
        pool = narrow if narrow else runs
        if prev_needle_x is not None:
            max_jump = max(75.0, float(best_br - best_bl) * 0.32)
            near_prev = [r for r in pool if abs((r[0] + r[-1]) * 0.5 - prev_needle_x) <= max_jump]
            if near_prev:
                pool = near_prev
        ref_x = prev_needle_x if prev_needle_x is not None else g_mid
        best_run = max(pool, key=lambda r: (sum(white_cols[x] for x in r), -abs((r[0] + r[-1]) * 0.5 - ref_x)))
        needle_x = (best_run[0] + best_run[-1]) * 0.5

    return {
        "has_bar": True,
        "bar_y": best_y,
        "bar_left": float(best_bl),
        "bar_right": float(best_br),
        "green_left": g_left,
        "green_right": g_right,
        "green_mid": g_mid,
        "needle_x": needle_x,
    }


def analyze_ngu_anh_roi(img: QImage) -> Optional[dict]:
    """
    Nhận diện mini-game Ngư Ảnh (hộp tối giữa màn hình):
    - Tìm dải hàng liên tục lớn nhất của khung nước xanh lam đậm.
    - Tách cụm liên thông (connected-component) bóng cá đen NẰM GỌN TRONG LÒNG NƯỚC XANH
      và kiểm tra 4 hướng bao quanh bởi nước để loại bỏ 100% viền modal tối / chấm tiến độ.
    """
    w, h = img.width(), img.height()
    if w < 80 or h < 80:
        return None
    bpl = img.bytesPerLine()
    mv = memoryview(img.constBits())

    def _is_water_px(px: int, py: int) -> bool:
        if px < 0 or px >= w or py < 0 or py >= h:
            return False
        i0 = py * bpl + px * 4
        pb, pg, pr = mv[i0], mv[i0 + 1], mv[i0 + 2]
        return 4 <= pr <= 42 and 26 <= pg <= 84 and 46 <= pb <= 116 and (pb - pr) >= 16

    # Khóa vùng quét vào đúng hộp tối giữa màn hình (x: 26%..74%, y: 24%..76% của MG_ROI)
    x0_scan, x1_scan = int(w * 0.26), int(w * 0.74)
    y0_scan, y1_scan = int(h * 0.24), int(h * 0.76)
    min_run = max(36, int(w * 0.13))
    row_spans: List[Tuple[int, int, int]] = []
    for y in range(y0_scan, y1_scan, 2):
        ro = y * bpl
        best_l = best_r = 0
        cur_l = -1
        last_w = -1
        for x in range(x0_scan, x1_scan, 2):
            idx = ro + x * 4
            b, g, r = mv[idx], mv[idx + 1], mv[idx + 2]
            is_water = (4 <= r <= 42 and 26 <= g <= 84 and 46 <= b <= 116 and (b - r) >= 16)
            is_shadow = (r <= 24 and g <= 28 and b <= 42)
            if is_water:
                if cur_l < 0:
                    cur_l = x
                last_w = x
            elif cur_l >= 0 and is_shadow:
                pass
            else:
                if cur_l >= 0 and last_w > cur_l:
                    if (last_w - cur_l) > (best_r - best_l):
                        best_l, best_r = cur_l, last_w
                cur_l = -1
                last_w = -1
        if cur_l >= 0 and last_w > cur_l and (last_w - cur_l) > (best_r - best_l):
            best_l, best_r = cur_l, last_w
        if (best_r - best_l) >= min_run:
            row_spans.append((y, best_l, best_r))
    if len(row_spans) < 14:
        return None

    # Chỉ giữ dải hàng liên tục lớn nhất theo trục Y (tránh kéo xuống chấm tiến độ / viền dưới modal)
    bands: List[List[Tuple[int, int, int]]] = []
    cur_band = [row_spans[0]]
    for sp in row_spans[1:]:
        if sp[0] - cur_band[-1][0] <= 6:
            cur_band.append(sp)
        else:
            bands.append(cur_band)
            cur_band = [sp]
    bands.append(cur_band)
    main_band = max(bands, key=len)
    if len(main_band) < 14:
        return None

    ls = sorted(s[1] for s in main_band)
    rs = sorted(s[2] for s in main_band)
    wx0 = ls[len(ls) // 2]
    wx1 = rs[len(rs) // 2]
    wy0 = main_band[0][0]
    wy1 = main_band[-1][0]
    if (wx1 - wx0) < min_run or (wy1 - wy0) < 28:
        return None

    # Thu thập pixel tối NẰM TRONG LÒNG HỒ NƯỚC (lùi vào 10px khỏi 4 mép)
    pad = 10
    dark_pts = set()
    for y in range(wy0 + pad, max(wy0 + pad + 2, wy1 - pad), 2):
        ro = y * bpl
        for x in range(wx0 + pad, max(wx0 + pad + 2, wx1 - pad), 2):
            idx = ro + x * 4
            b, g, r = mv[idx], mv[idx + 1], mv[idx + 2]
            if r <= 24 and g <= 28 and b <= 42:
                dark_pts.add((x, y))
    if len(dark_pts) < 12:
        return {"has_pond": True, "shadow": None}

    # Tách cụm liên thông (connected-component) -> lọc đúng bóng cá bao quanh bởi nước xanh
    visited = set()
    best_blob = None
    best_n = 0
    for pt in dark_pts:
        if pt in visited:
            continue
        stack = [pt]
        visited.add(pt)
        comp: List[Tuple[int, int]] = []
        while stack:
            px, py = stack.pop()
            comp.append((px, py))
            for dx in (-4, -2, 0, 2, 4):
                for dy in (-4, -2, 0, 2, 4):
                    nb = (px + dx, py + dy)
                    if nb in dark_pts and nb not in visited:
                        visited.add(nb)
                        stack.append(nb)
        n_pts = len(comp)
        if not (12 <= n_pts <= 650):
            continue
        xs = [p[0] for p in comp]
        ys = [p[1] for p in comp]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        bw, bh = max_x - min_x, max_y - min_y
        if not (10 <= bw <= 130 and 8 <= bh <= 130):
            continue
        cx_b = sum(xs) / n_pts
        cy_b = sum(ys) / n_pts
        # Bóng cá thật nằm trong mặt nước xanh -> ít nhất 2/4 hướng bên ngoài bbox phải là nước xanh
        water_sides = 0
        for sx_p, sy_p in (
            (min_x - 8, int(cy_b)),
            (max_x + 8, int(cy_b)),
            (int(cx_b), min_y - 8),
            (int(cx_b), max_y + 8),
        ):
            if _is_water_px(sx_p, sy_p):
                water_sides += 1
        if water_sides < 2:
            continue
        if n_pts > best_n:
            best_n = n_pts
            best_blob = (cx_b, cy_b, n_pts)

    if best_blob is None:
        return {"has_pond": True, "shadow": None}
    cx, cy, n_pts = best_blob
    return {"has_pond": True, "shadow": (cx, cy), "xf": cx / w, "yf": cy / h, "n": n_pts}


def _classify_arrow_pts(pts: List[Tuple[int, int]]) -> str:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    bw = max(1, x1 - x0)
    bh = max(1, y1 - y0)
    dx_bias = ((sum(xs) / len(xs)) - x0) / bw - 0.5
    dy_bias = ((sum(ys) / len(ys)) - y0) / bh - 0.5
    if abs(dy_bias) >= abs(dx_bias):
        return "down" if dy_bias > 0 else "up"
    return "right" if dx_bias > 0 else "left"


def analyze_thuy_tien_roi(img: QImage) -> Optional[dict]:
    """
    Nhận diện mini-game Thủy Tiễn (giao diện hộp tối giữa màn hình mới):
    - Quét đúng khung hộp giữa (x: 26%..74%, y: 22%..78% của MG_ROI) để không dính chữ chat/cây cỏ.
    - Nhận diện mũi tên xám sáng/trắng trung tính (130..255, loại bỏ mũi tên đã chuyển xanh lá khi bấm đúng).
    - Lấy mũi tên TRÁI NHẤT chưa bấm trên hàng dãy phía trên -> trả về tọa độ click nút tròn tương ứng trên D-pad phía dưới!
    """
    w, h = img.width(), img.height()
    if w < 80 or h < 80:
        return None
    bpl = img.bytesPerLine()
    mv = memoryview(img.constBits())
    grid = set()
    x0_scan, x1_scan = int(w * 0.28), int(w * 0.72)
    y0_scan, y1_scan = int(h * 0.24), int(h * 0.78)
    for y in range(y0_scan, y1_scan, 2):
        ro = y * bpl
        for x in range(x0_scan, x1_scan, 2):
            idx = ro + x * 4
            b, g, r = mv[idx], mv[idx + 1], mv[idx + 2]
            # Mũi tên chưa bấm có màu xám sáng/trắng trung tính; mũi tên đã bấm chuyển xanh lá (g - r >= 40) sẽ tự bị loại!
            mn = min(r, g, b)
            mx = max(r, g, b)
            if mn >= 125 and (mx - mn) <= 42:
                # Lọc nhiễu nền tuyết trắng (Tuyết Dạ Ngư Hội): pixel mũi tên phải nằm TRÊN hộp modal tối đậm!
                dark_nb = 0
                for ox, oy in ((-10, 0), (10, 0), (0, -10), (0, 10)):
                    nx, ny = x + ox, y + oy
                    if 0 <= nx < w and 0 <= ny < h:
                        nidx = ny * bpl + nx * 4
                        if mv[nidx + 2] < 72 and mv[nidx + 1] < 82 and mv[nidx] < 98:
                            dark_nb += 1
                if dark_nb >= 1:
                    grid.add((x, y))
    if len(grid) < 50:
        return None

    visited = set()
    blobs: List[dict] = []
    for pt in grid:
        if pt in visited:
            continue
        stack = [pt]
        visited.add(pt)
        comp: List[Tuple[int, int]] = []
        while stack:
            cx, cy = stack.pop()
            comp.append((cx, cy))
            for dx in (-4, -2, 0, 2, 4):
                for dy in (-4, -2, 0, 2, 4):
                    nb = (cx + dx, cy + dy)
                    if nb in grid and nb not in visited:
                        visited.add(nb)
                        stack.append(nb)
        if len(comp) >= 8:
            xs = [p[0] for p in comp]
            ys = [p[1] for p in comp]
            bw, bh = max(xs) - min(xs), max(ys) - min(ys)
            if 7 <= bw <= 56 and 7 <= bh <= 56 and 0.45 <= (bw / max(1, bh)) <= 2.2:
                blobs.append(
                    {
                        "cx": sum(xs) / len(xs),
                        "cy": sum(ys) / len(ys),
                        "n": len(comp),
                        "dir": _classify_arrow_pts(comp),
                    }
                )
    if len(blobs) < 5:
        return None
    blobs.sort(key=lambda b: b["cy"])
    dpad_blobs = blobs[-4:]
    up_btn = min(dpad_blobs, key=lambda b: b["cy"])
    down_btn = max(dpad_blobs, key=lambda b: b["cy"])
    rem2 = [b for b in dpad_blobs if b is not up_btn and b is not down_btn]
    if len(rem2) < 2:
        return None
    left_btn = min(rem2, key=lambda b: b["cx"])
    right_btn = max(rem2, key=lambda b: b["cx"])

    # Xác thực hình học D-pad chữ thập chuẩn (chống nhận nhầm chữ/icon ngoài khung làm tọa độ click loạn!)
    dy_ud = down_btn["cy"] - up_btn["cy"]
    dx_lr = right_btn["cx"] - left_btn["cx"]
    if (
        abs(up_btn["cx"] - down_btn["cx"]) > 26.0
        or abs(left_btn["cy"] - right_btn["cy"]) > 22.0
        or not (24.0 <= dy_ud <= 170.0)
        or not (24.0 <= dx_lr <= 170.0)
        or not (left_btn["cx"] < up_btn["cx"] < right_btn["cx"])
    ):
        return None

    # Hàng dãy mũi tên nằm ngay phía trên nút 'up' của D-pad (trong khoảng 14px..24% chiều cao phía trên up_btn)
    seq_blobs = [
        b for b in blobs[:-4]
        if (up_btn["cy"] - int(h * 0.24)) <= b["cy"] <= (up_btn["cy"] - 14)
    ]
    if not seq_blobs:
        return None
    # Mũi tên cần bấm tiếp theo là mũi tên TRÁI NHẤT chưa chuyển xanh lá!
    target_blob = min(seq_blobs, key=lambda b: b["cx"])
    btn_map = {"up": up_btn, "down": down_btn, "left": left_btn, "right": right_btn}
    click_btn = btn_map[target_blob["dir"]]
    return {
        "dir": target_blob["dir"],
        "cx": target_blob["cx"],
        "click_xf": click_btn["cx"] / w,
        "click_yf": click_btn["cy"] / h,
    }


def analyze_linh_hoan_roi(img: QImage) -> Optional[dict]:
    """
    Nhận diện mini-game Linh Hoàn (giao diện modal tối mới):
    - Vòng đồng hồ tròn màu xám xanh (RGB ~80,104,128) + cung sáng màu vàng kim (RGB ~195,171,81)
    - Mặt đồng hồ bên trong tối đậm (RGB ~6,14,25), kim quay màu trắng sáng (RGB ~250,254,255).
    Dùng connected-component trên lưới bước 2px để tách đúng vòng tròn đồng hồ, miễn nhiễm nền nước/cây bên ngoài.
    """
    w, h = img.width(), img.height()
    if w < 80 or h < 80:
        return None
    bpl = img.bytesPerLine()
    mv = memoryview(img.constBits())
    gw = w // 2
    gh = h // 2
    y0_g, y1_g = max(0, int(gh * 0.12)), min(gh, int(gh * 0.88))
    x0_g, x1_g = max(0, int(gw * 0.10)), min(gw, int(gw * 0.90))

    # 1 = vành xám xanh (RGB ~80,104,128), 2 = cung sáng vàng kim (RGB ~195,171,81)
    grid = bytearray(gw * gh)
    for gy in range(y0_g, y1_g):
        ro = (gy * 2) * bpl
        row_off = gy * gw
        for gx in range(x0_g, x1_g):
            idx = ro + (gx * 2) * 4
            b, g, r = mv[idx], mv[idx + 1], mv[idx + 2]
            if r >= 165 and g >= 135 and b <= 115 and (r - b) >= 70 and (g - b) >= 50:
                grid[row_off + gx] = 2
            elif 65 <= r <= 96 and 88 <= g <= 120 and 110 <= b <= 146 and (b - r) >= 34 and (g - r) >= 14:
                grid[row_off + gx] = 1

    # Tìm connected-component lớn nhất của vành tròn đồng hồ (xám xanh, không phụ thuộc chống răng cưa ở mép cung vàng)
    all_golds: List[Tuple[int, int]] = []
    for gy in range(y0_g, y1_g):
        row_off = gy * gw
        for gx in range(x0_g, x1_g):
            if grid[row_off + gx] == 2:
                all_golds.append((gx * 2, gy * 2))
    if len(all_golds) < 12:
        return None

    visited = bytearray(gw * gh)
    best_ring = None
    best_score = 0
    for gy in range(y0_g, y1_g):
        row_off = gy * gw
        for gx in range(x0_g, x1_g):
            pos = row_off + gx
            if grid[pos] != 1 or visited[pos]:
                continue
            stack = [(gx, gy)]
            visited[pos] = 1
            min_x = max_x = gx
            min_y = max_y = gy
            cnt = 0
            while stack:
                px, py = stack.pop()
                cnt += 1
                if px < min_x: min_x = px
                if px > max_x: max_x = px
                if py < min_y: min_y = py
                if py > max_y: max_y = py
                for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    nx, ny = px + dx, py + dy
                    if x0_g <= nx < x1_g and y0_g <= ny < y1_g:
                        npos = ny * gw + nx
                        if grid[npos] == 1 and not visited[npos]:
                            visited[npos] = 1
                            stack.append((nx, ny))
            if cnt < 120:
                continue
            bw = (max_x - min_x + 1) * 2
            bh = (max_y - min_y + 1) * 2
            if bw < 64 or bh < 64 or not (0.76 <= (bw / max(1, bh)) <= 1.32):
                continue
            cx_c = (min_x + max_x) * 1.0
            cy_c = (min_y + max_y) * 1.0
            rad_c = max(bw, bh) * 0.5
            # Kiểm tra mặt trong đồng hồ tối đậm (lấy mẫu 4 điểm cách tâm 0.35*R để không trúng kim trắng)
            dark_hits = 0
            for ox, oy in ((0.35, 0.0), (-0.35, 0.0), (0.0, 0.35), (0.0, -0.35)):
                sx = max(0, min(w - 1, int(cx_c + ox * rad_c)))
                sy = max(0, min(h - 1, int(cy_c + oy * rad_c)))
                c_idx = sy * bpl + sx * 4
                if mv[c_idx + 2] <= 42 and mv[c_idx + 1] <= 48 and mv[c_idx] <= 62:
                    dark_hits += 1
            if dark_hits < 3:
                continue
            if cnt > best_score:
                best_score = cnt
                best_ring = (cx_c, cy_c, rad_c)

    if best_ring is None:
        return None
    cx, cy, rad = best_ring

    arc_pts = [(x, y) for x, y in all_golds if (0.68 * rad <= math.hypot(x - cx, y - cy) <= 1.15 * rad)]
    if len(arc_pts) < 12:
        return None

    # Tìm kim quay màu trắng tinh bên trong mặt đồng hồ tối (0.18*R .. 0.80*R)
    needle_pts: List[Tuple[int, int]] = []
    for y in range(max(0, int(cy - rad * 0.85)), min(h, int(cy + rad * 0.85)), 2):
        ro = y * bpl
        for x in range(max(0, int(cx - rad * 0.85)), min(w, int(cx + rad * 0.85)), 2):
            d = math.hypot(x - cx, y - cy)
            if not (0.18 * rad <= d <= 0.80 * rad):
                continue
            idx = ro + x * 4
            b, g, r = mv[idx], mv[idx + 1], mv[idx + 2]
            if r >= 215 and g >= 215 and b >= 215 and (max(r, g, b) - min(r, g, b)) <= 35:
                needle_pts.append((x, y))
    if len(needle_pts) < 4:
        return None
    nx = sum(p[0] for p in needle_pts) / len(needle_pts)
    ny = sum(p[1] for p in needle_pts) / len(needle_pts)
    n_ang = math.atan2(ny - cy, nx - cx) % (2 * math.pi)
    g_angs = [math.atan2(y - cy, x - cx) % (2 * math.pi) for x, y in arc_pts]
    gx_m = sum(math.cos(a) for a in g_angs) / len(g_angs)
    gy_m = sum(math.sin(a) for a in g_angs) / len(g_angs)
    arc_mid = math.atan2(gy_m, gx_m) % (2 * math.pi)
    arc_half = max(0.12, max(abs(((a - arc_mid + math.pi) % (2 * math.pi)) - math.pi) for a in g_angs))
    diff = abs(((n_ang - arc_mid + math.pi) % (2 * math.pi)) - math.pi)
    return {
        "in_arc": diff <= (arc_half * 0.90),
        "arc_mid": arc_mid,
        "needle_ang": n_ang,
        "diff": diff,
        "arc_half": arc_half,
    }


class FishingHelperModule(BaseModule):
    """
    Module 🎣 Tự Câu Cá an toàn cho 1 nhân vật/tab cố định:
    - KHÔNG giả lập gói 15 9b 02 (tránh cơ chế soát nhịp tay chống bot của server).
    - Đọc trực tiếp thanh câu cá (nút cam 'Giật!' + dải Đỏ–Xanh lá–Đỏ + con trỏ trắng)
      từ vùng nhỏ đáy-giữa khung game và điều khiển phím Space thật qua JS nền có nhiễu nhịp tự nhiên.
    - Theo dõi kết quả realtime qua RECV 0x51 / 0x62, tự dừng khi hết mồi hoặc tử vong.
    """

    module_id = "fishing_helper"
    title = "🎣 Câu"

    focus_slot_requested = Signal(int, int)  # (group_idx, slot_idx) tự nhảy sang tab câu khi ra Mini-game cá xịn

    # Vùng ROI rộng ở đáy khung game & vùng giữa khung cho 3 mini-game Ngư Đạo
    ROI_X = 0.10
    ROI_Y = 0.72
    ROI_W = 0.80
    ROI_H = 0.26
    MG_ROI_X = 0.12
    MG_ROI_Y = 0.05
    MG_ROI_W = 0.76
    MG_ROI_H = 0.88

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(context, parent)
        self.cfg: Dict[str, Any] = self.context.get_module_config(
            self.module_id,
            {
                "target_slot_key": "G1S1",
                "target_slot_keys": ["G1S1"],
                "fake_miss_enabled": True,
                "auto_focus_minigame": True,
            },
        )
        # Di chuyển cấu hình cũ (1 tab) sang danh sách đa cửa sổ
        if not isinstance(self.cfg.get("target_slot_keys"), list) or not self.cfg["target_slot_keys"]:
            old_sk = str(self.cfg.get("target_slot_key") or "G1S1")
            self.cfg["target_slot_keys"] = [old_sk]

        self._running = False
        # Phiên câu cá độc lập cho từng cửa sổ: slot_key -> dict trạng thái
        self._sessions: Dict[str, Dict[str, Any]] = {}
        # Hàng đợi Mini-game khi >= 2 cửa sổ ra Mini-game cùng lúc (chống cướp màn hình chính khi đang bấm!)
        self._mg_focus_queue: List[str] = []
        # Chế độ Tự Kéo Cá Kình (Tuyết Kình) đa cửa sổ độc lập hoặc chạy song song (tự nhường câu cá khi thấy thanh kéo)
        self._ca_kinh_enabled = False
        self._ca_kinh_active_slots: set = set()
        self._ca_kinh_state: Dict[str, Dict[str, Any]] = {}
        self._slot_checks: List[QCheckBox] = []
        self._slot_check_keys: List[str] = []

        self._caught_count = 0
        self._missed_count = 0
        self._updating_ui = False

        # Bộ tự ghi học 4 lớp (Ảnh 10 FPS + Phím/Chuột + Gói WS + Kết quả) cho Mini-game câu cá
        from pathlib import Path as _Path
        from modules.fishing_mg_recorder import FishingMgRecorder
        self._mg_recorder = FishingMgRecorder(
            _Path(__file__).resolve().parent.parent.parent,
            on_saved_cb=lambda sname, msg: self._append_history(f"[{sname}] {msg}"),
            parent=self,
        )
        self._mg_recorder.set_enabled(bool(self.cfg.get("auto_learn_mg", True)))

        # Luồng nền ComputeWorker cho toàn bộ phép tính pixel CV câu cá & mini-game (giữ Main Thread mượt 100%)
        self._compute = get_compute_worker()
        _c_bridge = self._compute.bridge
        if _c_bridge is not None:
            _c_bridge.result_ready.connect(self._on_compute_cv_result)

        self._build_ui()

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(33)  # ~30 FPS khi đang chạy câu cá
        self._tick_timer.timeout.connect(self._tick)

        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(1000)
        self._clock_timer.timeout.connect(self._update_game_clock)
        self._clock_timer.start()
        self._update_game_clock()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(5)

        # Đồng hồ giờ cá (1 giờ thật = 1 ngày game)
        self.lbl_clock = QLabel("🕒 Giờ cá: ...")
        self.lbl_clock.setStyleSheet(
            "background-color: #16202e; color: #79c0ff; border: 1px solid #2b4568; "
            "border-radius: 4px; padding: 4px 6px; font-size: 11px; font-weight: bold;"
        )
        root.addWidget(self.lbl_clock)

        # Chọn nhiều cửa sổ câu cá song song (2x2 checkbox gọn đẹp)
        pick_box = QFrame()
        pick_box.setStyleSheet(
            "QFrame { background-color: #0d1117; border: 1px solid #263040; border-radius: 4px; }"
        )
        pb_lay = QVBoxLayout(pick_box)
        pb_lay.setContentsMargins(6, 4, 6, 4)
        pb_lay.setSpacing(3)

        lbl_acc = QLabel("🎣 Chọn các cửa sổ câu song song:")
        lbl_acc.setStyleSheet("color: #c9d1d9; font-weight: bold; font-size: 11px; border: none;")
        pb_lay.addWidget(lbl_acc)

        self._slots_grid = QGridLayout()
        self._slots_grid.setContentsMargins(0, 0, 0, 0)
        self._slots_grid.setHorizontalSpacing(6)
        self._slots_grid.setVerticalSpacing(2)
        for i in range(4):
            cb = QCheckBox(f"Ô {i + 1}")
            cb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            cb.setStyleSheet("color: #e6edf3; font-size: 10px; border: none;")
            cb.toggled.connect(lambda checked, idx=i: self._on_slot_check_toggled(idx, checked))
            self._slot_checks.append(cb)
            self._slot_check_keys.append(f"G1S{i + 1}")
            self._slots_grid.addWidget(cb, i // 2, i % 2)
        pb_lay.addLayout(self._slots_grid)
        root.addWidget(pick_box)

        # Nút Bắt đầu / Dừng (NoFocus để bấm Space chơi Linh Hoàn không bao giờ bấm nhầm nút Dừng!)
        self.btn_toggle = QPushButton("▶ Bắt đầu câu cá")
        self.btn_toggle.setObjectName("PrimaryBtn")
        self.btn_toggle.setMinimumHeight(30)
        self.btn_toggle.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle.clicked.connect(self._toggle_running)
        root.addWidget(self.btn_toggle)

        # Nút bật/tắt Tự Kéo Cá Kình (Tuyết Kình) — chạy độc lập hoặc song song với Câu cá (tự nhường Space)
        self.btn_ca_kinh = QPushButton("🐋 Tự Kéo Cá Kình: TẮT")
        self.btn_ca_kinh.setMinimumHeight(26)
        self.btn_ca_kinh.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_ca_kinh.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ca_kinh.setStyleSheet(
            "QPushButton { background-color: #16202e; color: #79c0ff; border: 1px solid #2b4568; "
            "border-radius: 4px; font-size: 11px; font-weight: bold; } "
            "QPushButton:hover { background-color: #1f2f44; }"
        )
        self.btn_ca_kinh.setToolTip(
            "Tự động phát hiện thanh Kéo Tuyết Kình ở trên-giữa màn hình và giữ phao trong vùng xanh di chuyển.\n"
            "Có thể bật sẵn cùng Câu cá — khi Tuyết Kình xuất hiện sẽ tự nhường phím Space, hết kéo tự nhả Space!"
        )
        self.btn_ca_kinh.clicked.connect(self._toggle_ca_kinh)
        root.addWidget(self.btn_ca_kinh)

        # Tùy chọn tự mở tab câu khi gặp Mini-game
        self.chk_auto_focus_mg = QCheckBox("🔔 Mở tab khi Mini-game")
        self.chk_auto_focus_mg.setChecked(bool(self.cfg.get("auto_focus_minigame", True)))
        self.chk_auto_focus_mg.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.chk_auto_focus_mg.setStyleSheet("color: #79c0ff; font-size: 10px; font-weight: bold;")
        self.chk_auto_focus_mg.setToolTip("Khi acc nào gặp Mini-game cá xịn, tự đưa acc đó lên màn hình chính để bạn thao tác tay")
        self.chk_auto_focus_mg.toggled.connect(self._on_auto_focus_mg_toggled)
        root.addWidget(self.chk_auto_focus_mg)

        # Tùy chọn tự chơi Mini-game Linh Đang (bấm nền 1/2/3 khi vòng sáng vàng lóe ở đáy chuông)
        self.chk_auto_linh_dang = QCheckBox("🔔 Tự Linh Đang (1/2/3)")
        self.chk_auto_linh_dang.setChecked(bool(self.cfg.get("auto_linh_dang", True)))
        self.chk_auto_linh_dang.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.chk_auto_linh_dang.setStyleSheet("color: #56d364; font-size: 10px; font-weight: bold;")
        self.chk_auto_linh_dang.setToolTip("Tự động bắt vòng sáng vàng khi chuông chạm đáy và bấm phím 1/2/3 trong nền (không cướp màn hình)")
        self.chk_auto_linh_dang.toggled.connect(self._on_auto_linh_dang_toggled)
        root.addWidget(self.chk_auto_linh_dang)

        # Tùy chọn tự chơi 3 Mini-game CV mới (Linh Hoàn · Thủy Tiễn · Ngư Ảnh)
        self.chk_auto_mg_cv = QCheckBox("🎮 Tự MG (Hoàn/Tiễn/Ảnh)")
        self.chk_auto_mg_cv.setChecked(bool(self.cfg.get("auto_mg_cv", True)))
        self.chk_auto_mg_cv.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.chk_auto_mg_cv.setStyleSheet("color: #56d364; font-size: 10px; font-weight: bold;")
        self.chk_auto_mg_cv.setToolTip(
            "Tự động chơi nền cả 3 Mini-game: 🎯 Linh Hoàn (Space), 🏹 Thủy Tiễn (Mũi tên), 🐟 Ngư Ảnh (Click bóng cá) — không cướp màn hình!"
        )
        self.chk_auto_mg_cv.toggled.connect(self._on_auto_mg_cv_toggled)
        root.addWidget(self.chk_auto_mg_cv)

        # Bộ tự học Mini-game 4 lớp (Ảnh 10 FPS + Phím/Chuột + Gói WS + Thắng/Thua)
        self.chk_auto_learn_mg = QCheckBox("🎓 Tự học MG (Ảnh+Phím+WS)")
        self.chk_auto_learn_mg.setChecked(bool(self.cfg.get("auto_learn_mg", True)))
        self.chk_auto_learn_mg.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.chk_auto_learn_mg.setStyleSheet("color: #d2a8ff; font-size: 10px; font-weight: bold;")
        self.chk_auto_learn_mg.setToolTip(
            "Tự động bật ghi Ảnh (10 FPS + chụp tức thời lúc bấm), Phím/Chuột chuẩn hóa và Gói tin WS mỗi khi gặp Mini-game câu cá "
            "(Mũi tên, Bóng cá, Đồng hồ quay...). Lưu vào memory/fishing_learn/ để phân tích và xây auto!"
        )
        self.chk_auto_learn_mg.toggled.connect(self._on_auto_learn_mg_toggled)
        root.addWidget(self.chk_auto_learn_mg)

        # Tùy chọn giả hụt tự nhiên 1/20..1/30 lượt (không bao giờ giả hụt trên cá có Mini-game)
        self.chk_fake_miss = QCheckBox("🎲 Giả hụt (1/20–1/30)")
        self.chk_fake_miss.setChecked(bool(self.cfg.get("fake_miss_enabled", True)))
        self.chk_fake_miss.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.chk_fake_miss.setStyleSheet("color: #f2cc60; font-size: 10px; font-weight: bold;")
        self.chk_fake_miss.setToolTip("Cứ ngẫu nhiên 20–30 lượt sẽ cố ý bỏ qua 1 lần cá thường cắn (tự động miễn với cá xịn có Mini-game)")
        self.chk_fake_miss.toggled.connect(self._on_fake_miss_toggled)
        root.addWidget(self.chk_fake_miss)

        # Trạng thái realtime đa cửa sổ + thống kê
        status_box = QFrame()
        status_box.setStyleSheet(
            "QFrame { background-color: #0d1117; border: 1px solid #2b323c; border-radius: 4px; }"
        )
        sb_lay = QVBoxLayout(status_box)
        sb_lay.setContentsMargins(6, 5, 6, 5)
        sb_lay.setSpacing(3)

        self.lbl_state = QLabel("Trạng thái: Đang tắt")
        self.lbl_state.setWordWrap(True)
        self.lbl_state.setStyleSheet("color: #8b949e; font-size: 10px; font-weight: bold; border: none;")
        self.lbl_stats = QLabel("🐟 Trúng: 0  |  ❌ Hụt: 0  |  🎯 0%")
        self.lbl_stats.setStyleSheet("color: #7ee787; font-size: 11px; border: none;")
        sb_lay.addWidget(self.lbl_state)
        sb_lay.addWidget(self.lbl_stats)
        root.addWidget(status_box)

        lbl_tip = QLabel(
            "💡 Hỗ trợ câu song song nhiều cửa sổ (dùng lưới 2×2 hoặc 1×1 + thanh Mini). "
            "Khi acc nào ra Mini-game, tool báo chuông để bạn bấm tay — các acc khác vẫn câu bình thường."
        )
        lbl_tip.setWordWrap(True)
        lbl_tip.setStyleSheet("color: #8b949e; font-size: 10px;")
        root.addWidget(lbl_tip)

        # Lịch sử cá vừa câu
        self.history_list = QListWidget()
        self.history_list.setWordWrap(True)
        self.history_list.setStyleSheet(
            "QListWidget { background-color: #0d1117; border: 1px solid #263040; "
            "border-radius: 4px; font-size: 10px; }"
        )
        root.addWidget(self.history_list, 1)

        btn_clear = QPushButton("🗑 Xóa thống kê")
        btn_clear.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear.clicked.connect(self._clear_stats)
        root.addWidget(btn_clear)

    def on_attach(self) -> None:
        self.context.active_group_changed.connect(lambda _g: self.refresh_slots())
        self.refresh_slots()

    def on_shutdown(self) -> None:
        self._stop_fishing("Đóng ứng dụng")
        self._clock_timer.stop()

    def refresh_slots(self) -> None:
        groups = self.context.get_groups()
        if not groups:
            return
        g_idx = self.context._get_current_group_index()
        if not (0 <= g_idx < len(groups)):
            g_idx = 0
        gw = groups[g_idx]

        self._updating_ui = True
        try:
            saved_set = set(self.cfg.get("target_slot_keys") or [])
            for s_idx, cb in enumerate(self._slot_checks):
                if s_idx < len(gw.slots):
                    sl = gw.slots[s_idx]
                    sk = f"G{g_idx + 1}S{s_idx + 1}"
                    self._slot_check_keys[s_idx] = sk
                    cb.setText(f"{sl.display_name}")
                    cb.setToolTip(f"{sk} · {sl.display_name}")
                    cb.setChecked(sk in saved_set)
                    cb.setVisible(True)
                else:
                    cb.setVisible(False)
        finally:
            self._updating_ui = False

    def _on_slot_check_toggled(self, idx: int, checked: bool) -> None:
        if self._updating_ui or not (0 <= idx < len(self._slot_check_keys)):
            return
        sk = self._slot_check_keys[idx]
        cur_list = list(self.cfg.get("target_slot_keys") or [])
        if checked:
            if sk not in cur_list:
                cur_list.append(sk)
        else:
            cur_list = [k for k in cur_list if k != sk]
        self.cfg["target_slot_keys"] = cur_list
        if cur_list:
            self.cfg["target_slot_key"] = cur_list[0]
        self.context.save_module_config(self.module_id, self.cfg)

        # Cho phép bật/tắt thêm cửa sổ ngay khi đang chạy câu cá
        if self._running:
            if checked:
                sl = self._get_slot_by_key(sk)
                if sl is not None and sl.is_open and sk not in self._sessions:
                    self._start_slot_session(sk, sl, initial_delay=0.0)
                    self._refresh_state_label()
            else:
                if sk in self._sessions:
                    self._stop_slot_session(sk, "Bỏ chọn")
                    if not self._sessions:
                        self._stop_fishing("Đã bỏ chọn tất cả cửa sổ")
                    else:
                        self._refresh_state_label()

    def _on_fake_miss_toggled(self, checked: bool) -> None:
        self.cfg["fake_miss_enabled"] = bool(checked)
        self.context.save_module_config(self.module_id, self.cfg)

    def _on_auto_focus_mg_toggled(self, checked: bool) -> None:
        self.cfg["auto_focus_minigame"] = bool(checked)
        self.context.save_module_config(self.module_id, self.cfg)

    def _on_auto_linh_dang_toggled(self, checked: bool) -> None:
        self.cfg["auto_linh_dang"] = bool(checked)
        self.context.save_module_config(self.module_id, self.cfg)

    def _on_auto_mg_cv_toggled(self, checked: bool) -> None:
        self.cfg["auto_mg_cv"] = bool(checked)
        self.context.save_module_config(self.module_id, self.cfg)

    def _on_auto_learn_mg_toggled(self, checked: bool) -> None:
        self.cfg["auto_learn_mg"] = bool(checked)
        self._mg_recorder.set_enabled(bool(checked))
        self.context.save_module_config(self.module_id, self.cfg)

    def is_mg_recording(self, slot_key: str) -> bool:
        return self._mg_recorder.is_recording(slot_key)

    def handle_mg_input_event(self, slot_key: str, ev: dict) -> None:
        self._mg_recorder.record_input(slot_key, ev)

    def handle_mg_ws_packet(self, slot_key: str, direction: str, raw: bytes) -> None:
        self._mg_recorder.record_ws(slot_key, direction, raw)

    @staticmethod
    def _describe_minigame_mask(mg_type: int) -> Tuple[str, int]:
        """Giải mã bitmask mini-game từ RECV 0x5e: 1=Linh Hoàn, 2=Thủy Tiễn, 4=Ngư Ảnh, 8=Linh Đang (Chuông)."""
        names: List[str] = []
        if mg_type & 1:
            names.append("🎯 Linh Hoàn (Kim quay - Space)")
        if mg_type & 2:
            names.append("🏹 Thủy Tiễn (Bấm mũi tên)")
        if mg_type & 4:
            names.append("🐟 Ngư Ảnh (Click 3 bóng cá)")
        if mg_type & 8:
            names.append("🔔 Linh Đang (Bấm 1/2/3 khi chuông chạm đáy)")
        if not names and mg_type > 0:
            names.append(f"🎮 Mini-game #{mg_type}")
        return (" → ".join(names), max(1, len(names)) if mg_type > 0 else 0)

    @staticmethod
    def _parse_slot_key_indices(sk: str) -> Optional[Tuple[int, int]]:
        if len(sk) >= 4 and sk[0] == "G" and "S" in sk:
            try:
                g_s, s_s = sk[1:].split("S", 1)
                return (int(g_s) - 1, int(s_s) - 1)
            except ValueError:
                return None
        return None

    def _get_slot_by_key(self, sk: str):
        parsed = self._parse_slot_key_indices(sk)
        if parsed is None:
            return None
        g_i, s_i = parsed
        groups = self.context.get_groups()
        if 0 <= g_i < len(groups) and 0 <= s_i < len(groups[g_i].slots):
            return groups[g_i].slots[s_i]
        return None

    def _selected_slot_keys(self) -> List[str]:
        # Dùng `not cb.isHidden()` thay vì `cb.isVisible()` để khi thu gọn Sidebar hoặc chuyển sang tab module khác,
        # danh sách acc đã tick (Câu cá & Tự Kéo Cá Kình) KHÔNG bao giờ bị rỗng / 'Bỏ chọn'!
        return [
            self._slot_check_keys[i]
            for i, cb in enumerate(self._slot_checks)
            if (not cb.isHidden()) and cb.isChecked()
        ]

    def _enqueue_mg_focus(self, slot_key: str) -> int:
        """Đưa slot vào hàng đợi Mini-game. Trả về thứ tự (1 = đang cầm màn chính, >=2 = chờ lượt)."""
        if slot_key not in self._mg_focus_queue:
            self._mg_focus_queue.append(slot_key)
        pos = self._mg_focus_queue.index(slot_key) + 1
        if pos == 1 and bool(self.cfg.get("auto_focus_minigame", True)):
            idx = self._parse_slot_key_indices(slot_key)
            if idx is not None:
                self.focus_slot_requested.emit(idx[0], idx[1])
        return pos

    def _release_mg_focus(self, slot_key: str) -> None:
        """Giải phóng lượt Mini-game của slot vừa xong và tự động chuyển ngay sang acc kế tiếp đang chờ!"""
        if slot_key not in self._mg_focus_queue:
            return
        was_head = self._mg_focus_queue[0] == slot_key
        self._mg_focus_queue = [k for k in self._mg_focus_queue if k != slot_key]
        self._mg_focus_queue = [
            k for k in self._mg_focus_queue
            if k in self._sessions and self._sessions[k].get("state") == "challenge_wait"
        ]
        if was_head and self._mg_focus_queue and bool(self.cfg.get("auto_focus_minigame", True)):
            nxt_sk = self._mg_focus_queue[0]
            idx = self._parse_slot_key_indices(nxt_sk)
            if idx is not None:
                self.focus_slot_requested.emit(idx[0], idx[1])
                nxt_sl = self._get_slot_by_key(nxt_sk)
                nxt_nm = nxt_sl.display_name if nxt_sl else nxt_sk
                _fish_log(f"MG_QUEUE [{nxt_nm}] auto-switched to main screen (queue_left={len(self._mg_focus_queue)})")

    def _notify_minigame_incoming(self, slot_key: str, sl, mg_type: int) -> None:
        desc, _cnt = self._describe_minigame_mask(mg_type)
        sname = sl.display_name if sl else slot_key
        auto_ld = bool(self.cfg.get("auto_linh_dang", True))
        auto_cv = bool(self.cfg.get("auto_mg_cv", True))
        handled_mask = (8 if auto_ld else 0) | (7 if auto_cv else 0)
        # Nếu mọi mini-game trong đợt (kể cả combo 2/3 mini-game) đều đã có bộ tự chơi bật -> chạy nền, KHÔNG cướp màn hình chính!
        known_bits = mg_type & 15
        if known_bits > 0 and (known_bits & ~handled_mask) == 0:
            self._append_history(f"[{sname}] 🎮 Tự chơi nền: {desc}...")
            _fish_log(f"MG_ALERT [{sname}] mg_type={mg_type} mode=AUTO_BG desc={desc}")
            self.context.show_toast(
                f"🎮 Tự chơi Mini-game · {sname}",
                f"{desc} (đang tự xử lý trong nền...)",
                accent_color="#56d364",
                timeout_ms=4000,
            )
            return
        q_pos = self._enqueue_mg_focus(slot_key)
        q_tag = f" (Chờ lượt #{q_pos})" if q_pos > 1 else ""
        self._append_history(f"[{sname}] 🌟 Mini-game{q_tag}: {desc}!")
        _fish_log(f"MG_ALERT [{sname}] mg_type={mg_type} queue_pos={q_pos} desc={desc}")
        try:
            from modules.boss_radar import play_sfx_profile
            play_sfx_profile("chime_calm")
        except Exception as _exc:
            log_suppressed('fishing_helper._notify_minigame_incoming', _exc)
        body = (
            f"{desc}\n⏳ Đang xếp hàng #{q_pos} — xong tab hiện tại sẽ tự chuyển sang {sname}!"
            if q_pos > 1
            else f"{desc}\nHãy thao tác tay trên tab {sname}!"
        )
        self.context.show_toast(
            f"🌟 Mini-game Câu Cá · {sname}{q_tag}",
            body,
            accent_color="#f2cc60",
            timeout_ms=9000,
        )

    def move_slot(self, group_idx: int, from_idx: int, to_idx: int) -> None:
        """Cập nhật target_slot_keys nếu các tab câu cá bị kéo thả đổi vị trí."""
        if from_idx == to_idx or not (0 <= from_idx < 4 and 0 <= to_idx < 4):
            return
        g_num = group_idx + 1
        keys = [f"G{g_num}S{i + 1}" for i in range(4)]
        order = list(range(4))
        order.insert(to_idx, order.pop(from_idx))
        old_list = list(self.cfg.get("target_slot_keys") or [])
        new_list: List[str] = []
        for sk in old_list:
            if sk in keys:
                new_i = order.index(keys.index(sk))
                new_list.append(keys[new_i])
            else:
                new_list.append(sk)
        self.cfg["target_slot_keys"] = new_list
        if new_list:
            self.cfg["target_slot_key"] = new_list[0]
        self.context.save_module_config(self.module_id, self.cfg)
        self.refresh_slots()

    def _update_game_clock(self) -> None:
        now = datetime.now()
        m = now.minute
        s = now.second
        if m < 5:
            phase = "🌅 Bình minh"
            rem_min = 5 - m
            color = "#f2cc60"
        elif m < 35:
            phase = "☀ Ban ngày"
            rem_min = 35 - m
            color = "#79c0ff"
        elif m < 40:
            phase = "🌇 Hoàng hôn"
            rem_min = 40 - m
            color = "#ffa657"
        else:
            phase = "🌙 Ban đêm (Cá quý!)"
            rem_min = 60 - m
            color = "#d2a8ff"
        rem_total = max(0, rem_min * 60 - s)
        rm, rs = divmod(rem_total, 60)
        self.lbl_clock.setText(f"{phase}  ·  đổi sau {rm:02d}:{rs:02d}")
        self.lbl_clock.setStyleSheet(
            f"background-color: #16202e; color: {color}; border: 1px solid #2b4568; "
            "border-radius: 4px; padding: 4px 6px; font-size: 11px; font-weight: bold;"
        )

    def _toggle_running(self) -> None:
        if self._running:
            self._stop_fishing("Người dùng bấm dừng")
        else:
            self._start_fishing()

    def _make_session(self, initial_delay: float = 0.0) -> Dict[str, Any]:
        now = time.monotonic()
        return {
            "state": "cooldown" if initial_delay > 0.0 else "casting",
            "state_ts": now,
            "cast_hold_sec": random.uniform(0.62, 0.94),
            "bite_delay_sec": 0.24,
            "cooldown_sec": initial_delay,
            "aim_offset_frac": 0.0,
            "hyst_frac": 0.15,
            "next_aim_drift_ts": 0.0,
            "hidden_warn_ts": 0.0,
            "next_fake_miss_in": random.randint(20, 30),
            "challenge_alerted": False,
            "pending_mg_type": 0,
            "pending_mg_remaining": 0,
            "last_bite_cast_id": -1,
            "last_bite_difficulty": 60,
            "prev_needle_x": None,
            "no_bar_logged": False,
            "bar_lost_since": 0.0,
            "custom_label": "",
            "last_cv_log_ts": 0.0,
            "last_space_cmd": None,
            "last_roi_img": None,
            "cv_frames": 0,
            "cv_no_bar_frames": 0,
            "ld_prev_lit": [False, False, False],
            "ld_last_press": [0.0, 0.0, 0.0],
            "ld_last_any_press": 0.0,
            "ld_next_gap": 0.85,
            "ld_press_count": 0,
            "ld_armed": False,
            "lh_prev_arc": None,
            "lh_last_press": 0.0,
            "lh_press_count": 0,
            "tt_last_press": 0.0,
            "tt_next_gap": 0.25,
            "tt_last_cluster_cnt": -1,
            "tt_press_count": 0,
            "na_last_click": 0.0,
            "na_next_gap": 0.55,
            "na_click_count": 0,
            "hold_falling_since": 0.0,
            "prev_g_mid": None,
        }

    def _start_slot_session(self, slot_key: str, sl, initial_delay: float = 0.0) -> None:
        sl.set_fishing_active(True)
        self._sessions[slot_key] = self._make_session(initial_delay=initial_delay)
        self._append_history(f"[{sl.display_name}] ▶ Bắt đầu câu cá")
        self.context.log("Câu cá", f"▶ Bắt đầu tự câu cá trên [{sl.display_name}]")

    def _stop_slot_session(self, slot_key: str, reason: str = "") -> None:
        sess = self._sessions.pop(slot_key, None)
        if sess is None:
            return
        self._release_mg_focus(slot_key)
        sl = self._get_slot_by_key(slot_key)
        sname = sl.display_name if sl is not None else slot_key
        if sl is not None:
            sl.set_fishing_active(False)
            if sl.is_open:
                sl.set_space_key_bg(False)
        if reason:
            _fish_log(f"STOP [{sname}] reason={reason}")
            self._append_history(f"[{sname}] ⏹ Dừng: {reason}")
            self.context.log("Câu cá", f"⏹ Dừng câu cá [{sname}] ({reason})")

    def _start_fishing(self) -> None:
        selected = self._selected_slot_keys()
        if not selected:
            self._append_history("⚠ Hãy tick chọn ít nhất 1 cửa sổ để câu cá!")
            return
        open_targets = []
        for sk in selected:
            sl = self._get_slot_by_key(sk)
            if sl is not None and sl.is_open:
                open_targets.append((sk, sl))
        if not open_targets:
            self._append_history("⚠ Các cửa sổ đã chọn đều chưa mở game!")
            return

        self._running = True
        self._sessions.clear()
        for idx, (sk, sl) in enumerate(open_targets):
            # Lệch pha quăng cần nhẹ (0.0s, 0.35s, 0.70s...) để tự nhiên & không dồn cùng 1ms
            self._start_slot_session(sk, sl, initial_delay=idx * 0.35)

        self.btn_toggle.setText(f"⏹ Dừng câu cá ({len(self._sessions)} acc)")
        self.btn_toggle.setObjectName("DangerBtn")
        self.btn_toggle.style().unpolish(self.btn_toggle)
        self.btn_toggle.style().polish(self.btn_toggle)
        self._tick_timer.start()
        self._refresh_state_label()

    def _stop_fishing(self, reason: str = "") -> None:
        if not self._running and not self._sessions:
            return
        self._running = False
        if not self._ca_kinh_enabled:
            self._tick_timer.stop()
        for sk in list(self._sessions.keys()):
            self._stop_slot_session(sk, reason if len(self._sessions) <= 1 else "")
        self.btn_toggle.setText("▶ Bắt đầu câu cá")
        self.btn_toggle.setObjectName("PrimaryBtn")
        self.btn_toggle.style().unpolish(self.btn_toggle)
        self.btn_toggle.style().polish(self.btn_toggle)
        if self._ca_kinh_enabled:
            self._refresh_state_label()
        else:
            self._set_state_label("Đang tắt", "#8b949e")
        if reason:
            self._append_history(f"⏹ Dừng tất cả: {reason}")
            self.context.log("Câu cá", f"⏹ Đã dừng câu cá ({reason})")

    def _toggle_ca_kinh(self) -> None:
        if self._ca_kinh_enabled:
            self._stop_ca_kinh("Người dùng bấm tắt")
        else:
            self._start_ca_kinh()

    def _start_ca_kinh(self) -> None:
        selected = self._selected_slot_keys()
        if not selected:
            self._append_history("⚠ Hãy tick chọn ít nhất 1 cửa sổ để kéo Cá Kình!")
            return
        self._ca_kinh_enabled = True
        self._ca_kinh_active_slots.clear()
        self._ca_kinh_state.clear()
        self.btn_ca_kinh.setText("🐋 Tự Kéo Cá Kình: BẬT (đang canh)")
        self.btn_ca_kinh.setStyleSheet(
            "QPushButton { background-color: #1b4332; color: #56d364; border: 1px solid #2ea043; "
            "border-radius: 4px; font-size: 11px; font-weight: bold; } "
            "QPushButton:hover { background-color: #23533f; }"
        )
        if not self._tick_timer.isActive():
            self._tick_timer.start()
        self._append_history(f"🐋 Bật Tự Kéo Cá Kình ({len(selected)} cửa sổ) — tự kéo ngay khi thấy thanh Kéo Kình!")
        _fish_log(f"CA_KINH START slots={selected}")
        self._refresh_state_label()

    def _release_ca_kinh_slot(self, slot_key: str, reason: str = "") -> None:
        was_active = slot_key in self._ca_kinh_active_slots
        self._ca_kinh_active_slots.discard(slot_key)
        self._ca_kinh_state.pop(slot_key, None)
        sl = self._get_slot_by_key(slot_key)
        if sl is not None and sl.is_open and was_active:
            sl.set_space_key_bg(False, force=True)
            if reason:
                _fish_log(f"CA_KINH_END [{sl.display_name}] {reason}")
                self._append_history(f"[{sl.display_name}] 🐋 Xong pha Kéo Kình ({reason}) -> đã nhả Space!")

    def _stop_ca_kinh(self, reason: str = "") -> None:
        if not self._ca_kinh_enabled:
            return
        self._ca_kinh_enabled = False
        for sk in list(self._ca_kinh_active_slots | set(self._ca_kinh_state.keys())):
            self._release_ca_kinh_slot(sk, "")
        self._ca_kinh_active_slots.clear()
        self._ca_kinh_state.clear()
        if not self._running:
            self._tick_timer.stop()
        self.btn_ca_kinh.setText("🐋 Tự Kéo Cá Kình: TẮT")
        self.btn_ca_kinh.setStyleSheet(
            "QPushButton { background-color: #16202e; color: #79c0ff; border: 1px solid #2b4568; "
            "border-radius: 4px; font-size: 11px; font-weight: bold; } "
            "QPushButton:hover { background-color: #1f2f44; }"
        )
        _fish_log(f"CA_KINH STOP reason={reason}")
        if reason:
            self._append_history(f"🐋 Tắt Tự Kéo Cá Kình ({reason})")
        self._refresh_state_label()

    def _enter_slot_state(self, slot_key: str, new_state: str, custom_label: str = "") -> None:
        sess = self._sessions.get(slot_key)
        if sess is None:
            return
        old_state = sess["state"]
        if old_state == "challenge_wait" and new_state != "challenge_wait":
            self._release_mg_focus(slot_key)
        sess["state"] = new_state
        sess["state_ts"] = time.monotonic()
        sess["custom_label"] = custom_label
        sl = self._get_slot_by_key(slot_key)
        sname = sl.display_name if sl is not None else slot_key
        _fish_log(f"STATE [{sname}] {old_state} -> {new_state}" + (f" ({custom_label})" if custom_label else ""))
        if new_state == "casting":
            sess["cv_frames"] = 0
            sess["cv_no_bar_frames"] = 0
            sess["last_space_cmd"] = None
            get_verifier().begin("FISHING", slot_key, sname, detail="CAST", timeout_sec=130.0)
        elif new_state == "challenge_wait":
            sess["ld_prev_lit"] = [False, False, False]
            sess["ld_last_press"] = [0.0, 0.0, 0.0]
            sess["ld_last_any_press"] = 0.0
            sess["ld_next_gap"] = random.uniform(0.76, 0.98)
            sess["ld_press_count"] = 0
            sess["ld_armed"] = False
            sess["lh_prev_arc"] = None
            sess["lh_last_press"] = 0.0
            sess["lh_press_count"] = 0
            sess["tt_last_press"] = 0.0
            sess["tt_next_gap"] = random.uniform(0.22, 0.30)
            sess["tt_last_cluster_cnt"] = -1
            sess["tt_press_count"] = 0
            sess["na_last_click"] = 0.0
            sess["na_next_gap"] = random.uniform(0.48, 0.68)
            sess["na_click_count"] = 0
        elif new_state == "reeling":
            sess["bar_lost_since"] = 0.0
            sess["cv_frames"] = 0
            sess["cv_no_bar_frames"] = 0
            sess["last_space_cmd"] = None
            sess["hold_falling_since"] = 0.0
            sess["prev_g_mid"] = None
            if sl is not None and sl.is_open:
                sl.set_space_key_bg(False, force=True)
            get_verifier().step("FISHING", slot_key, "REEL_START")
        elif new_state in ("cooldown", "waiting", "challenge_wait"):
            if sl is not None and sl.is_open:
                sl.set_space_key_bg(False, force=True)
        self._refresh_state_label()

    def _refresh_state_label(self) -> None:
        if not self._running and not self._ca_kinh_enabled:
            self._set_state_label("Đang tắt", "#8b949e")
            return
        if self._ca_kinh_enabled:
            n_ck = len(self._ca_kinh_active_slots)
            self.btn_ca_kinh.setText(
                f"🐋 Đang Kéo Cá Kình ({n_ck} acc)!" if n_ck > 0 else "🐋 Tự Kéo Cá Kình: BẬT (đang canh)"
            )
        if not self._running or not self._sessions:
            if self._ca_kinh_enabled:
                n_ck = len(self._ca_kinh_active_slots)
                self._set_state_label(
                    f"🐋 Đang kéo Cá Kình ({n_ck} acc)" if n_ck > 0 else "🐋 Đang canh thanh Kéo Cá Kình...",
                    "#56d364" if n_ck > 0 else "#79c0ff",
                )
            else:
                self._set_state_label("Đang tắt", "#8b949e")
            return
        self.btn_toggle.setText(f"⏹ Dừng câu cá ({len(self._sessions)} acc)")
        short_map = {
            "casting": "🎣 Quăng cần",
            "wait_ack": "🌊 Đợi phao",
            "waiting": "⏳ Chờ cá",
            "bite_delay": "❗ Giật cần",
            "reeling": "💪 Kéo cá",
            "challenge_wait": "🌟 Mini-game (bấm tay!)",
            "cooldown": "😌 Nghỉ nhịp",
        }
        parts = []
        any_mg = False
        any_reel = False
        for sk, sess in self._sessions.items():
            sl = self._get_slot_by_key(sk)
            nm = sl.display_name if sl is not None else sk
            if sk in self._ca_kinh_active_slots:
                any_reel = True
                parts.append(f"[{nm}] 🐋 Đang kéo Cá Kình")
                continue
            st = sess["state"]
            if st == "challenge_wait":
                any_mg = True
            elif st == "reeling":
                any_reel = True
            lbl = sess.get("custom_label") or short_map.get(st, st)
            parts.append(f"[{nm}] {lbl}")
        color = "#f2cc60" if any_mg else ("#56d364" if any_reel else "#79c0ff")
        self._set_state_label("\n".join(parts), color)

    def _set_state_label(self, text: str, color: str) -> None:
        prefix = "" if "\n" in text else "Trạng thái: "
        self.lbl_state.setText(f"{prefix}{text}")
        self.lbl_state.setStyleSheet(f"color: {color}; font-size: 10px; font-weight: bold; border: none;")

    def _update_stats_label(self) -> None:
        total = self._caught_count + self._missed_count
        pct = int(round(self._caught_count * 100.0 / total)) if total > 0 else 0
        self.lbl_stats.setText(f"🐟 Trúng: {self._caught_count}  |  ❌ Hụt: {self._missed_count}  |  🎯 {pct}%")

    def _append_history(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.history_list.insertItem(0, f"[{ts}] {msg}")
        while self.history_list.count() > 80:
            self.history_list.takeItem(self.history_list.count() - 1)

    def _clear_stats(self) -> None:
        self._caught_count = 0
        self._missed_count = 0
        self._update_stats_label()
        self.history_list.clear()

    # ==================== NHẬN SỰ KIỆN WEBSOCKET TỪ MAIN ====================

    def handle_fishing_event(self, slot_key: str, ev: dict) -> None:
        sess = self._sessions.get(slot_key)
        etype = ev.get("type", "")
        if sess is None:
            # Cho phép bộ Tự học MG ghi cả khi người chơi câu tay ở ô chưa tick trong lưới 2×2
            if slot_key not in self._selected_slot_keys() and not (
                self._mg_recorder.enabled and etype in ("state_5e", "challenge_done", "caught", "missed")
            ):
                return
        if sess is not None and etype in ("state_5e", "cast_ack", "reel_start", "reel_end", "result", "bite"):
            sess["last_fish_rx_ts"] = time.monotonic()
        sl = self._get_slot_by_key(slot_key)
        sname = sl.display_name if sl is not None else slot_key

        if etype == "state_5e":
            phase = int(ev.get("phase", 0) or 0)
            cast_id = int(ev.get("cast_id", 0) or 0)
            difficulty = int(ev.get("difficulty", 0) or 0)
            mg_type = int(ev.get("mg_type", 0) or 0)
            # Tự kích hoạt ghi học 4 lớp ngay cả khi người chơi đang câu tay (không cần bật nút Bắt đầu câu cá!)
            if mg_type > 0 and self._mg_recorder.enabled and sl is not None:
                _mg_desc_rec, _ = self._describe_minigame_mask(mg_type)
                self._mg_recorder.start_session(slot_key, sl, mg_type, _mg_desc_rec, cast_id=cast_id)
            if sess is None:
                return
            sess["last_fish_rx_ts"] = time.monotonic()
            if cast_id > 0 and difficulty > 0 and cast_id != sess["last_bite_cast_id"]:
                sess["last_bite_cast_id"] = cast_id
                sess["last_bite_difficulty"] = difficulty
                sess["prev_needle_x"] = None
                sess["no_bar_logged"] = False
                sess["pending_mg_type"] = mg_type
                _desc, mg_cnt = self._describe_minigame_mask(mg_type)
                sess["pending_mg_remaining"] = mg_cnt
                diag_log("FISHING", f"[{sname}] RECV 0x5e BITE phase={phase} cast={cast_id} diff={difficulty} rarity={ev.get('rarity')} mg_type={mg_type}")
                _fish_log(f"BITE [{sname}] phase={phase} cast={cast_id} diff={difficulty} rarity={ev.get('rarity')} mg_type={mg_type}")
                get_verifier().step("FISHING", slot_key, f"BITE(diff={difficulty},mg={mg_type})")
                if mg_type > 0:
                    sess["challenge_alerted"] = True
                    self._notify_minigame_incoming(slot_key, sl, mg_type)
                    if self._running and sess["state"] in ("bite_delay", "reeling"):
                        if sl is not None:
                            sl.set_space_key_bg(False)
                        self._enter_slot_state(slot_key, "challenge_wait", f"🌟 {_desc}")
                        return
                if self._running and sess["state"] in ("waiting", "wait_ack", "casting"):
                    if mg_type == 0 and bool(self.cfg.get("fake_miss_enabled", True)):
                        sess["next_fake_miss_in"] -= 1
                        if sess["next_fake_miss_in"] <= 0:
                            sess["next_fake_miss_in"] = random.randint(20, 30)
                            diag_log("FISHING", f"[{sname}] FAKE_MISS triggered via 0x5e (next in {sess['next_fake_miss_in']} casts)")
                            self._append_history(f"[{sname}] 🎲 Giả hụt tự nhiên")
                            sess["cooldown_sec"] = random.uniform(1.8, 2.8)
                            self._enter_slot_state(slot_key, "cooldown")
                            return
                    if sl is not None:
                        sl.set_space_key_bg(False)
                    sess["bite_delay_sec"] = random.uniform(0.18, 0.30)
                    self._enter_slot_state(slot_key, "bite_delay")
            return

        if etype == "cast_ack":
            if sess is None:
                return
            sess["pending_mg_type"] = 0
            sess["pending_mg_remaining"] = 0
            sess["challenge_alerted"] = False
            if self._running and sess["state"] in ("casting", "wait_ack"):
                if sl is not None:
                    sl.set_space_key_bg(False)
                if ev.get("ok", True):
                    get_verifier().step("FISHING", slot_key, "CAST_ACK")
                    self._enter_slot_state(slot_key, "waiting")
                else:
                    sess["cooldown_sec"] = random.uniform(1.1, 1.8)
                    self._enter_slot_state(slot_key, "cooldown")
        elif etype == "reel_start":
            if sess is None:
                return
            if self._running and sess["state"] in ("waiting", "bite_delay"):
                if sess["pending_mg_type"] > 0:
                    if sl is not None:
                        sl.set_space_key_bg(False)
                    desc, _ = self._describe_minigame_mask(sess["pending_mg_type"])
                    self._enter_slot_state(slot_key, "challenge_wait", f"🌟 {desc}")
                else:
                    sess["challenge_alerted"] = False
                    sess["aim_offset_frac"] = random.uniform(-0.16, 0.16)
                    sess["hyst_frac"] = random.uniform(0.10, 0.20)
                    sess["next_aim_drift_ts"] = time.monotonic() + random.uniform(0.28, 0.52)
                    self._enter_slot_state(slot_key, "reeling")
        elif etype == "challenge_done":
            if self._mg_recorder.is_recording(slot_key):
                ok_mg = bool(ev.get("ok", True))
                self._mg_recorder.finish_session(slot_key, outcome=("win" if ok_mg else "fail"))
            if sess is None:
                return
            if not ev.get("ok", True):
                diag_log("FISHING", f"[{sname}] RECV 62 9e 02 ok=False (Mini-game failed) -> cooldown")
                sess["pending_mg_type"] = 0
                sess["pending_mg_remaining"] = 0
                sess["challenge_alerted"] = False
                self._missed_count += 1
                self._update_stats_label()
                self._append_history(f"[{sname}] ❌ Mini-game thất bại — chuẩn bị quăng cần lại.")
                if self._running:
                    if sl is not None:
                        sl.set_space_key_bg(False)
                    sess["cooldown_sec"] = random.uniform(1.3, 2.0)
                    self._enter_slot_state(slot_key, "cooldown")
                return
            if sess["pending_mg_remaining"] > 0:
                sess["pending_mg_remaining"] -= 1
            if self._running and sess["state"] in ("challenge_wait", "reeling"):
                if sess["pending_mg_remaining"] > 0:
                    sess["state_ts"] = time.monotonic()
                    self._enter_slot_state(
                        slot_key, "challenge_wait", f"🌟 Mini-game kế tiếp (còn {sess['pending_mg_remaining']})"
                    )
                else:
                    sess["pending_mg_type"] = 0
                    sess["challenge_alerted"] = False
                    self._enter_slot_state(slot_key, "reeling")
        elif etype == "caught":
            if self._mg_recorder.is_recording(slot_key):
                self._mg_recorder.finish_session(slot_key, outcome="win", note=str(ev.get("text", "")))
            if sess is not None:
                sess["pending_mg_type"] = 0
                sess["pending_mg_remaining"] = 0
            self._caught_count += 1
            self._update_stats_label()
            txt = ev.get("text", "Câu được cá!")
            self._append_history(f"[{sname}] 🐟 {txt}")
            _fish_log(f"CAUGHT [{sname}] {txt}")
            if sess is not None:
                get_verifier().finish(
                    "FISHING",
                    slot_key,
                    "PASS",
                    f"{txt} (cv={sess.get('cv_frames',0)}, no_bar={sess.get('cv_no_bar_frames',0)})",
                    slot_name=sname,
                )
            if self._running and sess is not None:
                if sl is not None:
                    sl.set_space_key_bg(False)
                sess["cooldown_sec"] = random.uniform(1.7, 2.8)
                self._enter_slot_state(slot_key, "cooldown")
        elif etype == "missed":
            if self._mg_recorder.is_recording(slot_key):
                self._mg_recorder.finish_session(slot_key, outcome="fail", note=str(ev.get("text", "")))
            was_reeling = (sess is not None and sess.get("state") == "reeling")
            if sess is not None:
                sess["pending_mg_type"] = 0
                sess["pending_mg_remaining"] = 0
            self._missed_count += 1
            self._update_stats_label()
            txt = ev.get("text", "Hụt cá.")
            self._append_history(f"[{sname}] ❌ {txt}")
            dbg_fn = ""
            if was_reeling and sess is not None and sess.get("last_roi_img") is not None:
                dbg_fn = _save_fishing_debug_img(sess["last_roi_img"], sname, "missed")
            _fish_log(f"MISSED [{sname}] {txt} was_reeling={was_reeling}" + (f" img={dbg_fn}" if dbg_fn else ""))
            if sess is not None:
                get_verifier().finish(
                    "FISHING",
                    slot_key,
                    "FAIL",
                    f"{txt} (state={sess.get('state')}, cv={sess.get('cv_frames',0)}, no_bar={sess.get('cv_no_bar_frames',0)})" + (f" img={dbg_fn}" if dbg_fn else ""),
                    slot_name=sname,
                )
            if self._running and sess is not None:
                if sl is not None:
                    sl.set_space_key_bg(False)
                sess["cooldown_sec"] = random.uniform(1.4, 2.3)
                self._enter_slot_state(slot_key, "cooldown")
        elif etype == "no_bait":
            self._append_history(f"[{sname}] ⚠ Hết mồi câu!")
            if sess is not None:
                self._stop_slot_session(slot_key, "Hết mồi câu")
                self.context.show_toast(
                    f"🎣 Hết mồi câu · {sname}",
                    f"Tab {sname} đã hết mồi câu, tự động dừng riêng tab này.",
                    accent_color="#d29922",
                    timeout_ms=8000,
                )
                if not self._sessions:
                    self._stop_fishing("Tất cả cửa sổ đã hết mồi")
                else:
                    self._refresh_state_label()

    def handle_self_death(self, slot_key: str, is_dead: bool) -> None:
        if is_dead and slot_key in self._ca_kinh_active_slots:
            self._release_ca_kinh_slot(slot_key, "Nhân vật tử vong")
            self._refresh_state_label()
        if is_dead and self._running and slot_key in self._sessions:
            self._stop_slot_session(slot_key, "Nhân vật tử vong")
            if not self._sessions:
                self._stop_fishing("Tất cả cửa sổ đã dừng")
            else:
                self._refresh_state_label()

    # ==================== VÒNG LẶP ĐIỀU KHIỂN ~30 FPS ĐA CỬA SỔ ====================

    def _tick_ca_kinh(self, now: float) -> None:
        """Quét thanh Kéo Cá Kình (trên-giữa 0.26, 0.22, 0.40, 0.10) đa cửa sổ; tự nhường câu cá & tự bồi phím 2 chiều."""
        selected = self._selected_slot_keys()
        sel_set = set(selected)
        # Giải phóng slot bị bỏ tick chọn hoặc đóng
        for old_sk in list(self._ca_kinh_active_slots | set(self._ca_kinh_state.keys())):
            if old_sk not in sel_set:
                self._release_ca_kinh_slot(old_sk, "Bỏ chọn")

        changed_active = False
        for sk in selected:
            sl = self._get_slot_by_key(sk)
            if sl is None or not sl.is_open:
                if sk in self._ca_kinh_active_slots:
                    self._release_ca_kinh_slot(sk, "Tab đã đóng")
                    changed_active = True
                continue
            st = self._ca_kinh_state.setdefault(sk, {
                "last_scan_ts": 0.0,
                "last_seen_ts": 0.0,
                "prev_needle_x": None,
                "prev_g_mid": None,
                "last_space_cmd": None,
                "stuck_since": 0.0,
                "last_log_ts": 0.0,
            })
            is_active = sk in self._ca_kinh_active_slots
            # Khi chưa thấy thanh kéo -> quét nhẹ 5Hz (200ms); khi đang kéo -> 30Hz (33ms)!
            if not is_active and (now - st["last_scan_ts"]) < 0.20:
                continue
            st["last_scan_ts"] = now
            if is_active:
                sl.boost_fps_temporarily(2.0)

            img = sl.grab_view_image(0.26, 0.22, 0.40, 0.10)
            if img is None:
                if is_active and (now - st["last_seen_ts"]) >= 0.65:
                    self._release_ca_kinh_slot(sk, "Tab ẩn / kết thúc")
                    changed_active = True
                continue

            info = analyze_ca_kinh_roi(img, prev_needle_x=st["prev_needle_x"] if is_active else None)
            if not info.get("has_bar"):
                if is_active and (now - st["last_seen_ts"]) >= 0.65:
                    self._release_ca_kinh_slot(sk, "Thanh kéo đã đóng")
                    changed_active = True
                continue

            st["last_seen_ts"] = now
            if not is_active:
                self._ca_kinh_active_slots.add(sk)
                st["prev_needle_x"] = None
                st["prev_g_mid"] = None
                st["last_space_cmd"] = None
                st["stuck_since"] = 0.0
                sl.set_space_key_bg(False, force=True)
                _fish_log(f"CA_KINH_BEGIN [{sl.display_name}] roi={img.width()}x{img.height()} y={info.get('bar_y')}")
                self._append_history(f"[{sl.display_name}] 🐋 Phát hiện thanh Kéo Cá Kình -> Tự kéo!")
                changed_active = True

            needle = info.get("needle_x")
            if needle is None:
                continue
            needle_f = float(needle)
            bar_span = max(60.0, float(info.get("bar_right", 0.0)) - float(info.get("bar_left", 0.0)))
            if st["prev_needle_x"] is not None and abs(needle_f - st["prev_needle_x"]) > max(85.0, bar_span * 0.36):
                continue

            vel_n = 0.0 if st["prev_needle_x"] is None else (needle_f - st["prev_needle_x"])
            st["prev_needle_x"] = needle_f

            g_left = float(info["green_left"])
            g_right = float(info["green_right"])
            g_mid = float(info["green_mid"])
            g_half = max(4.0, (g_right - g_left) * 0.5)
            vel_g = 0.0 if st["prev_g_mid"] is None else max(-12.0, min(12.0, g_mid - st["prev_g_mid"]))
            st["prev_g_mid"] = g_mid

            # Dự đoán kép: đón trước cả đà kim lẫn tốc độ trượt của vùng xanh di chuyển!
            pred_needle = needle_f + vel_n * 0.45
            pred_target = g_mid + vel_g * 0.40
            hyst = max(1.5, g_half * 0.10)
            safe_pad = min(7.0, g_half * 0.42)

            space_cmd: Optional[bool] = None
            if pred_needle <= g_left + safe_pad:
                space_cmd = True
            elif pred_needle >= g_right - safe_pad:
                space_cmd = False
            elif pred_needle < pred_target - hyst:
                space_cmd = True
            elif pred_needle > pred_target + hyst:
                space_cmd = False

            if space_cmd is not None:
                force_sp = False
                stuck_wrong = (
                    (space_cmd and vel_n <= 0.0 and needle_f < pred_target)
                    or ((not space_cmd) and vel_n >= 0.0 and needle_f > pred_target)
                )
                if stuck_wrong:
                    if st["stuck_since"] <= 0.0:
                        st["stuck_since"] = now
                    elif (now - st["stuck_since"]) >= 0.16:
                        force_sp = True
                        st["stuck_since"] = now
                else:
                    st["stuck_since"] = 0.0

                sl.set_space_key_bg(space_cmd, force=force_sp)
                flipped = (space_cmd != st["last_space_cmd"]) or force_sp
                if flipped or (now - st["last_log_ts"]) >= 0.35:
                    st["last_log_ts"] = now
                    st["last_space_cmd"] = space_cmd
                    cmd_lbl = ("HOLD!" if space_cmd else "REL!") if force_sp else ("HOLD" if space_cmd else "REL")
                    _fish_log(
                        f"CA_KINH [{sl.display_name}] g=[{g_left:.0f}..{g_right:.0f}] vg={vel_g:+.1f} "
                        f"n={needle_f:.1f} vn={vel_n:+.1f} -> {cmd_lbl}"
                    )

        if changed_active:
            self._refresh_state_label()

    def _tick(self) -> None:
        now = time.monotonic()
        if self._ca_kinh_enabled:
            self._tick_ca_kinh(now)
        if not self._running:
            return
        if not self._sessions:
            self._stop_fishing()
            return

        for slot_key, sess in list(self._sessions.items()):
            # Nhường 100% quyền phím Space cho Kéo Cá Kình khi acc đang hiện thanh Kéo Kình!
            if slot_key in self._ca_kinh_active_slots:
                continue
            sl = self._get_slot_by_key(slot_key)
            if sl is None or not sl.is_open:
                self._stop_slot_session(slot_key, "Tab câu cá đã đóng")
                continue
            self._tick_one_slot(slot_key, sl, sess, now)

        if self._running and not self._sessions:
            self._stop_fishing("Không còn cửa sổ nào đang mở")

    @staticmethod
    def _run_mg_cv_job(kind: str, img: QImage, prev_arc: Optional[Tuple[float, float]] = None) -> dict:
        """Hàm thuần tính toán pixel chạy trên luồng nền ComputeWorker (an toàn 100% với QImage độc lập)."""
        if kind == "lh":
            return {"kind": "lh", "res": _mg_cv.analyze_linh_hoan_roi(img, prev_arc=prev_arc)}
        if kind == "tt":
            return {"kind": "tt", "res": _mg_cv.analyze_thuy_tien_roi(img)}
        if kind == "na":
            return {"kind": "na", "res": _mg_cv.analyze_ngu_anh_roi(img)}
        if kind == "ld":
            return {"kind": "ld", "golds": analyze_linh_dang_roi(img), "w": img.width()}
        return {"kind": kind}

    def _on_compute_cv_result(self, slot_key: str, task_key: str, payload: Any) -> None:
        """Nhận kết quả CV từ luồng nền về Qt Main Thread và thực thi thao tác nền tức thì."""
        if task_key != "mg_cv" or not isinstance(payload, dict):
            return
        sess = self._sessions.get(slot_key)
        if not self._running or sess is None or sess.get("state") != "challenge_wait":
            return
        sl = self._get_slot_by_key(slot_key)
        if sl is None or not sl.is_open:
            return
        now = time.monotonic()
        kind = str(payload.get("kind") or "")

        if kind == "lh":
            lh_res = payload.get("res") or {}
            if lh_res.get("has_clock"):
                if int(lh_res.get("g_cnt", 0) or 0) >= 8:
                    sess["lh_prev_arc"] = (float(lh_res["g_mid"]), float(lh_res["half_span"]))
                if lh_res.get("in_arc") and (now - float(sess.get("lh_last_press", 0.0))) >= 0.55:
                    sess["lh_last_press"] = now
                    sess["lh_prev_arc"] = None
                    sess["lh_press_count"] = int(sess.get("lh_press_count", 0)) + 1
                    sl.tap_space_bg(55)
                    _fish_log(
                        f"LINH_HOAN [{sl.display_name}] press#{sess['lh_press_count']} "
                        f"g_mid={lh_res['g_mid']:.1f}±{lh_res['half_span']:.1f} n_ang={lh_res['n_ang']:.1f} err={lh_res['err']:+.1f}"
                    )
        elif kind == "tt":
            tt_res = payload.get("res") or {}
            if tt_res.get("has_arrow"):
                c_cnt = int(tt_res.get("cluster_count", 0) or 0)
                prev_cc = int(sess.get("tt_last_cluster_cnt", -1))
                if c_cnt != prev_cc or (now - float(sess.get("tt_last_press", 0.0))) >= 0.60:
                    direction = str(tt_res["direction"])
                    sess["tt_last_press"] = now
                    sess["tt_last_cluster_cnt"] = c_cnt
                    sess["tt_next_gap"] = random.uniform(0.22, 0.32)
                    sess["tt_press_count"] = int(sess.get("tt_press_count", 0)) + 1
                    sl.tap_arrow_bg(direction)
                    _fish_log(
                        f"THUY_TIEN [{sl.display_name}] press#{sess['tt_press_count']} dir={direction} "
                        f"clusters={c_cnt} score={tt_res.get('score')}"
                    )
        elif kind == "na":
            na_res = payload.get("res") or {}
            if na_res.get("has_fish"):
                nx_c = max(0.425, min(0.575, float(na_res["nx"]) + random.uniform(-0.004, 0.004)))
                ny_c = max(0.425, min(0.735, float(na_res["ny"]) + random.uniform(-0.004, 0.004)))
                sess["na_last_click"] = now
                sess["na_next_gap"] = random.uniform(0.48, 0.68)
                sess["na_click_count"] = int(sess.get("na_click_count", 0)) + 1
                sl.click_canvas_frac_bg(nx_c, ny_c)
                _fish_log(
                    f"NGU_ANH [{sl.display_name}] click#{sess['na_click_count']} "
                    f"nx={nx_c:.4f} ny={ny_c:.4f} dark={na_res.get('dark_cnt')}"
                )
        elif kind == "ld":
            golds = payload.get("golds") or (0, 0, 0)
            ld_w = int(payload.get("w", 200) or 200)
            is_mini_ld = ld_w < 120
            thr = 2 if is_mini_ld else 6
            gold_hi = 14 if is_mini_ld else 55
            if not sess.get("ld_armed", False):
                if max(golds) < thr:
                    sess["ld_armed"] = True
                    sess["ld_prev_lit"] = [False, False, False]
            else:
                prev_lit = sess["ld_prev_lit"]
                last_p = sess["ld_last_press"]
                can_press_any = (now - float(sess.get("ld_last_any_press", 0.0))) >= float(sess.get("ld_next_gap", 0.85))
                for bi in range(3):
                    is_lit = (thr <= golds[bi] <= gold_hi)
                    was_lit = prev_lit[bi]
                    prev_lit[bi] = is_lit
                    if is_lit and (not was_lit) and can_press_any and (now - last_p[bi]) >= 0.60:
                        last_p[bi] = now
                        sess["ld_last_any_press"] = now
                        sess["ld_next_gap"] = random.uniform(0.76, 0.98)
                        sess["ld_press_count"] = int(sess.get("ld_press_count", 0)) + 1
                        react_ms = random.randint(55, 105)
                        key_s = str(bi + 1)
                        QTimer.singleShot(
                            react_ms,
                            lambda s=sl, ks=key_s: s.is_open and s.tap_skill_key_bg(ks),
                        )
                        _fish_log(
                            f"LINH_DANG [{sl.display_name}] press={bi + 1} delay={react_ms}ms gold={list(golds)} "
                            f"w={ld_w} thr={thr} cnt={sess['ld_press_count']}"
                        )
                        can_press_any = False
                        break

    def _tick_one_slot(self, slot_key: str, sl, sess: Dict[str, Any], now: float) -> None:
        if "last_fish_rx_ts" not in sess:
            sess["last_fish_rx_ts"] = now
        if (now - float(sess.get("last_fish_rx_ts", now))) >= 60.0:
            self._stop_slot_session(slot_key, "60s không có phản hồi câu (hết tinh lực/mồi) -> tự nhả khóa Auto")
            return
        elapsed = now - sess["state_ts"]
        st = sess["state"]

        # 1. Pha lấy đà quăng cần (giữ Space 0.62–0.94s rồi nhả)
        if st == "casting":
            if elapsed < sess["cast_hold_sec"]:
                sl.set_space_key_bg(True)
            else:
                sl.set_space_key_bg(False)
                self._enter_slot_state(slot_key, "wait_ack")
            return

        # 2. Chờ xác nhận phao xuống nước (RECV 62 9a 02 01)
        if st == "wait_ack":
            sl.set_space_key_bg(False)
            if elapsed >= 2.2:
                _fish_log(f"WARN [{sl.display_name}] wait_ack timeout 2.2s -> recast")
                get_verifier().finish("FISHING", slot_key, "TIMEOUT", "Không nhận cast_ack (62 9a 02) sau 2.2s", slot_name=sl.display_name)
                sess["cast_hold_sec"] = random.uniform(0.62, 0.94)
                self._enter_slot_state(slot_key, "casting")
            return

        # 3. Chờ nghỉ tự nhiên giữa 2 lượt câu
        if st == "cooldown":
            sl.set_space_key_bg(False)
            if elapsed >= sess["cooldown_sec"]:
                sess["cast_hold_sec"] = random.uniform(0.62, 0.94)
                self._enter_slot_state(slot_key, "casting")
            return

        # 4. Pha phản xạ người thật trước khi bấm giật Space (180–310ms)
        if st == "bite_delay":
            if elapsed < sess["bite_delay_sec"]:
                return
            if elapsed < sess["bite_delay_sec"] + 0.09:
                sl.set_space_key_bg(True)
                return
            sl.set_space_key_bg(False, force=True)
            if sess["pending_mg_type"] > 0:
                desc, _ = self._describe_minigame_mask(sess["pending_mg_type"])
                self._enter_slot_state(slot_key, "challenge_wait", f"🌟 {desc}")
                return
            sess["aim_offset_frac"] = random.uniform(-0.16, 0.16)
            sess["hyst_frac"] = random.uniform(0.10, 0.20)
            sess["next_aim_drift_ts"] = now + random.uniform(0.28, 0.52)
            self._enter_slot_state(slot_key, "reeling")
            return

        # 5. Đang chờ cá cắn: 100% WebSocket RECV 0x5e (tốn 0% CPU chụp ảnh!)
        if st == "waiting":
            sl.set_space_key_bg(False)
            if elapsed >= 95.0:
                diag_log("FISHING", f"[{sl.display_name}] WAITING safety timeout 95s -> recast")
                sess["cast_hold_sec"] = random.uniform(0.58, 0.92)
                self._enter_slot_state(slot_key, "casting")
            return

        # Các pha cần đọc thanh kéo cá trực tiếp từ khung game (challenge_wait & reeling)
        # Đẩy nhẹ FPS trên tab phụ trong lúc kéo cá để đọc kim trắng mượt hơn
        sl.boost_fps_temporarily(2.0)
        img = sl.grab_view_image(self.ROI_X, self.ROI_Y, self.ROI_W, self.ROI_H)
        if img is None:
            sl.set_space_key_bg(False)
            if now - sess["hidden_warn_ts"] >= 6.0:
                sess["hidden_warn_ts"] = now
                sess["custom_label"] = "⚠ Tab đang ẩn! Hãy bật 2×2 hoặc Mini"
                self._refresh_state_label()
            return

        info = analyze_fishing_roi(img, prev_needle_x=sess.get("prev_needle_x") if st == "reeling" else None)
        sess["last_roi_img"] = img

        # 5b. Chờ giải Mini-game Ngư Đạo (hỗ trợ tự chơi nền cả 4 loại qua ComputeWorker — 0 tải Main Thread!)
        if st == "challenge_wait":
            sl.set_space_key_bg(False)
            pmg = int(sess.get("pending_mg_type", 0) or 0)
            auto_cv = bool(self.cfg.get("auto_mg_cv", True))

            # Gửi phân tích pixel sang luồng nền ComputeWorker (chống dồn queue theo slot_key)
            if not self._compute.is_busy(slot_key, "mg_cv"):
                if auto_cv and (pmg & 1) and elapsed >= 0.45 and int(sess.get("lh_press_count", 0)) < 6:
                    lh_img = sl.grab_view_image(*_mg_cv.LINH_HOAN_ROI)
                    if lh_img is not None:
                        self._compute.submit_coalesced(
                            slot_key, "mg_cv", self._run_mg_cv_job, "lh", lh_img, sess.get("lh_prev_arc"), emit_qt=True
                        )
                elif auto_cv and (pmg & 2) and elapsed >= 0.55 and int(sess.get("tt_press_count", 0)) < 12:
                    tt_gap = float(sess.get("tt_next_gap", 0.25))
                    if (now - float(sess.get("tt_last_press", 0.0))) >= tt_gap:
                        tt_img = sl.grab_view_image(*_mg_cv.THUY_TIEN_ROI)
                        if tt_img is not None:
                            self._compute.submit_coalesced(
                                slot_key, "mg_cv", self._run_mg_cv_job, "tt", tt_img, emit_qt=True
                            )
                elif auto_cv and (pmg & 4) and elapsed >= 0.55 and int(sess.get("na_click_count", 0)) < 8:
                    na_gap = float(sess.get("na_next_gap", 0.55))
                    if (now - float(sess.get("na_last_click", 0.0))) >= na_gap:
                        na_img = sl.grab_view_image(*_mg_cv.NGU_ANH_ROI)
                        if na_img is not None:
                            self._compute.submit_coalesced(
                                slot_key, "mg_cv", self._run_mg_cv_job, "na", na_img, emit_qt=True
                            )
                elif (pmg & 8) and bool(self.cfg.get("auto_linh_dang", True)) and elapsed >= 0.45 and int(sess.get("ld_press_count", 0)) < 6:
                    ld_img = sl.grab_view_image(0.40, 0.56, 0.20, 0.07)
                    if ld_img is not None:
                        self._compute.submit_coalesced(
                            slot_key, "mg_cv", self._run_mg_cv_job, "ld", ld_img, emit_qt=True
                        )
            if info["has_bar"] and sess["pending_mg_type"] == 0:
                sess["pending_mg_remaining"] = 0
                sess["challenge_alerted"] = False
                self._enter_slot_state(slot_key, "reeling")
                return
            if elapsed >= 18.0:
                sess["pending_mg_type"] = 0
                sess["pending_mg_remaining"] = 0
                sess["challenge_alerted"] = False
                if info["has_bar"]:
                    self._enter_slot_state(slot_key, "reeling")
                else:
                    sess["cooldown_sec"] = random.uniform(1.2, 1.9)
                    self._enter_slot_state(slot_key, "cooldown")
            return

        # 6. Đang kéo cá: giữ vạch con trỏ trắng êm trong vùng xanh + dự đoán đà theo difficulty từ 0x5e
        if st == "reeling":
            if elapsed >= 32.0:
                sl.set_space_key_bg(False)
                sess["cooldown_sec"] = random.uniform(1.5, 2.4)
                self._enter_slot_state(slot_key, "cooldown")
                return

            if not info["has_bar"]:
                sess["cv_no_bar_frames"] = sess.get("cv_no_bar_frames", 0) + 1
                if sess["bar_lost_since"] <= 0.0:
                    sess["bar_lost_since"] = now
                if elapsed > 0.85 and not sess["no_bar_logged"]:
                    sess["no_bar_logged"] = True
                    dbg_fn = _save_fishing_debug_img(img, sl.display_name, "no_bar")
                    diag_log("FISHING", f"[{sl.display_name}] REELING no_bar after {elapsed:.2f}s (roi={img.width()}x{img.height()})")
                    _fish_log(f"CV_NO_BAR [{sl.display_name}] after={elapsed:.2f}s roi={img.width()}x{img.height()} img={dbg_fn}")
                bar_lost_sec = now - sess["bar_lost_since"]
                if (elapsed >= 2.6 and sess["prev_needle_x"] is None) or (sess["prev_needle_x"] is not None and bar_lost_sec >= 1.8):
                    sl.set_space_key_bg(False)
                    get_verifier().finish("FISHING", slot_key, "FAIL", f"Mất thanh kéo cá (no_bar={bar_lost_sec:.1f}s)", slot_name=sl.display_name)
                    sess["cooldown_sec"] = random.uniform(1.2, 1.9)
                    self._enter_slot_state(slot_key, "cooldown")
                    return
                if elapsed > 4.5:
                    sl.set_space_key_bg(False)
                return
            sess["bar_lost_since"] = 0.0
            sess["cv_frames"] = sess.get("cv_frames", 0) + 1

            needle = info.get("needle_x")
            if needle is None:
                return

            if sess["prev_needle_x"] is not None:
                _bar_span = max(80.0, float(info.get("bar_right", 0.0)) - float(info.get("bar_left", 0.0)))
                if abs(float(needle) - float(sess["prev_needle_x"])) > max(90.0, _bar_span * 0.35):
                    return

            vel = 0.0 if sess["prev_needle_x"] is None else (needle - sess["prev_needle_x"])
            sess["prev_needle_x"] = float(needle)
            lead_k = 0.55 if sess["last_bite_difficulty"] >= 100 else 0.35
            pred_needle = float(needle) + vel * lead_k

            g_left = float(info["green_left"])
            g_right = float(info["green_right"])
            g_mid = float(info["green_mid"])
            # Chống nhảy vùng xanh giả (như bụi tre y=138 g=[340..368]): trong câu cá thường vùng xanh cố định!
            if sess["prev_g_mid"] is not None and abs(g_mid - float(sess["prev_g_mid"])) > 45.0:
                return
            sess["prev_g_mid"] = g_mid
            g_half = max(4.0, (g_right - g_left) * 0.5)

            if now >= sess["next_aim_drift_ts"]:
                amp = 0.08 if sess["last_bite_difficulty"] >= 100 else 0.12
                sess["aim_offset_frac"] = random.uniform(-amp, amp)
                sess["hyst_frac"] = random.uniform(0.06, 0.11) if sess["last_bite_difficulty"] >= 100 else random.uniform(0.08, 0.14)
                sess["next_aim_drift_ts"] = now + random.uniform(0.25, 0.50)

            target_x = g_mid + sess["aim_offset_frac"] * g_half
            hyst = max(1.5, sess["hyst_frac"] * g_half)

            safe_pad = min(8.0, g_half * 0.45)
            space_cmd: Optional[bool] = None
            if pred_needle <= g_left + safe_pad:
                space_cmd = True
            elif pred_needle >= g_right - safe_pad:
                space_cmd = False
            elif pred_needle < target_x - hyst:
                space_cmd = True
            elif pred_needle > target_x + hyst:
                space_cmd = False

            if space_cmd is not None:
                force_space = False
                # Đối xứng 2 chiều: nếu HOLD mà kim vẫn tụt trái (rơi keydown) HOẶC REL mà kim vẫn vọt phải (kẹt keydown) quá 160ms -> cưỡng bức gửi lại!
                stuck_wrong_dir = (
                    (space_cmd and vel <= 0.0 and float(needle) < g_mid)
                    or ((not space_cmd) and vel >= 0.0 and float(needle) > g_mid)
                )
                if stuck_wrong_dir:
                    if sess["hold_falling_since"] <= 0.0:
                        sess["hold_falling_since"] = now
                    elif (now - sess["hold_falling_since"]) >= 0.16:
                        force_space = True
                        sess["hold_falling_since"] = now
                else:
                    sess["hold_falling_since"] = 0.0
                sl.set_space_key_bg(space_cmd, force=force_space)
                flipped = (space_cmd != sess.get("last_space_cmd")) or force_space
                if flipped or (now - sess.get("last_cv_log_ts", 0.0)) >= 0.25:
                    sess["last_cv_log_ts"] = now
                    sess["last_space_cmd"] = space_cmd
                    cmd_lbl = ("HOLD!" if space_cmd else "REL!") if force_space else ("HOLD" if space_cmd else "REL")
                    _fish_log(
                        f"CV [{sl.display_name}] roi={img.width()}x{img.height()} y={info.get('bar_y')} "
                        f"g=[{g_left:.0f}..{g_right:.0f}] n={needle:.1f} pred={pred_needle:.1f} v={vel:+.1f} "
                        f"-> {cmd_lbl}"
                    )
