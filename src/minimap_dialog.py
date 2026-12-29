"""
TuTienManager — KPM2 Live Tactical Mini-Map Dialog (v7.57 · Giai Đoạn 4)
Hiển thị trực quan địa hình tường tĩnh KPM2 (67 bản đồ) theo thời gian thực:
- Tường/nước KPM2, Cổng dịch chuyển (vòng 145px), Tuyến Chạy Bãi, Sự kiện map, Boss sống & vị trí tất cả acc cùng map.
- Chỉ chạy timer 300ms khi cửa sổ đang mở (0% CPU khi đóng).
"""
from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class _MiniMapCanvas(QWidget):
    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(520, 480)
        self._snap: Dict[str, Any] = {}
        self._bg_map_id: int = -1
        self._bg_img: Optional[QImage] = None

    def set_snapshot(self, snap: Dict[str, Any]) -> None:
        self._snap = snap or {}
        mid = int(self._snap.get("map_id", -1))
        if mid != self._bg_map_id:
            self._bg_map_id = mid
            self._rebuild_kpm2_image()
        self.update()

    def _rebuild_kpm2_image(self) -> None:
        self._bg_img = None
        gw = int(self._snap.get("grid_w", 0) or 0)
        gh = int(self._snap.get("grid_h", 0) or 0)
        blocked_set = self._snap.get("static_blocked")
        if gw <= 0 or gh <= 0 or not blocked_set:
            return
        img = QImage(gw, gh, QImage.Format.Format_RGB32)
        img.fill(QColor("#0d1117"))
        wall_col = QColor("#2a3545").rgb()
        for tx, ty in blocked_set:
            if 0 <= tx < gw and 0 <= ty < gh:
                img.setPixel(tx, ty, wall_col)
        self._bg_img = img

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.fillRect(self.rect(), QColor("#090d12"))

        snap = self._snap
        mid = int(snap.get("map_id", -1))
        if mid < 0:
            p.setPen(QColor("#8b949e"))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Chưa có nhân vật nào đang đứng trong bản đồ.")
            return

        gw = max(40, int(snap.get("grid_w", 0) or 0))
        gh = max(40, int(snap.get("grid_h", 0) or 0))
        world_w = float(gw * 64)
        world_h = float(gh * 64)

        pad = 14.0
        avail_w = max(100.0, float(self.width()) - 2 * pad)
        avail_h = max(100.0, float(self.height()) - 2 * pad)
        scale = min(avail_w / world_w, avail_h / world_h)
        ox = (float(self.width()) - world_w * scale) * 0.5
        oy = (float(self.height()) - world_h * scale) * 0.5

        def to_scr(wx: float, wy: float) -> QPointF:
            return QPointF(ox + wx * scale, oy + wy * scale)

        # 1) Nền lưới KPM2 (tường/nước)
        map_rect = QRectF(ox, oy, world_w * scale, world_h * scale)
        if self._bg_img is not None:
            p.drawImage(map_rect, self._bg_img)
        else:
            p.fillRect(map_rect, QColor("#0d1117"))
        p.setPen(QPen(QColor("#30363d"), 1.2))
        p.drawRect(map_rect)

        # 2) Cổng dịch chuyển (vòng tím bán kính 145px)
        portals = snap.get("portals") or []
        p_pen = QPen(QColor("#bc8cff"), 1.2, Qt.PenStyle.DashLine)
        p.setPen(p_pen)
        p.setBrush(QBrush(QColor(188, 140, 255, 36)))
        pr_px = max(4.0, 145.0 * scale)
        for ptx, pty in portals:
            c = to_scr(float(ptx), float(pty))
            p.drawEllipse(c, pr_px, pr_px)

        # 3) Tuyến Chạy Bãi (đường nét đứt cyan + số điểm)
        route_pts = snap.get("route_points") or []
        if len(route_pts) >= 2:
            r_pen = QPen(QColor("#39c5cf"), 1.6, Qt.PenStyle.DashLine)
            p.setPen(r_pen)
            for i in range(len(route_pts)):
                a = route_pts[i]
                b = route_pts[(i + 1) % len(route_pts)]
                p.drawLine(to_scr(float(a["x"]), float(a["y"])), to_scr(float(b["x"]), float(b["y"])))
            p.setBrush(QBrush(QColor("#39c5cf")))
            p.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
            for idx, pt in enumerate(route_pts):
                c = to_scr(float(pt["x"]), float(pt["y"]))
                p.drawEllipse(c, 3.2, 3.2)
                p.drawText(QPointF(c.x() + 4, c.y() - 3), str(idx + 1))

        # 4) Sự kiện map (vàng/cam)
        events = snap.get("events") or []
        p.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        for ev in events:
            c = to_scr(float(ev["x"]), float(ev["y"]))
            col = QColor(str(ev.get("color") or "#f2cc60"))
            p.setPen(QPen(col, 1.5))
            p.setBrush(QBrush(QColor(col.red(), col.green(), col.blue(), 70)))
            r_ev = max(5.0, float(ev.get("r", 160.0)) * scale)
            p.drawEllipse(c, r_ev, r_ev)
            p.drawText(QPointF(c.x() + 6, c.y() + 3), str(ev.get("label") or ""))

        # 5) Boss sống (đỏ rực)
        bosses = snap.get("bosses") or []
        for bs in bosses:
            c = to_scr(float(bs["x"]), float(bs["y"]))
            p.setPen(QPen(QColor("#ff7b72"), 1.6))
            p.setBrush(QBrush(QColor("#da3633")))
            p.drawEllipse(c, 5.5, 5.5)
            p.setPen(QColor("#ffa198"))
            p.drawText(QPointF(c.x() + 7, c.y() + 3), str(bs.get("label") or "Boss"))

        # 6) Các nhân vật trên cùng map (xanh lá)
        players = snap.get("players") or []
        for pl in players:
            c = to_scr(float(pl["x"]), float(pl["y"]))
            is_focus = bool(pl.get("focus", False))
            p.setPen(QPen(QColor("#ffffff" if is_focus else "#3fb950"), 1.6))
            p.setBrush(QBrush(QColor("#3fb950" if is_focus else "#238636")))
            p.drawEllipse(c, 5.0 if is_focus else 4.0, 5.0 if is_focus else 4.0)
            p.setPen(QColor("#e6edf3"))
            p.drawText(QPointF(c.x() + 7, c.y() - 4), str(pl.get("name") or ""))


