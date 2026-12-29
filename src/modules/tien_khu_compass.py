import math
import time
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app_context import AppContext
from modules.base_module import BaseModule


def _bearing_vi(dx: float, dy: float) -> str:
    """Chuyển vector (dx, dy) sang hướng 8 phương cố định theo màn hình (không phụ thuộc góc xoay nhân vật)."""
    ang = math.degrees(math.atan2(dy, dx))
    if -22.5 <= ang < 22.5:
        return "➡ Phải"
    if 22.5 <= ang < 67.5:
        return "↘ Xuống-Phải"
    if 67.5 <= ang < 112.5:
        return "⬇ Xuống"
    if 112.5 <= ang < 157.5:
        return "↙ Xuống-Trái"
    if ang >= 157.5 or ang < -157.5:
        return "⬅ Trái"
    if -157.5 <= ang < -112.5:
        return "↖ Lên-Trái"
    if -112.5 <= ang < -67.5:
        return "⬆ Lên"
    return "↗ Lên-Phải"


class TienKhuRadarCanvas(QWidget):
    """Mặt la bàn tròn 360° vẽ bằng QPainter (siêu nhẹ, tâm là nhân vật, tầm quét 65 ô)."""

    MAX_TILES = 65.0

    def __init__(self, size: int = 190, translucent: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._translucent = translucent
        self._my_pos: Optional[Tuple[int, int]] = None
        self._objects: List[dict] = []
        self._enemies: List[dict] = []
        self._bo_zone: Optional[dict] = None
        self._filters: Dict[str, bool] = {
            "enemy": True,
            "chest_high": True,
            "chest": True,
            "bia": True,
            "extract": True,
            "corpse": True,
            "bo": True,
            "landmark": False,
        }
        self._pulse = False

    def set_data(
        self,
        my_pos: Optional[Tuple[int, int]],
        objects: List[dict],
        enemies: List[dict],
        filters: Dict[str, bool],
        bo_zone: Optional[dict] = None,
    ) -> None:
        self._my_pos = my_pos
        self._objects = objects
        self._enemies = enemies
        self._filters = filters
        self._bo_zone = bo_zone
        self._pulse = not self._pulse
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()
        cx, cy = w / 2.0, h / 2.0
        radius = min(w, h) / 2.0 - 8.0

        # Nền tròn bán trong suốt
        bg_alpha = 185 if self._translucent else 245
        p.setBrush(QBrush(QColor(11, 15, 22, bg_alpha)))
        p.setPen(QPen(QColor(56, 139, 253, 180), 1.5))
        p.drawEllipse(QPointF(cx, cy), radius, radius)

        # Các vòng khoảng cách (15 ô, 35 ô, 60 ô) + chữ thập
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(60, 80, 110, 120), 1, Qt.PenStyle.DashLine))
        for tiles in (15.0, 35.0):
            rr = radius * (tiles / self.MAX_TILES)
            p.drawEllipse(QPointF(cx, cy), rr, rr)
        p.drawLine(int(cx - radius), int(cy), int(cx + radius), int(cy))
        p.drawLine(int(cx), int(cy - radius), int(cx), int(cy + radius))

        # Chữ 4 phương B / N / Đ / T
        p.setPen(QColor(158, 203, 255, 190))
        font = QFont("Segoe UI", 7, QFont.Weight.Bold)
        p.setFont(font)
        p.drawText(int(cx - 4), int(cy - radius + 10), "B")
        p.drawText(int(cx - 4), int(cy + radius - 3), "N")
        p.drawText(int(cx + radius - 10), int(cy + 3), "Đ")
        p.drawText(int(cx - radius + 3), int(cy + 3), "T")

        if self._my_pos is None:
            p.setPen(QColor(139, 148, 158))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Chờ tọa độ...")
            return

        mx, my = self._my_pos
        scale = radius / (self.MAX_TILES * 64.0)

        # 0. Vẽ Vòng Bo an toàn (từ RECV 0x96, cắt gọn trong hình tròn La bàn)
        if self._filters.get("bo", True) and self._bo_zone:
            bcx = float(self._bo_zone.get("cx", 0))
            bcy = float(self._bo_zone.get("cy", 0))
            br = float(self._bo_zone.get("r", 0))
            if br > 200.0:
                p.save()
                clip_path = QPainterPath()
                clip_path.addEllipse(QPointF(cx, cy), radius - 1.5, radius - 1.5)
                p.setClipPath(clip_path)
                bx_p = cx + (bcx - mx) * scale
                by_p = cy + (bcy - my) * scale
                br_p = br * scale
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(88, 196, 255, 195), 1.6, Qt.PenStyle.DashLine))
                p.drawEllipse(QPointF(bx_p, by_p), br_p, br_p)
                p.restore()

        def _project(wx: int, wy: int, clamp_rim: bool = True) -> Optional[Tuple[float, float, bool]]:
            dx = (wx - mx) * scale
            dy = (wy - my) * scale
            dist = math.hypot(dx, dy)
            clamped = False
            if dist > radius - 4.0:
                if not clamp_rim:
                    return None
                f = (radius - 4.0) / dist
                dx *= f
                dy *= f
                clamped = True
            return cx + dx, cy + dy, clamped

        # 1. Vẽ vật thể từ 0x97 (Công trình -> Rương -> Bia -> Di Hài -> Rương xịn -> Boss Tiên Khư -> Độn Quang)
        show_labels = bool(self._filters.get("labels", True))
        label_candidates: List[Tuple[int, float, float, str, QColor]] = []  # (priority, px, py, text, color)

        def _short_obj_label(obj: dict) -> str:
            cat = obj.get("cat", "")
            lbl = str(obj.get("label", "") or "")
            low = lbl.lower()
            if cat == "extract":
                return "Độn Quang"
            if cat == "boss":
                # VD: "Thái Hư Thủ Khư Chân Quân (9%)" -> "Chân Quân 9%" hoặc "Thiềm Vương 50%"
                base = lbl.split("(")[0].strip()
                pct = f" {lbl.split('(')[1].rstrip(')')}" if "(" in lbl else ""
                words = base.split()
                short_nm = " ".join(words[-2:]) if len(words) >= 2 else base
                return f"{short_nm}{pct}"
            if cat == "chest_high":
                return "Cơ Duyên" if "cơ duyên" in low else "Rương xịn"
            if cat == "bia":
                if "cấm thất" in low:
                    return "Cấm Thất"
                if "(" in lbl:
                    return f"Bia({lbl.split('(')[1].rstrip(')')})"
                return "Bia"
            if cat == "corpse":
                return "Di Hài" if "di hài" in low else "Xác"
            if cat == "chest":
                return "Rương"
            return lbl[:10]

        cat_order = ("landmark", "chest", "corpse", "bia", "chest_high", "boss", "extract")
        cat_prio = {"extract": 2, "boss": 3, "chest_high": 4, "bia": 5, "corpse": 6, "chest": 7, "landmark": 8}
        cat_color = {
            "extract": QColor("#ffd700"),
            "boss": QColor("#ffa657"),
            "chest_high": QColor("#f2cc60"),
            "bia": QColor("#d2a8ff"),
            "corpse": QColor("#7ee787"),
            "chest": QColor("#79c0ff"),
            "landmark": QColor("#8b949e"),
        }
        for target_cat in cat_order:
            if not self._filters.get(target_cat, True):
                continue
            for obj in self._objects:
                if obj["cat"] != target_cat:
                    continue
                allow_clamp = target_cat in ("extract", "chest_high", "bia", "landmark", "boss")
                pt = _project(obj["x"], obj["y"], clamp_rim=allow_clamp)
                if pt is None:
                    continue
                px, py, clamped = pt
                if target_cat == "extract":
                    p.setPen(QPen(QColor("#ffd700"), 2))
                    p.setBrush(QBrush(QColor(255, 215, 0, 140)))
                    p.drawEllipse(QPointF(px, py), 5.5, 5.5)
                elif target_cat == "boss":
                    p.setPen(QPen(QColor("#fff3b0"), 1.5))
                    p.setBrush(QBrush(QColor("#ff7b00")))
                    tri = QPolygonF(
                        [
                            QPointF(px, py - 5.5),
                            QPointF(px + 5.0, py + 4.0),
                            QPointF(px - 5.0, py + 4.0),
                        ]
                    )
                    p.drawPolygon(tri)
                elif target_cat == "chest_high":
                    p.setPen(QPen(QColor("#fff3b0"), 1))
                    p.setBrush(QBrush(QColor("#f2cc60")))
                    poly = QPolygonF(
                        [
                            QPointF(px, py - 4.5),
                            QPointF(px + 4.5, py),
                            QPointF(px, py + 4.5),
                            QPointF(px - 4.5, py),
                        ]
                    )
                    p.drawPolygon(poly)
                elif target_cat == "chest":
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QBrush(QColor("#58a6ff")))
                    p.drawRect(int(px - 2.5), int(py - 2.5), 5, 5)
                elif target_cat == "bia":
                    p.setPen(QPen(QColor("#e9d5ff"), 1))
                    p.setBrush(QBrush(QColor("#bc8cff")))
                    p.drawEllipse(QPointF(px, py), 3.8, 3.8)
                elif target_cat == "corpse":
                    p.setPen(QPen(QColor("#7ee787"), 1.5))
                    p.drawLine(int(px - 3), int(py - 3), int(px + 3), int(py + 3))
                    p.drawLine(int(px + 3), int(py - 3), int(px - 3), int(py + 3))
                elif target_cat == "landmark":
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(QBrush(QColor(139, 148, 158, 160)))
                    p.drawEllipse(QPointF(px, py), 2.5, 2.5)

                if show_labels:
                    if target_cat == "chest" and (math.hypot(obj["x"] - mx, obj["y"] - my) / 64.0) > 25.0:
                        continue
                    label_candidates.append((cat_prio.get(target_cat, 9), px, py, _short_obj_label(obj), cat_color.get(target_cat, QColor("#e6edf3"))))

        # 2. Vẽ Địch nhân (tô màu theo mức độ nguy hiểm: Đỏ >=6.5k HP, Xanh lá <4k HP hoặc <60% HP, Vàng trung bình + mũi tên hướng chạy!)
        if self._filters.get("enemy", True):
            for en in self._enemies:
                pt = _project(en["x"], en["y"], clamp_rim=True)
                if pt is None:
                    continue
                px, py, _ = pt
                dist_tiles = math.hypot(en["x"] - mx, en["y"] - my) / 64.0
                hp_e = int(en.get("hp", 0) or 0)
                mhp_e = int(en.get("max_hp", 0) or hp_e)
                hp_ratio = (hp_e / float(mhp_e)) if mhp_e > 0 else 1.0
                if mhp_e >= 6500:
                    en_col = QColor("#ff4d4f")
                elif (mhp_e > 0 and mhp_e < 4000) or hp_ratio < 0.60:
                    en_col = QColor("#56d364")
                else:
                    en_col = QColor("#f2cc60")

                if dist_tiles <= 20.0 and (en.get("approaching") or mhp_e >= 6500 or dist_tiles <= 15.0):
                    ring_r = 8.5 if self._pulse else 6.0
                    p.setPen(QPen(QColor(en_col.red(), en_col.green(), en_col.blue(), 225), 1.5))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawEllipse(QPointF(px, py), ring_r, ring_r)

                # Mũi tên hướng chạy (velocity vector từ delta 0x46)
                vx = float(en.get("vx", 0.0) or 0.0)
                vy = float(en.get("vy", 0.0) or 0.0)
                spd = math.hypot(vx, vy)
                if spd >= 40.0:
                    ux, uy = vx / spd, vy / spd
                    ax, ay = px + ux * 11.0, py + uy * 11.0
                    p.setPen(QPen(en_col, 1.6))
                    p.drawLine(QPointF(px, py), QPointF(ax, ay))
                    # Đầu mũi tên nhỏ
                    lx = ax - ux * 3.5 - uy * 2.5
                    ly = ay - uy * 3.5 + ux * 2.5
                    rx = ax - ux * 3.5 + uy * 2.5
                    ry = ay - uy * 3.5 - ux * 2.5
                    p.drawLine(QPointF(ax, ay), QPointF(lx, ly))
                    p.drawLine(QPointF(ax, ay), QPointF(rx, ry))

                p.setPen(QPen(QColor("#ffffff"), 1))
                p.setBrush(QBrush(en_col))
                p.drawEllipse(QPointF(px, py), 4.0, 4.0)
                if show_labels:
                    wpn_s = str(en.get("weapon") or "").strip()
                    hp_k = f"{mhp_e / 1000.0:.1f}k" if mhp_e >= 1000 else ""
                    if wpn_s and hp_k:
                        en_lbl = f"{wpn_s} {hp_k}"
                    elif wpn_s:
                        en_lbl = f"{wpn_s} {dist_tiles:.0f}ô"
                    elif hp_k:
                        en_lbl = f"{hp_k} ({dist_tiles:.0f}ô)"
                    else:
                        en_lbl = f"Địch {dist_tiles:.0f}ô" if dist_tiles <= 25.0 else "Địch"
                    label_candidates.append((1, px, py, en_lbl, en_col))

        # 2B. Vẽ nhãn chữ gọn ngay trên chấm icon (ưu tiên Địch > Độn Quang > Boss > Rương xịn > Bia > Xác, tự tránh đè chữ)
        if show_labels and label_candidates:
            lbl_font = QFont("Segoe UI", 7)
            lbl_font.setBold(True)
            p.setFont(lbl_font)
            fm = p.fontMetrics()
            label_candidates.sort(key=lambda item: item[0])
            placed: List[Tuple[float, float, float]] = []  # (tx, ty, tw)
            for _prio, px, py, txt, col in label_candidates:
                if not txt:
                    continue
                tw = float(fm.horizontalAdvance(txt))
                tx = max(6.0, min(w - tw - 6.0, px - tw / 2.0))
                ty = py - 7.0
                if ty < 13.0:
                    ty = py + 13.0
                if ty > h - 5.0:
                    ty = h - 5.0
                # Chống đè chữ: bỏ qua nếu trùng vùng với nhãn ưu tiên cao hơn
                overlap = any(
                    abs(ty - oy) < 11.0 and not (tx + tw + 3.0 < ox or tx > ox + ow + 3.0)
                    for ox, oy, ow in placed
                )
                if overlap:
                    continue
                placed.append((tx, ty, tw))
                # Bóng tối nhẹ giúp chữ đọc rõ trên nền bán trong suốt
                p.setPen(QPen(QColor(0, 0, 0, 220), 1))
                p.drawText(int(tx + 1), int(ty + 1), txt)
                p.setPen(QPen(col, 1))
                p.drawText(int(tx), int(ty), txt)

        # 3. Tâm la bàn = Nhân vật của bạn
        p.setPen(QPen(QColor("#0b0f14"), 1.5))
        p.setBrush(QBrush(QColor("#ffffff")))
        p.drawEllipse(QPointF(cx, cy), 4.0, 4.0)