class Kpm2MiniMapDialog(QDialog):
    """Cửa sổ Bản đồ Mini-Map KPM2 trực quan (tự động tắt timer khi đóng)."""

    def __init__(self, snapshot_provider: Callable[[str], Dict[str, Any]], slot_choices: List[Tuple[str, str]], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("🗺 Bản Đồ Trực Quan KPM2 (Live Tactical Radar)")
        self.resize(620, 580)
        self._provider = snapshot_provider

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(QLabel("Theo dõi acc:"))
        self.cmb_acc = QComboBox()
        for sk, lbl in slot_choices:
            self.cmb_acc.addItem(lbl, sk)
        self.cmb_acc.currentIndexChanged.connect(self._tick)
        top.addWidget(self.cmb_acc, 1)

        self.lbl_map_info = QLabel("—")
        self.lbl_map_info.setStyleSheet("color: #79c0ff; font-weight: bold; font-size: 11px;")
        top.addWidget(self.lbl_map_info)

        btn_cls = QPushButton("Đóng")
        btn_cls.clicked.connect(self.close)
        top.addWidget(btn_cls)
        root.addLayout(top)

        self.canvas = _MiniMapCanvas(self)
        root.addWidget(self.canvas, 1)

        legend = QLabel("🟢 Nhân vật   🔴 Boss   🟡 Sự kiện / Khai Khẩu   🟣 Cổng (145px)   🩵 Tuyến Chạy Bãi   ⬛ Tường KPM2")
        legend.setStyleSheet("color: #8b949e; font-size: 10px;")
        root.addWidget(legend)

        self._timer = QTimer(self)
        self._timer.setInterval(300)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._tick()

    def _tick(self) -> None:
        sk = str(self.cmb_acc.currentData() or "")
        snap = self._provider(sk) if sk else {}
        self.canvas.set_snapshot(snap)
        if snap and int(snap.get("map_id", -1)) >= 0:
            self.lbl_map_info.setText(
                f"{snap.get('map_name', '')} (#{snap.get('map_id')}) · K{snap.get('channel', 1)}"
            )
        else:
            self.lbl_map_info.setText("Chưa vào map")

    def closeEvent(self, event) -> None:
        self._timer.stop()
        super().closeEvent(event)