class TienKhuOverlayWidget(QFrame):
    """La bàn nổi bán trong suốt, xuyên chuột 100%, tự hiện góc trên phải khung game khi vào Tiên Khư."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setStyleSheet(
            "TienKhuOverlayWidget { background-color: rgba(11, 15, 22, 175); "
            "border: 1px solid rgba(88, 166, 255, 160); border-radius: 10px; }"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 5, 6, 5)
        lay.setSpacing(3)

        self.lbl_title = QLabel("🧭 LA BÀN TIÊN KHƯ")
        self.lbl_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_title.setStyleSheet("color: #9ecbff; font-size: 10px; font-weight: bold; background: transparent;")
        lay.addWidget(self.lbl_title)

        self.canvas = TienKhuRadarCanvas(size=172, translucent=True, parent=self)
        lay.addWidget(self.canvas, 0, Qt.AlignmentFlag.AlignCenter)

        self.lbl_alert = QLabel("🟢 An toàn · chưa thấy địch")
        self.lbl_alert.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_alert.setWordWrap(True)
        self.lbl_alert.setStyleSheet("color: #7ee787; font-size: 10px; font-weight: bold; background: transparent;")
        lay.addWidget(self.lbl_alert)

        self.setFixedWidth(188)
        self.adjustSize()
        self.hide()
        self._danger_border = False

    def set_danger_border(self, danger: bool) -> None:
        if danger == self._danger_border:
            return
        self._danger_border = danger
        if danger:
            self.setStyleSheet(
                "TienKhuOverlayWidget { background-color: rgba(34, 12, 16, 195); "
                "border: 2px solid rgba(255, 77, 79, 235); border-radius: 10px; }"
            )
        else:
            self.setStyleSheet(
                "TienKhuOverlayWidget { background-color: rgba(11, 15, 22, 175); "
                "border: 1px solid rgba(88, 166, 255, 160); border-radius: 10px; }"
            )

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.move(max(8, parent.width() - self.width() - 14), 12)
            self.raise_()


class TienKhuCompassModule(BaseModule):
    """
    Module 🧭 La bàn Tiên Khư (360° bán kính ~61 ô, 100% đọc thụ động):
    - Dò Địch nhân (0x46/0x47), Rương xịn / Rương thường / Ngộ Đạo Bia / Di Hài / Độn Quang Trận (0x97).
    - Tự động bật La bàn nổi xuyên chuột góc trên phải khung game khi bước vào Tiên Khư / Kính Hoa Khư.
    """

    module_id = "tien_khu_compass"
    title = "🧭 Tiên Khư"

    def __init__(self, context: AppContext, parent=None) -> None:
        super().__init__(context, parent)
        self.cfg: dict = self.context.get_module_config(
            self.module_id,
            {"overlay_enabled": True, "proximity_alert": True},
        )
        self._in_tk_until: Dict[str, float] = {}  # slot_key -> monotonic deadline đang trong Tiên Khư
        self._last_rendered_slot: str = ""
        self._preview_overlay: bool = False
        self._my_pos: Dict[str, Tuple[int, int]] = {}
        self._bo_zone: Dict[str, dict] = {}
        self._objects: Dict[str, List[dict]] = {}
        self._tk_bosses: Dict[str, List[dict]] = {}  # slot_key -> Boss Tiên Khư sống từ RECV 0x58 (map 218)
        self._enemies: Dict[str, Dict[int, dict]] = {}  # slot_key -> {pid: {pid, name, x, y, hp, max_hp, vx, vy, ts}}
        self._overlay: Optional[TienKhuOverlayWidget] = None
        self._dirty = False
        self._last_prox_sfx_ts: float = 0.0

        # Theo dõi sát thương PvP nhận (RECV 0x4D + 0x4B + 0x47)
        self._skill_names: Dict[int, str] = self._load_skill_names()
        self._pvp_weapon: Dict[int, str] = {}  # pid -> vũ khí + bậc (vd Kiếm B3, Thương B3...)
        self._pvp_mount: Dict[int, str] = {}  # pid -> thú cưỡi (Cân Đẩu Vân, Phượng Hoàng...)
        self._enemy_max_hp: Dict[int, int] = {}  # pid -> max HP mới nhất từ 0x46
        self._pvp_pname: Dict[int, str] = {}  # pid -> tên (nếu không ẩn danh)
        self._pvp_recent_skills: Dict[int, List[Tuple[float, int]]] = {}  # pid -> [(ts, skill_id)]
        self._pvp_burst: Dict[Tuple[str, int], dict] = {}  # (slot_key, atk_pid) -> burst đang gom
        self._pvp_session: Dict[Tuple[str, int], dict] = {}  # (slot_key, atk_pid) -> tổng kết để báo lúc tử vong

        self._build_ui()

        self._repaint_timer = QTimer(self)
        self._repaint_timer.setInterval(120)  # ~8-10 FPS, siêu nhẹ
        self._repaint_timer.timeout.connect(self._tick_render)
        self._repaint_timer.start()

    @staticmethod
    def _load_skill_names() -> Dict[int, str]:
        import json
        from pathlib import Path
        out: Dict[int, str] = {}
        try:
            p = Path(__file__).resolve().parent.parent.parent / "memory" / "knowledge" / "wiki_official.json"
            if p.is_file():
                wo = json.loads(p.read_text(encoding="utf-8"))
                for k, v in (wo.get("skills") or {}).items():
                    try:
                        sid = int(k)
                    except (TypeError, ValueError):
                        continue
                    out[sid] = str((v.get("name") or v.get("n") or k) if isinstance(v, dict) else v)
        except Exception:
            pass
        return out

    @staticmethod
    def _infer_weapon_from_skill(sid: int) -> str:
        if 100 <= sid <= 149:
            return "Kiếm"
        if 200 <= sid <= 249:
            return "Đao"
        if 300 <= sid <= 349:
            return "Thương"
        if 500 <= sid <= 529:
            return "Cung"
        if 530 <= sid <= 569 or 590 <= sid <= 599:
            return "Liêm"
        if 570 <= sid <= 589:
            return "Châm"
        if 900 <= sid <= 929:
            return "Quạt"
        return ""

    def _get_focused_slot_key(self) -> str:
        """Luôn khóa cứng theo đúng tab game đang mở xem (không bị acc nền giật chéo)."""
        gw = self.context.get_current_group()
        if gw is not None:
            g_idx = getattr(gw, "group_index", 0)
            return f"G{g_idx + 1}S{gw.focused_slot + 1}"
        return "G1S1"

    def attach_overlay_parent(self, parent_widget: QWidget) -> None:
        self._overlay = TienKhuOverlayWidget(parent_widget)
        self._overlay.reposition()

    def reposition_overlay(self) -> None:
        if self._overlay is not None and self._overlay.isVisible():
            self._overlay.reposition()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(5)

        top = QHBoxLayout()
        top.setSpacing(4)
        self.chk_overlay = QCheckBox("📌 La bàn nổi")
        self.chk_overlay.setChecked(bool(self.cfg.get("overlay_enabled", True)))
        self.chk_overlay.setToolTip("Tự động hiện La bàn xuyên chuột góc trên phải khi tab đang xem ở trong Tiên Khư")
        self.chk_overlay.toggled.connect(self._on_overlay_toggled)

        self.btn_preview = QPushButton("👁 Thử")
        self.btn_preview.setCheckable(True)
        self.btn_preview.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_preview.setToolTip("Bật thử La bàn nổi ngay cả khi đang ngoài Tiên Khư")
        self.btn_preview.toggled.connect(self._on_preview_toggled)

        self.chk_prox_alert = QCheckBox("🔔 Báo <20ô")
        self.chk_prox_alert.setChecked(bool(self.cfg.get("proximity_alert", True)))
        self.chk_prox_alert.setToolTip("Cảnh báo âm thanh & nháy viền đỏ khi có địch áp sát < 20 ô (ưu tiên địch khỏe ≥ 6.5k HP)")
        self.chk_prox_alert.toggled.connect(self._on_prox_alert_toggled)

        top.addWidget(self.chk_overlay)
        top.addWidget(self.chk_prox_alert, 1)
        top.addWidget(self.btn_preview)
        root.addLayout(top)

        self.lbl_status = QLabel("⚪ Đang ngoài Tiên Khư (tự kích hoạt khi vào trận)")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("color: #8b949e; font-size: 10px;")
        root.addWidget(self.lbl_status)

        self.canvas = TienKhuRadarCanvas(size=196, translucent=False, parent=self)
        root.addWidget(self.canvas, 0, Qt.AlignmentFlag.AlignCenter)

        grid = QGridLayout()
        grid.setContentsMargins(2, 0, 2, 0)
        grid.setSpacing(4)
        self._filter_checks: Dict[str, QCheckBox] = {}
        defs = [
            ("enemy", "🔴 Địch", True, 0, 0),
            ("boss", "👹 Boss", True, 0, 1),
            ("chest_high", "💎 Rương xịn", True, 1, 0),
            ("chest", "📦 Rương", True, 1, 1),
            ("bia", "📜 Bia/Cấm", True, 2, 0),
            ("corpse", "🦴 Hòm Xác", True, 2, 1),
            ("extract", "🚪 Độn Quang", True, 3, 0),
            ("bo", "🔵 Vòng Bo", True, 3, 1),
            ("landmark", "🏛 Công trình", False, 4, 0),
            ("labels", "🏷 Hiện tên", True, 4, 1),
        ]
        for key, text, default, r, c in defs:
            cb = QCheckBox(text)
            cb.setChecked(default)
            cb.setStyleSheet("font-size: 10px;")
            cb.toggled.connect(self._mark_dirty)
            self._filter_checks[key] = cb
            grid.addWidget(cb, r, c)
        root.addLayout(grid)

        self.lbl_near_enemy = QLabel("🔴 Địch gần nhất: —")
        self.lbl_near_enemy.setStyleSheet("color: #ff7b72; font-size: 11px; font-weight: bold;")
        self.lbl_near_boss = QLabel("👹 Boss gần nhất: —")
        self.lbl_near_boss.setStyleSheet("color: #ffa657; font-size: 10px; font-weight: bold;")
        self.lbl_near_loot = QLabel("💎 Đồ xịn gần nhất: —")
        self.lbl_near_loot.setStyleSheet("color: #f2cc60; font-size: 10px;")
        self.lbl_near_extract = QLabel("🚪 Độn Quang gần nhất: —")
        self.lbl_near_extract.setStyleSheet("color: #7ee787; font-size: 10px;")
        for lb in (self.lbl_near_enemy, self.lbl_near_boss, self.lbl_near_loot, self.lbl_near_extract):
            lb.setWordWrap(True)
            root.addWidget(lb)

        # Khung Báo Sát Thương PvP (RECV 0x4D + 0x4B + 0x47) ngay trong tab Tiên Khư
        pvp_box = QFrame()
        pvp_box.setStyleSheet(
            "QFrame { background-color: #101620; border: 1px solid #2b384c; border-radius: 4px; }"
        )
        pvp_lay = QVBoxLayout(pvp_box)
        pvp_lay.setContentsMargins(4, 3, 4, 3)
        pvp_lay.setSpacing(2)
        pvp_hdr = QHBoxLayout()
        pvp_hdr.setSpacing(4)
        lbl_pvp = QLabel("⚔ Sát thương PvP nhận:")
        lbl_pvp.setStyleSheet("color: #ff7b72; font-weight: bold; font-size: 10px; border: none;")
        btn_clr_pvp = QPushButton("🧹")
        btn_clr_pvp.setFixedWidth(24)
        btn_clr_pvp.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clr_pvp.setToolTip("Xóa nhật ký sát thương PvP")
        btn_clr_pvp.setStyleSheet("font-size: 10px; padding: 1px;")
        btn_clr_pvp.clicked.connect(self._clear_pvp_log)
        pvp_hdr.addWidget(lbl_pvp, 1)
        pvp_hdr.addWidget(btn_clr_pvp)
        pvp_lay.addLayout(pvp_hdr)

        self.pvp_list = QListWidget()
        self.pvp_list.setMaximumHeight(112)
        self.pvp_list.setWordWrap(True)
        self.pvp_list.setStyleSheet(
            "QListWidget { background-color: #0d1117; border: 1px solid #21262d; font-size: 10px; }"
            "QListWidget::item { padding: 2px 3px; }"
        )
        pvp_lay.addWidget(self.pvp_list)
        root.addWidget(pvp_box, 1)

    def _clear_pvp_log(self) -> None:
        self.pvp_list.clear()
        self._pvp_burst.clear()
        self._pvp_session.clear()

    def _append_pvp_row(self, text: str, tooltip: str = "", color: str = "#ffa657") -> None:
        from datetime import datetime
        ts = datetime.now().strftime("%H:%M:%S")
        it = QListWidgetItem(f"[{ts}] {text}")
        it.setForeground(QColor(color))
        if tooltip:
            it.setToolTip(tooltip)
        self.pvp_list.insertItem(0, it)
        while self.pvp_list.count() > 60:
            self.pvp_list.takeItem(self.pvp_list.count() - 1)

    def handle_pvp_player_gear(self, entries: List[dict]) -> None:
        for e in entries:
            pid = int(e.get("pid", 0) or 0)
            if pid <= 0:
                continue
            wpn = str(e.get("weapon") or "").strip()
            mnt = str(e.get("mount") or "").strip()
            nm = str(e.get("name") or "").strip()
            if wpn:
                self._pvp_weapon[pid] = wpn
            if mnt:
                self._pvp_mount[pid] = mnt
            if nm and nm.lower() != "tu sĩ vô danh":
                self._pvp_pname[pid] = nm

    def handle_pvp_casts(self, casts: List[dict]) -> None:
        now = time.monotonic()
        for c in casts:
            pid = int(c.get("pid", 0) or 0)
            sid = int(c.get("skill_id", 0) or 0)
            if pid <= 0 or sid <= 0:
                continue
            lst = self._pvp_recent_skills.setdefault(pid, [])
            lst.append((now, sid))
            self._pvp_recent_skills[pid] = [x for x in lst if (now - x[0]) <= 35.0][-20:]
            if pid not in self._pvp_weapon:
                w = self._infer_weapon_from_skill(sid)
                if w:
                    self._pvp_weapon[pid] = w

    def _format_attacker_skills(self, pid: int, now: float) -> str:
        lst = [sid for ts, sid in self._pvp_recent_skills.get(pid, []) if (now - ts) <= 35.0]
        names: List[str] = []
        for sid in lst:
            nm = self._skill_names.get(sid) or f"Chiêu #{sid}"
            if nm not in names:
                names.append(nm)
        return ", ".join(names[:6]) if names else "Chưa rõ chiêu"

    def _format_attacker_label(self, pid: int) -> str:
        nm = self._pvp_pname.get(pid)
        wpn = self._pvp_weapon.get(pid)
        mhp = int(self._enemy_max_hp.get(pid, 0) or 0)
        base = f"{nm} (#{pid})" if nm else f"PID #{pid}"
        extras: List[str] = []
        if wpn:
            extras.append(wpn)
        if mhp >= 1000:
            extras.append(f"{mhp / 1000.0:.1f}k HP")
        return f"{base} · {' · '.join(extras)}" if extras else base

    def handle_pvp_hits(self, slot_key: str, hits: List[dict]) -> None:
        now = time.monotonic()
        for h in hits:
            atk = int(h.get("attacker_pid", 0) or 0)
            dmg = int(h.get("dmg", 0) or 0)
            if atk <= 0 or dmg <= 0:
                continue
            k = (slot_key, atk)
            b = self._pvp_burst.get(k)
            if b is None:
                b = {"hits": 0, "dmg": 0, "max": 0, "last": 0, "first_ts": now, "last_ts": now}
                self._pvp_burst[k] = b
            b["hits"] += 1
            b["dmg"] += dmg
            b["max"] = max(b["max"], dmg)
            b["last"] = dmg
            b["last_ts"] = now

            s = self._pvp_session.get(k)
            if s is None or (now - s["last_ts"]) > 45.0:
                s = {"hits": 0, "dmg": 0, "max": 0, "last": 0, "last_ts": now}
                self._pvp_session[k] = s
            s["hits"] += 1
            s["dmg"] += dmg
            s["max"] = max(s["max"], dmg)
            s["last"] = dmg
            s["last_ts"] = now

    def _flush_pvp_bursts(self, now: float, force_slot: str = "") -> None:
        for k in list(self._pvp_burst.keys()):
            sk, atk = k
            b = self._pvp_burst[k]
            if (force_slot and sk == force_slot) or (now - b["last_ts"]) >= 2.2 or (now - b["first_ts"]) >= 4.0:
                self._pvp_burst.pop(k, None)
                lbl = self._format_attacker_label(atk)
                sk_s = self._format_attacker_skills(atk, now)
                short = f"⚔ {lbl}: {b['dmg']:,} dmg ({b['hits']} hit, max {b['max']:,})".replace(",", ".")
                tip = f"{short}\nChiêu: {sk_s}"
                self._append_pvp_row(f"{short} · {sk_s}", tip, "#ffa657")

    def handle_tien_khu_death(self, slot_key: str) -> None:
        now = time.monotonic()
        self._flush_pvp_bursts(now, force_slot=slot_key)
        cands = [
            (atk, s)
            for (sk, atk), s in self._pvp_session.items()
            if sk == slot_key and (now - s["last_ts"]) <= 20.0
        ]
        if not cands:
            self._append_pvp_row("💀 Tử vong (Khư Hồn) — chưa ghi nhận đòn PvP (có thể do Bo / Boss).", "", "#ff7b72")
            return
        atk, s = max(cands, key=lambda x: x[1]["last_ts"])
        lbl = self._format_attacker_label(atk)
        sk_s = self._format_attacker_skills(atk, now)
        msg = (
            f"💀 TỬ VONG bởi {lbl} · {s['hits']} hit · {s['dmg']:,} dmg · "
            f"Đòn cuối: {s['last']:,} (max {s['max']:,}) · Chiêu: {sk_s}"
        ).replace(",", ".")
        self._append_pvp_row(msg, msg, "#ff7b72")
        self.context.log("Tiên Khư", msg)
        self._pvp_session.pop((slot_key, atk), None)

    def _on_overlay_toggled(self, checked: bool) -> None:
        self.cfg["overlay_enabled"] = bool(checked)
        self.context.save_module_config(self.module_id, self.cfg)
        self._dirty = True

    def _on_prox_alert_toggled(self, checked: bool) -> None:
        self.cfg["proximity_alert"] = bool(checked)
        self.context.save_module_config(self.module_id, self.cfg)
        self._dirty = True

    def _on_preview_toggled(self, checked: bool) -> None:
        self._preview_overlay = bool(checked)
        self._dirty = True

    def _mark_dirty(self) -> None:
        self._dirty = True

    def _get_filters(self) -> Dict[str, bool]:
        return {k: cb.isChecked() for k, cb in self._filter_checks.items()}

    # ==================== NHẬN DỮ LIỆU REALTIME TỪ PACKET DECODER ====================

    def handle_self_pos(self, slot_key: str, x: int, y: int) -> None:
        self._my_pos[slot_key] = (x, y)
        if slot_key == self._get_focused_slot_key():
            self._dirty = True

    def handle_tien_khu_active(self, slot_key: str) -> None:
        self._in_tk_until[slot_key] = time.monotonic() + 20.0
        if slot_key == self._get_focused_slot_key():
            self._dirty = True

    def handle_tien_khu_inactive(self, slot_key: str) -> None:
        """Tắt ngay trạng thái Tiên Khư khi thoát Khư / về Thành / đang xếp hàng (0x96 sub 0/1/2/6 hoặc map != 218)."""
        had_tk = slot_key in self._in_tk_until or bool(self._enemies.get(slot_key)) or slot_key in self._bo_zone
        self._in_tk_until.pop(slot_key, None)
        self._enemies.pop(slot_key, None)
        self._bo_zone.pop(slot_key, None)
        self._objects.pop(slot_key, None)
        if had_tk and slot_key == self._get_focused_slot_key():
            self._dirty = True

    def handle_tien_khu_bo(self, slot_key: str, bo: dict) -> None:
        self._in_tk_until[slot_key] = time.monotonic() + 20.0
        self._bo_zone[slot_key] = dict(bo)
        if slot_key == self._get_focused_slot_key():
            self._dirty = True

    def handle_tien_khu_objects(self, slot_key: str, data: dict) -> None:
        self._in_tk_until[slot_key] = time.monotonic() + 20.0
        raw_items = data.get("items") or []
        # Ẩn rương/bia/xác đã mở xong (active=False) để Radar chỉ báo mục tiêu còn ăn được
        items = [
            it
            for it in raw_items
            if it.get("active", True) or it.get("cat") in ("extract", "landmark")
        ]
        if data.get("is_full", True):
            self._objects[slot_key] = items
        else:
            cur = self._objects.setdefault(slot_key, [])
            cur.extend(items)
            if len(cur) > 160:
                del cur[:-160]
        if slot_key == self._get_focused_slot_key():
            self._dirty = True

    def handle_live_bosses(self, slot_key: str, live_bosses: list) -> None:
        """Nhận danh sách Boss Tiên Khư (map_id=218) từ gói RECV 0x58 để vẽ trực tiếp lên La bàn."""
        tk_b: List[dict] = []
        for b in live_bosses:
            if getattr(b, "map_id", -1) == 218 and getattr(b, "hp", 0) > 0:
                tk_b.append(
                    {
                        "cat": "boss",
                        "label": f"{b.boss_name} ({b.hp_pct:.0f}%)",
                        "x": int(b.x) * 64 + 32,
                        "y": int(b.y) * 64 + 32,
                        "hp_pct": float(b.hp_pct),
                        "active": True,
                    }
                )
        if tk_b or slot_key in self._tk_bosses:
            self._tk_bosses[slot_key] = tk_b
            if slot_key == self._get_focused_slot_key():
                self._dirty = True

    def handle_tien_khu_enemies(self, slot_key: str, enemies: List[dict]) -> None:
        now = time.monotonic()
        # CHỈ ghi nhận địch khi nhân vật THỰC SỰ đang ở trong Tiên Khư (đã xác thực bởi gói 0x96 / 0x97),
        # tuyệt đối KHÔNG tự bật cờ _in_tk_until từ gói 0x46 ở Chợ Trời / Thành / Boss!
        if now >= self._in_tk_until.get(slot_key, 0.0):
            return
        bucket = self._enemies.setdefault(slot_key, {})
        my_pos = self._my_pos.get(slot_key)
        for en in enemies:
            pid = int(en["pid"])
            rec = dict(en)
            rec["ts"] = now
            mhp = int(rec.get("max_hp", 0) or rec.get("hp", 0) or 0)
            if mhp > 0:
                self._enemy_max_hp[pid] = max(mhp, int(self._enemy_max_hp.get(pid, 0) or 0))
            rec["weapon"] = self._pvp_weapon.get(pid, "")
            rec["mount"] = self._pvp_mount.get(pid, "")
            prev = bucket.get(pid)
            vx, vy = 0.0, 0.0
            approaching = False
            if prev is not None:
                dt = now - float(prev.get("ts", now))
                if 0.04 <= dt <= 1.5:
                    vx = (float(rec["x"]) - float(prev["x"])) / dt
                    vy = (float(rec["y"]) - float(prev["y"])) / dt
                    if my_pos is not None and math.hypot(vx, vy) >= 40.0:
                        to_me_x = float(my_pos[0]) - float(rec["x"])
                        to_me_y = float(my_pos[1]) - float(rec["y"])
                        tlen = math.hypot(to_me_x, to_me_y)
                        if tlen > 1.0 and ((vx * to_me_x + vy * to_me_y) / (math.hypot(vx, vy) * tlen)) >= 0.45:
                            approaching = True
                elif dt < 0.04:
                    vx = float(prev.get("vx", 0.0) or 0.0)
                    vy = float(prev.get("vy", 0.0) or 0.0)
                    approaching = bool(prev.get("approaching", False))
            rec["vx"] = vx
            rec["vy"] = vy
            rec["approaching"] = approaching
            bucket[pid] = rec
        if slot_key == self._get_focused_slot_key():
            self._dirty = True

    def handle_enemy_left(self, slot_key: str, pid: int) -> None:
        bucket = self._enemies.get(slot_key)
        if bucket and pid in bucket:
            bucket.pop(pid, None)
            if slot_key == self._get_focused_slot_key():
                self._dirty = True

    def _tick_render(self) -> None:
        now = time.monotonic()
        if self._pvp_burst:
            self._flush_pvp_bursts(now)
        sk = self._get_focused_slot_key()
        in_tk = now < self._in_tk_until.get(sk, 0.0)
        slot_changed = sk != self._last_rendered_slot
        if slot_changed:
            self._last_rendered_slot = sk
            self._dirty = True

        # Quản lý tự hiện / tự ẩn La bàn nổi đúng theo tab đang xem
        if self._overlay is not None:
            want_show = self._preview_overlay or (in_tk and self.chk_overlay.isChecked())
            if want_show and not self._overlay.isVisible():
                self._overlay.reposition()
                self._overlay.show()
            elif not want_show and self._overlay.isVisible():
                self._overlay.hide()

        if not self._dirty and not in_tk:
            return
        self._dirty = False

        my_pos = self._my_pos.get(sk)
        if self._overlay is not None and self._overlay.isVisible():
            self._overlay.lbl_title.setText(f"🧭 TIÊN KHƯ ({sk})")
        objs = list(self._objects.get(sk, []))
        tk_bosses = self._tk_bosses.get(sk, [])
        if tk_bosses:
            objs.extend(tk_bosses)

        # Lọc bỏ địch đã biến mất > 4 giây
        en_bucket = self._enemies.get(sk, {})
        live_enemies = [e for e in en_bucket.values() if now - e.get("ts", 0.0) <= 4.0]
        if len(live_enemies) != len(en_bucket):
            self._enemies[sk] = {int(e["pid"]): e for e in live_enemies}

        filters = self._get_filters()
        bo_z = self._bo_zone.get(sk)
        self.canvas.set_data(my_pos, objs, live_enemies, filters, bo_zone=bo_z)
        if self._overlay is not None and self._overlay.isVisible():
            self._overlay.canvas.set_data(my_pos, objs, live_enemies, filters, bo_zone=bo_z)
            self._overlay.reposition()

        if in_tk:
            self.lbl_status.setText(f"🟢 Đang trong Tiên Khư ({sk}) · {len(live_enemies)} địch · {len(objs)} mục tiêu")
            self.lbl_status.setStyleSheet("color: #7ee787; font-size: 10px; font-weight: bold;")
        else:
            self.lbl_status.setText("⚪ Đang ngoài Tiên Khư (tự kích hoạt khi vào trận)")
            self.lbl_status.setStyleSheet("color: #8b949e; font-size: 10px;")

        if my_pos is None:
            return
        mx, my = my_pos

        # 1. Địch gần nhất (kèm Vũ khí, Max HP, Thú cưỡi & Cảnh báo áp sát <20ô)
        if live_enemies:
            nearest_en = min(live_enemies, key=lambda e: math.hypot(e["x"] - mx, e["y"] - my))
            dt = math.hypot(nearest_en["x"] - mx, nearest_en["y"] - my) / 64.0
            b = _bearing_vi(nearest_en["x"] - mx, nearest_en["y"] - my)
            hp_e = int(nearest_en.get("hp", 0) or 0)
            mhp_e = int(nearest_en.get("max_hp", 0) or hp_e)
            wpn_e = str(nearest_en.get("weapon") or self._pvp_weapon.get(int(nearest_en["pid"]), ""))
            mnt_e = str(nearest_en.get("mount") or self._pvp_mount.get(int(nearest_en["pid"]), ""))
            is_strong = mhp_e >= 6500
            is_soft = (0 < mhp_e < 4000) or (mhp_e > 0 and hp_e / float(mhp_e) < 0.60)
            is_appr = bool(nearest_en.get("approaching", False))

            hp_txt = f"{hp_e:,}/{mhp_e:,}".replace(",", ".") if mhp_e > 0 else ""
            meta_parts = [p for p in (wpn_e, hp_txt, mnt_e) if p]
            meta_s = f" ({' · '.join(meta_parts)})" if meta_parts else ""
            appr_s = " 🏃LAO TỚI!" if is_appr else ""

            danger_now = (dt <= 20.0 and (is_appr or is_strong)) or dt <= 15.0
            if danger_now:
                warn = "🚨 ĐỊCH KHỎE: " if is_strong else "🚨 ÁP SÁT: "
            elif is_soft:
                warn = "🟢 Địch mềm: "
            else:
                warn = "⚠ Địch: "

            txt = f"{warn}{b} · {dt:.1f}ô{meta_s}{appr_s} [{len(live_enemies)}]"
            self.lbl_near_enemy.setText(txt)
            if self._overlay is not None:
                short_m = f" · {wpn_e}" if wpn_e else ""
                short_hp = f" {mhp_e / 1000.0:.1f}k" if mhp_e >= 1000 else ""
                self._overlay.lbl_alert.setText(f"{warn}{b} {dt:.0f}ô{short_m}{short_hp}{appr_s}")
                self._overlay.lbl_alert.setStyleSheet(
                    "color: #ff4d4f; font-size: 10px; font-weight: bold; background: transparent;"
                    if danger_now
                    else (
                        "color: #56d364; font-size: 10px; font-weight: bold; background: transparent;"
                        if is_soft
                        else "color: #f2cc60; font-size: 10px; font-weight: bold; background: transparent;"
                    )
                )
                self._overlay.set_danger_border(danger_now and self.chk_prox_alert.isChecked())

            if in_tk and danger_now and self.chk_prox_alert.isChecked() and (now - self._last_prox_sfx_ts) >= 12.0:
                self._last_prox_sfx_ts = now
                try:
                    from modules.boss_radar import play_sfx_profile
                    play_sfx_profile("xianxia_flute")
                except Exception:
                    pass
        else:
            self.lbl_near_enemy.setText("🟢 Địch gần nhất: Chưa thấy (51 ô)")
            if self._overlay is not None:
                self._overlay.lbl_alert.setText("🟢 An toàn · 0 địch")
                self._overlay.lbl_alert.setStyleSheet(
                    "color: #7ee787; font-size: 10px; font-weight: bold; background: transparent;"
                )
                self._overlay.set_danger_border(False)

        # 1B. Boss Tiên Khư gần nhất (từ 0x58 map 218)
        if tk_bosses:
            nb = min(tk_bosses, key=lambda o: math.hypot(o["x"] - mx, o["y"] - my))
            dt = math.hypot(nb["x"] - mx, nb["y"] - my) / 64.0
            bdir = _bearing_vi(nb["x"] - mx, nb["y"] - my)
            self.lbl_near_boss.setText(f"👹 Boss: {nb['label']} · {bdir} ({dt:.0f} ô)")
        else:
            self.lbl_near_boss.setText("👹 Boss gần nhất: —")

        # 2. Đồ xịn / Bia / Di Hài gần nhất
        loot_objs = [o for o in objs if o["cat"] in ("chest_high", "bia", "corpse", "chest")]
        if loot_objs:
            # Ưu tiên chest_high/bia/corpse trước, nếu không có thì lấy chest thường
            hi = [o for o in loot_objs if o["cat"] in ("chest_high", "bia", "corpse")]
            pool = hi or loot_objs
            nl = min(pool, key=lambda o: math.hypot(o["x"] - mx, o["y"] - my))
            dt = math.hypot(nl["x"] - mx, nl["y"] - my) / 64.0
            b = _bearing_vi(nl["x"] - mx, nl["y"] - my)
            self.lbl_near_loot.setText(f"💎 Gần nhất: {nl['label']} · {b} ({dt:.1f} ô)")
        else:
            self.lbl_near_loot.setText("💎 Đồ xịn gần nhất: —")

        # 3. Độn Quang Trận gần nhất
        exts = [o for o in objs if o["cat"] == "extract"]
        if exts:
            ne = min(exts, key=lambda o: math.hypot(o["x"] - mx, o["y"] - my))
            dt = math.hypot(ne["x"] - mx, ne["y"] - my) / 64.0
            b = _bearing_vi(ne["x"] - mx, ne["y"] - my)
            self.lbl_near_extract.setText(f"🚪 Độn Quang: {b} · {dt:.1f} ô")
        else:
            self.lbl_near_extract.setText("🚪 Độn Quang: Chưa mở")
