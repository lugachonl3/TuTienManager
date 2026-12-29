from diag_logger import log_suppressed
import json
import random
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from feature_verifier import get_verifier
from gear_filter_engine import GEAR_SLOTS, get_all_filterable_affixes
from knowledge_engine import DEFAULT_AFFIX_NAMES
from modules.base_module import BaseModule
from packet_decoder import _read_varint, _zigzag_decode, encode_zigzag_varint

TAY_LUYEN_STONE_ID = 6913

# Bảng đầy đủ 20 loại đá chế tác & byte `mode` mặc định đã xác thực 100% từ capture thực tế
STONE_CATALOG: Dict[int, Tuple[str, int]] = {
    6910: ("Khai Linh Thạch", 0),
    6911: ("Điểm Kim Thạch", 0),
    6912: ("Thăng Phẩm Thạch", 0),
    6913: ("Tẩy Luyện Thạch", 1),
    6914: ("Phụ Linh Thạch", 0),
    6915: ("Hóa Cốt Thạch", 1),
    6916: ("Định Tính Thạch", 1),
    6917: ("Quy Nguyên Thạch", 1),
    6918: ("Tạo Hóa Thạch", 0),
    7600: ("Ngưng Linh Thạch", 0),
    7685: ("Huyền Thăng Phẩm", 4),
    7686: ("Thiên Thăng Phẩm", 4),
    7687: ("Huyền Tẩy Luyện", 5),
    7688: ("Thiên Tẩy Luyện", 5),
    7689: ("Huyền Phụ Linh", 4),
    7690: ("Thiên Phụ Linh", 4),
    7758: ("Huyền Khai Linh", 4),
    7759: ("Thiên Khai Linh", 4),
    7760: ("Huyền Ngưng Linh", 4),
    7761: ("Thiên Ngưng Linh", 4),
}

_KNOWN_CRAFT_STONES: Dict[int, str] = {sid: info[0] for sid, info in STONE_CATALOG.items()}

# Tùy chọn đá cho từng trường hợp (0 = Dừng để người chơi tự bấm)
_RULE_0_CHOICES: List[Tuple[int, str]] = [
    (0, "⏹ Dừng (tự bấm)"),
    (6910, "Khai Linh (#6910)"),
    (7758, "Huyền Khai Linh (#7758)"),
    (7759, "Thiên Khai Linh (#7759)"),
    (6911, "Điểm Kim (#6911)"),
]
_RULE_1_WRONG_SIDE_CHOICES: List[Tuple[int, str]] = [
    (0, "⏹ Dừng (tự bấm)"),
    (6917, "Quy Nguyên (#6917)"),
]
_RULE_1_MISS_CHOICES: List[Tuple[int, str]] = [
    (6913, "Tẩy Luyện (#6913)"),
    (7687, "Huyền Tẩy (#7687)"),
    (7688, "Thiên Tẩy (#7688)"),
    (6917, "Quy Nguyên (#6917)"),
    (0, "⏹ Dừng (tự bấm)"),
]
_RULE_1_HIT_CHOICES: List[Tuple[int, str]] = [
    (0, "⏹ Dừng (chỉ 1 dòng)"),
    (7600, "Ngưng Linh (#7600)"),
    (7760, "Huyền Ngưng Linh (#7760)"),
    (7761, "Thiên Ngưng Linh (#7761)"),
    (6912, "Thăng Phẩm (#6912)"),
    (7685, "Huyền Thăng Phẩm (#7685)"),
    (7686, "Thiên Thăng Phẩm (#7686)"),
]
_RULE_2_MISS_CHOICES: List[Tuple[int, str]] = [
    (0, "⏹ Dừng (tự bấm)"),
    (6915, "Hóa Cốt (#6915)"),
    (6913, "Tẩy Luyện (#6913)"),
    (7687, "Huyền Tẩy (#7687)"),
    (6917, "Quy Nguyên (#6917)"),
]


def get_affix_side(aid: int) -> str:
    """
    Phân định chính xác bên Cương (Prefix) vs Nhu (Suffix) đã đối chiếu 100% từ trang-bi.html & 707 dòng craft:
    - Cương: 101..112 (12 dòng Cương chung) + 150..159 & 190 (10 dòng % ST đơn hệ).
    - Nhu:   113..139 (dòng Nhu chung) + 160..169 (dòng Nhu mở rộng).
    """
    if (101 <= aid <= 112) or (150 <= aid <= 159) or aid == 190:
        return "cuong"
    if (113 <= aid <= 139) or (160 <= aid <= 169):
        return "nhu"
    return "unknown"


def parse_reforge_send_pkt(raw_pkt: bytes) -> Optional[dict]:
    """Giải mã gói SEND 15 89 04 0c [bag_slot, gear_item_id, stone_id, -1, stone_id, mode, 0*6]."""
    if not raw_pkt or len(raw_pkt) < 6 or raw_pkt[0] != 0x15 or raw_pkt[1] != 0x89 or raw_pkt[2] != 0x04:
        return None
    off = 4
    vals: List[int] = []
    while off < len(raw_pkt) and len(vals) < 12:
        v, off = _read_varint(raw_pkt, off)
        if v is None:
            break
        vals.append(_zigzag_decode(v))
    if len(vals) < 6:
        return None
    return {
        "bag_slot": int(vals[0]),
        "gear_item_id": int(vals[1]),
        "stone_id": int(vals[2]),
        "mode": int(vals[5]),
    }


def build_reforge_send_pkt(bag_slot: int, gear_item_id: int, stone_id: int, mode: int) -> bytes:
    """Dựng gói SEND 15 89 04 khớp từng byte với client game cho bất kỳ viên đá chế tác nào."""
    vals = [int(bag_slot), int(gear_item_id), int(stone_id), -1, int(stone_id), int(mode), 0, 0, 0, 0, 0, 0]
    return b"\x15\x89\x04\x0c" + b"".join(encode_zigzag_varint(x) for x in vals)


def parse_gear_affixes(gear_val: str) -> List[dict]:
    """Trả về danh sách đầy đủ từng dòng chỉ số [{id, tier, val, side}] từ chuỗi 0x5e."""
    if ".." not in gear_val:
        return []
    tail = gear_val.split("..", 1)[1].strip()
    if not tail:
        return []
    # Cắt bỏ rác nhị phân nếu có byte điều khiển ở cuối gói 0x5e
    for i, ch in enumerate(tail):
        if ord(ch) < 32:
            tail = tail[:i]
            break
    out: List[dict] = []
    for seg in tail.split("+"):
        toks = seg.strip().split(":")
        if len(toks) >= 3:
            try:
                aid = int(toks[0])
                out.append(
                    {
                        "id": aid,
                        "tier": int(toks[1]),
                        "val": toks[2],
                        "side": get_affix_side(aid),
                    }
                )
            except ValueError:
                continue
    return out


def _custom_affix_path(base_dir: Path) -> Path:
    return Path(base_dir) / "memory" / "knowledge" / "affix_names_custom.json"


def load_custom_affix_names(base_dir: Path) -> Dict[int, str]:
    p = _custom_affix_path(base_dir)
    if not p.is_file():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {int(k): str(v).strip() for k, v in raw.items() if str(k).isdigit() and str(v).strip()}
    except Exception as _exc:
        log_suppressed('reforge_helper.load_custom_affix_names', _exc)
    return {}


def parse_gear_line_tiers(
    gear_val: str, affix_names: Optional[Dict[int, str]] = None
) -> Tuple[List[int], str]:
    """Giải mã chuỗi 0x5e thành (danh sách cấp dòng, chuỗi tóm tắt có nhãn Cương/Nhu + tên dòng)."""
    affixes = parse_gear_affixes(gear_val)
    if not affixes:
        return ([], "(0 dòng · Thường)")
    names = affix_names if affix_names is not None else DEFAULT_AFFIX_NAMES
    tiers: List[int] = []
    parts_txt: List[str] = []
    for a in affixes:
        sid = int(a["id"])
        tier = int(a["tier"])
        val = a["val"]
        side = a.get("side", "unknown")
        side_tag = "C" if side == "cuong" else ("N" if side == "nhu" else "?")
        tiers.append(tier)
        nm = names.get(sid, f"#{sid}")
        parts_txt.append(f"[{side_tag}]{nm}:C{tier}({val})")
    return (tiers, ", ".join(parts_txt))


class ReforgeHelperModule(BaseModule):
    """
    Craft Pro — Máy Trạng Thái Chế Tác Đa Đá (100% WebSocket lockstep):
    - Người dùng tự chọn viên đá cho từng tình huống (0 dòng, 1 dòng sai bên Cương/Nhu, 1 dòng chưa đạt,
      1 dòng đạt muốn ép dòng 2, 2 dòng chưa đạt) hoặc chọn '⏹ Dừng' ở bất kỳ bước nào.
    - Mỗi viên bắn 1 gói, chờ đủ ACK (0x62) + kết quả thật (0x5e), có chống dừng oan khi rớt 1 gói 0x5e.
    """

    module_id = "reforge_helper"
    module_name = "Tẩy Luyện"
    module_icon = "🔨"
    title = "🔨 Tẩy"

    def __init__(self, context, parent=None) -> None:
        super().__init__(context, parent)
        self.cfg = self.context.get_module_config(
            self.module_id,
            {
                "target_slot_key": "G1S1",
                "target_tier": 5,
                "min_lines": 1,
                "target_side": "any",  # any | cuong | nhu
                "target_affix_id": 0,
                "max_stones": 100,
                "delay_ms": 450,
                # 5 quy tắc tự chọn đá theo từng tình huống (0 = Dừng an toàn)
                "stone_0_lines": 0,
                "stone_1_wrong_side": 0,
                "stone_1_miss": 6913,
                "stone_1_hit": 0,
                "stone_2_miss": 0,
            },
        )
        self._running = False
        self._active_slot_key = ""
        self._waiting_result = False
        self._got_ack_for_roll = False
        self._consec_5e_timeouts = 0
        self._rolls_done = 0
        self._session_stone_used: Dict[int, int] = {}
        self._last_dispatched_stone: Tuple[int, int] = (TAY_LUYEN_STONE_ID, 1)

        # Dữ liệu khóa món đồ & mode đá tự học theo từng acc
        self._locked_item_meta: Dict[str, dict] = {}  # slot_key -> {bag_slot, gear_item_id}
        self._learned_stone_modes: Dict[int, int] = {}
        self._latest_gear: Dict[str, Dict[str, str]] = {}
        self._target_gear_key: Dict[str, str] = {}
        self._slot_keys: List[str] = []
        self._updating_ui = False

        # Bảng tên dòng hợp nhất (DEFAULT_AFFIX_NAMES + affix_names_custom.json)
        self._affix_names: Dict[int, str] = dict(DEFAULT_AFFIX_NAMES)
        self._affix_names.update(load_custom_affix_names(self.context.config.base_dir))

        self._next_timer = QTimer(self)
        self._next_timer.setSingleShot(True)
        self._next_timer.timeout.connect(self._send_next_roll)

        self._timeout_timer = QTimer(self)
        self._timeout_timer.setSingleShot(True)
        self._timeout_timer.timeout.connect(self._on_roll_timeout)

        self._build_ui()
        self.refresh_slots()

    # ==================== XÂY DỰNG GIAO DIỆN ====================

    @staticmethod
    def _make_stone_combo(choices: List[Tuple[int, str]], cur_val: int, tip: str, on_change) -> QComboBox:
        cmb = QComboBox()
        cmb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        cmb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        cmb.setMinimumContentsLength(5)
        cmb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        cmb.setStyleSheet("font-size: 10px;")
        for sid, lbl in choices:
            cmb.addItem(lbl, sid)
        idx = cmb.findData(int(cur_val))
        cmb.setCurrentIndex(idx if idx >= 0 else 0)
        cmb.setToolTip(tip)
        cmb.currentIndexChanged.connect(on_change)
        return cmb

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(2, 2, 2, 2)
        outer.setSpacing(4)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        root = QVBoxLayout(inner)
        root.setContentsMargins(3, 3, 3, 3)
        root.setSpacing(5)

        info_lbl = QLabel(
            "🔨 Bấm tay 1 viên đá bất kỳ lên món đồ để khóa ô đồ, "
            "rồi chọn đá cho từng tình huống bên dưới và bấm Bắt đầu."
        )
        info_lbl.setWordWrap(True)
        info_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        info_lbl.setStyleSheet(
            "background-color: #16202e; color: #79c0ff; border: 1px solid #2b4568; "
            "border-radius: 4px; padding: 4px 6px; font-size: 10px;"
        )
        root.addWidget(info_lbl)

        # Chọn tài khoản
        row_acc = QHBoxLayout()
        row_acc.setSpacing(4)
        lbl_acc = QLabel("Acc:")
        lbl_acc.setStyleSheet("color: #c9d1d9; font-size: 10px; font-weight: bold;")
        self.cmb_slot = QComboBox()
        self.cmb_slot.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.cmb_slot.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_slot.setMinimumContentsLength(5)
        self.cmb_slot.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.cmb_slot.currentIndexChanged.connect(self._on_slot_changed)
        row_acc.addWidget(lbl_acc)
        row_acc.addWidget(self.cmb_slot, 1)
        root.addLayout(row_acc)

        # Thẻ hiển thị món đồ đã khóa
        self.lbl_locked = QLabel("⏳ Chưa khóa món đồ — hãy bấm tay 1 viên đá lên đồ")
        self.lbl_locked.setWordWrap(True)
        self.lbl_locked.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_locked.setStyleSheet(
            "background-color: #0d1117; color: #f2cc60; border: 1px solid #30363d; "
            "border-radius: 4px; padding: 4px 6px; font-size: 10px; font-weight: bold;"
        )
        root.addWidget(self.lbl_locked)

        # Bộ đếm đá tồn kho / phiên
        self.lbl_stones = QLabel("📦 Đá phiên này: chưa dùng viên nào")
        self.lbl_stones.setWordWrap(True)
        self.lbl_stones.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_stones.setStyleSheet(
            "background-color: #0d1117; color: #8b949e; border: 1px solid #21262d; "
            "border-radius: 4px; padding: 3px 6px; font-size: 9px;"
        )
        root.addWidget(self.lbl_stones)

        # Khối 1: Mục tiêu dừng
        cfg_box = QFrame()
        cfg_box.setStyleSheet(
            "QFrame { background-color: #0d1117; border: 1px solid #263040; border-radius: 4px; }"
        )
        cfg_lay = QVBoxLayout(cfg_box)
        cfg_lay.setContentsMargins(6, 5, 6, 5)
        cfg_lay.setSpacing(4)

        r1 = QHBoxLayout()
        r1.setSpacing(4)
        l_t = QLabel("Cấp ≥:")
        l_t.setStyleSheet("color: #e6edf3; font-size: 10px; border: none;")
        self.spn_tier = QSpinBox()
        self.spn_tier.setRange(1, 5)
        self.spn_tier.setValue(int(self.cfg.get("target_tier", 5)))
        self.spn_tier.valueChanged.connect(self._save_cfg)

        l_m = QLabel("Dòng:")
        l_m.setStyleSheet("color: #e6edf3; font-size: 10px; border: none;")
        self.spn_lines = QSpinBox()
        self.spn_lines.setRange(1, 6)
        self.spn_lines.setValue(int(self.cfg.get("min_lines", 1)))
        self.spn_lines.valueChanged.connect(self._save_cfg)
        r1.addWidget(l_t)
        r1.addWidget(self.spn_tier)
        r1.addWidget(l_m)
        r1.addWidget(self.spn_lines)
        cfg_lay.addLayout(r1)

        r_side = QHBoxLayout()
        r_side.setSpacing(4)
        l_side = QLabel("Bên:")
        l_side.setStyleSheet("color: #e6edf3; font-size: 10px; border: none;")
        self.cmb_target_side = QComboBox()
        self.cmb_target_side.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.cmb_target_side.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_target_side.setMinimumContentsLength(5)
        self.cmb_target_side.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.cmb_target_side.setStyleSheet("font-size: 10px;")
        self.cmb_target_side.addItem("Bất kỳ (Cương/Nhu)", "any")
        self.cmb_target_side.addItem("Chỉ bên Cương [C]", "cuong")
        self.cmb_target_side.addItem("Chỉ bên Nhu [N]", "nhu")
        idx_s = self.cmb_target_side.findData(str(self.cfg.get("target_side", "any")))
        self.cmb_target_side.setCurrentIndex(idx_s if idx_s >= 0 else 0)
        self.cmb_target_side.setToolTip("Chọn bên Cương hoặc Nhu cần giữ; nếu Hóa Cốt làm rơi sang bên kia sẽ chạy quy tắc '1 dòng sai bên'")
        self.cmb_target_side.currentIndexChanged.connect(self._save_cfg)
        r_side.addWidget(l_side)
        r_side.addWidget(self.cmb_target_side, 1)
        cfg_lay.addLayout(r_side)

        r4 = QHBoxLayout()
        r4.setSpacing(4)
        # Hàng lọc theo Ô trang bị (dùng AFFIX_META từ gear2.json để chỉ hiện các dòng CÓ THỂ RA trên ô đồ đó!)
        r_slot_f = QHBoxLayout()
        r_slot_f.setSpacing(4)
        l_sf = QLabel("Ô đồ:")
        l_sf.setStyleSheet("color: #e6edf3; font-size: 10px; border: none;")
        self.cmb_gear_slot = QComboBox()
        self.cmb_gear_slot.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.cmb_gear_slot.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_gear_slot.setMinimumContentsLength(5)
        self.cmb_gear_slot.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.cmb_gear_slot.setStyleSheet("font-size: 10px;")
        self.cmb_gear_slot.addItem("Mọi ô trang bị (64 dòng)", "")
        for gs in GEAR_SLOTS:
            self.cmb_gear_slot.addItem(gs, gs)
        prev_gs = str(self.cfg.get("gear_slot_filter", "") or "")
        gsi = self.cmb_gear_slot.findData(prev_gs)
        if gsi >= 0:
            self.cmb_gear_slot.setCurrentIndex(gsi)
        self.cmb_gear_slot.setToolTip("Lọc danh sách dòng theo đúng ô trang bị đang tẩy (tránh đặt nhầm dòng không thể ra!)")
        self.cmb_gear_slot.currentIndexChanged.connect(self._on_gear_slot_filter_changed)
        r_slot_f.addWidget(l_sf)
        r_slot_f.addWidget(self.cmb_gear_slot, 1)
        cfg_lay.addLayout(r_slot_f)

        l_af = QLabel("Dòng:")
        l_af.setStyleSheet("color: #e6edf3; font-size: 10px; border: none;")
        self.cmb_target_affix = QComboBox()
        self.cmb_target_affix.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.cmb_target_affix.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_target_affix.setMinimumContentsLength(5)
        self.cmb_target_affix.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.cmb_target_affix.setStyleSheet("font-size: 10px;")
        self._populate_affix_combo()
        self.cmb_target_affix.setToolTip("Chọn 1 dòng cụ thể (hoặc Bất kỳ dòng nào)")
        self.cmb_target_affix.currentIndexChanged.connect(self._save_cfg)
        btn_name_af = QPushButton("✏")
        btn_name_af.setFixedWidth(30)
        btn_name_af.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_name_af.setToolTip("Đặt tên tiếng Việt cho mã dòng #ID (vd: 106=+Sinh lực) — lưu vĩnh viễn")
        btn_name_af.clicked.connect(self._prompt_custom_affix_name)
        r4.addWidget(l_af)
        r4.addWidget(self.cmb_target_affix, 1)
        r4.addWidget(btn_name_af)
        cfg_lay.addLayout(r4)

        r2 = QHBoxLayout()
        r2.setSpacing(4)
        l_max = QLabel("Tối đa:")
        l_max.setStyleSheet("color: #e6edf3; font-size: 10px; border: none;")
        self.spn_max = QSpinBox()
        self.spn_max.setRange(1, 999)
        self.spn_max.setValue(int(self.cfg.get("max_stones", 100)))
        self.spn_max.setSuffix(" viên")
        self.spn_max.valueChanged.connect(self._save_cfg)
        r2.addWidget(l_max)
        r2.addWidget(self.spn_max, 1)
        cfg_lay.addLayout(r2)

        r3 = QHBoxLayout()
        r3.setSpacing(4)
        l_del = QLabel("Nhịp giãn:")
        l_del.setStyleSheet("color: #e6edf3; font-size: 10px; border: none;")
        self.spn_delay_ms = QSpinBox()
        self.spn_delay_ms.setRange(300, 3000)
        self.spn_delay_ms.setSingleStep(50)
        self.spn_delay_ms.setValue(int(self.cfg.get("delay_ms", 450)))
        self.spn_delay_ms.setSuffix(" ms")
        self.spn_delay_ms.setToolTip("Nghỉ tối thiểu sau khi nhận 0x5e (+0..180ms jitter). Mặc định 450ms (~0.65s/viên, nhanh & an toàn)")
        self.spn_delay_ms.valueChanged.connect(self._save_cfg)
        r3.addWidget(l_del)
        r3.addWidget(self.spn_delay_ms, 1)
        cfg_lay.addLayout(r3)
        root.addWidget(cfg_box)

        # Khối 2: Bảng quy tắc tự chọn đá cho 5 tình huống
        rule_box = QFrame()
        rule_box.setStyleSheet(
            "QFrame { background-color: #0d1117; border: 1px solid #2b3a4d; border-radius: 4px; }"
        )
        rule_lay = QVBoxLayout(rule_box)
        rule_lay.setContentsMargins(6, 5, 6, 5)
        rule_lay.setSpacing(4)

        lbl_r = QLabel("⚙ Tự chọn đá theo tình huống:")
        lbl_r.setStyleSheet("color: #f2cc60; font-size: 10px; font-weight: bold; border: none;")
        rule_lay.addWidget(lbl_r)

        def _add_rule_row(label_txt: str, cmb: QComboBox) -> None:
            row = QHBoxLayout()
            row.setSpacing(4)
            lb = QLabel(label_txt)
            lb.setFixedWidth(82)
            lb.setStyleSheet("color: #c9d1d9; font-size: 10px; border: none;")
            row.addWidget(lb)
            row.addWidget(cmb, 1)
            rule_lay.addLayout(row)

        self.cmb_stone_0 = self._make_stone_combo(
            _RULE_0_CHOICES,
            int(self.cfg.get("stone_0_lines", 0)),
            "Khi món về 0 dòng (Thường): dùng Khai Linh nào để mở lại 1 dòng",
            self._save_cfg,
        )
        self.cmb_stone_1_wrong = self._make_stone_combo(
            _RULE_1_WRONG_SIDE_CHOICES,
            int(self.cfg.get("stone_1_wrong_side", 0)),
            "Khi còn 1 dòng nhưng SAI bên (vd cần Cương lại ra Nhu): chọn Quy Nguyên để xóa về 0 dòng mở lại",
            self._save_cfg,
        )
        self.cmb_stone_1_miss = self._make_stone_combo(
            _RULE_1_MISS_CHOICES,
            int(self.cfg.get("stone_1_miss", 6913)),
            "Khi có 1 dòng đúng bên nhưng chưa đạt cấp/dòng mục tiêu",
            self._save_cfg,
        )
        self.cmb_stone_1_hit = self._make_stone_combo(
            _RULE_1_HIT_CHOICES,
            int(self.cfg.get("stone_1_hit", 0)),
            "Khi dòng 1 ĐÃ ĐẠT (vd C5) và Số dòng ≥ 2: chọn đá Ngưng Linh / Thăng Phẩm để ép dòng 2",
            self._save_cfg,
        )
        self.cmb_stone_2_miss = self._make_stone_combo(
            _RULE_2_MISS_CHOICES,
            int(self.cfg.get("stone_2_miss", 0)),
            "Khi món có 2 dòng nhưng chưa đủ điều kiện dừng: thường chọn Hóa Cốt (#6915) rút về 1 dòng",
            self._save_cfg,
        )

        _add_rule_row("0 dòng:", self.cmb_stone_0)
        _add_rule_row("1d sai bên:", self.cmb_stone_1_wrong)
        _add_rule_row("1d chưa đạt:", self.cmb_stone_1_miss)
        _add_rule_row("1d đạt → 2d:", self.cmb_stone_1_hit)
        _add_rule_row("2d chưa đạt:", self.cmb_stone_2_miss)
        root.addWidget(rule_box)

        # Nút Bắt đầu / Dừng
        self.btn_toggle = QPushButton("▶ Bắt đầu Tự Chế Tác")
        self.btn_toggle.setObjectName("PrimaryBtn")
        self.btn_toggle.setMinimumHeight(30)
        self.btn_toggle.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle.clicked.connect(self._toggle_running)
        root.addWidget(self.btn_toggle)

        self.lbl_status = QLabel("Trạng thái: Đang chờ")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_status.setStyleSheet("color: #8b949e; font-size: 10px; font-weight: bold;")
        root.addWidget(self.lbl_status)

        self.log_list = QListWidget()
        self.log_list.setMinimumHeight(130)
        self.log_list.setStyleSheet(
            "QListWidget { background-color: #0d1117; color: #c9d1d9; border: 1px solid #263040; "
            "border-radius: 4px; font-size: 10px; }"
        )
        root.addWidget(self.log_list, 1)

        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

    def _on_gear_slot_filter_changed(self, _idx: int = 0) -> None:
        self._populate_affix_combo()
        self._save_cfg()

    def _populate_affix_combo(self) -> None:
        prev_aid = int(self.cfg.get("target_affix_id", 0) or 0)
        slot_f = str(self.cmb_gear_slot.currentData() or "") if hasattr(self, "cmb_gear_slot") else ""
        self.cmb_target_affix.blockSignals(True)
        self.cmb_target_affix.clear()
        self.cmb_target_affix.addItem("Bất kỳ dòng nào", 0)
        # Dùng 64 dòng chính chủ lọc theo ô trang bị + giữ lại tên custom của người dùng nếu có
        shown = set()
        for aid, anm, aside in get_all_filterable_affixes(slot_f):
            if aside == "Phúc Duyên":
                continue  # Tẩy luyện không tẩy dòng Phúc Duyên
            nm_eff = self._affix_names.get(aid, anm)
            side_tag = "C" if get_affix_side(aid) == "cuong" else ("N" if get_affix_side(aid) == "nhu" else "?")
            self.cmb_target_affix.addItem(f"[{side_tag}] {nm_eff} (#{aid})", aid)
            shown.add(aid)
        if not slot_f:
            for aid, anm in sorted(self._affix_names.items()):
                if aid not in shown:
                    side_tag = "C" if get_affix_side(aid) == "cuong" else ("N" if get_affix_side(aid) == "nhu" else "?")
                    self.cmb_target_affix.addItem(f"[{side_tag}] {anm} (#{aid})", aid)
        idx = self.cmb_target_affix.findData(prev_aid)
        self.cmb_target_affix.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_target_affix.blockSignals(False)

    def _prompt_custom_affix_name(self) -> None:
        text, ok = QInputDialog.getText(
            self,
            "Đặt tên mã dòng #ID",
            "Nhập dạng  ID=Tên dòng  (vd: 106=+Sinh lực hoặc 114=+% ST Chí mạng):",
        )
        if not ok or "=" not in text:
            return
        left, right = text.split("=", 1)
        left = left.strip().lstrip("#")
        right = right.strip()
        if not left.isdigit() or not right:
            return
        aid = int(left)
        self._affix_names[aid] = right
        try:
            p = _custom_affix_path(self.context.config.base_dir)
            p.parent.mkdir(parents=True, exist_ok=True)
            cur = load_custom_affix_names(self.context.config.base_dir)
            cur[aid] = right
            p.write_text(json.dumps({str(k): v for k, v in sorted(cur.items())}, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as _exc:
            log_suppressed('reforge_helper._prompt_custom_affix_name', _exc)
        self._populate_affix_combo()
        self._refresh_locked_label()
        self._append_log(f"✏ Đã lưu tên dòng #{aid} = {right}")

    # ==================== QUẢN LÝ SLOT & CẤU HÌNH ====================

    def _save_cfg(self) -> None:
        if self._updating_ui:
            return
        self.cfg["target_tier"] = int(self.spn_tier.value())
        self.cfg["min_lines"] = int(self.spn_lines.value())
        self.cfg["target_side"] = str(self.cmb_target_side.currentData() or "any")
        self.cfg["max_stones"] = int(self.spn_max.value())
        self.cfg["delay_ms"] = int(self.spn_delay_ms.value())
        self.cfg["target_affix_id"] = int(self.cmb_target_affix.currentData() or 0)
        if hasattr(self, "cmb_gear_slot"):
            self.cfg["gear_slot_filter"] = str(self.cmb_gear_slot.currentData() or "")
        self.cfg["stone_0_lines"] = int(self.cmb_stone_0.currentData() or 0)
        self.cfg["stone_1_wrong_side"] = int(self.cmb_stone_1_wrong.currentData() or 0)
        self.cfg["stone_1_miss"] = int(self.cmb_stone_1_miss.currentData() or 0)
        self.cfg["stone_1_hit"] = int(self.cmb_stone_1_hit.currentData() or 0)
        self.cfg["stone_2_miss"] = int(self.cmb_stone_2_miss.currentData() or 0)
        idx = self.cmb_slot.currentIndex()
        if 0 <= idx < len(self._slot_keys):
            self.cfg["target_slot_key"] = self._slot_keys[idx]
        self.context.save_module_config(self.module_id, self.cfg)

    def _on_slot_changed(self, _idx: int) -> None:
        self._save_cfg()
        self._refresh_locked_label()

    def _selected_slot_key(self) -> str:
        idx = self.cmb_slot.currentIndex()
        if 0 <= idx < len(self._slot_keys):
            return self._slot_keys[idx]
        return str(self.cfg.get("target_slot_key") or "G1S1")

    def _get_slot_by_key(self, sk: str):
        if len(sk) >= 4 and sk[0] == "G" and "S" in sk:
            try:
                g_s, s_s = sk[1:].split("S", 1)
                gi, si = int(g_s) - 1, int(s_s) - 1
                groups = self.context.get_groups()
                if 0 <= gi < len(groups) and 0 <= si < len(groups[gi].slots):
                    return groups[gi].slots[si]
            except ValueError:
                pass
        return None

    def refresh_slots(self) -> None:
        self._updating_ui = True
        try:
            want_sk = str(self.cfg.get("target_slot_key") or "G1S1")
            self.cmb_slot.clear()
            self._slot_keys.clear()
            sel_i = 0
            for gi, gw in enumerate(self.context.get_groups()):
                for si, sl in enumerate(gw.slots):
                    sk = f"G{gi + 1}S{si + 1}"
                    self._slot_keys.append(sk)
                    self.cmb_slot.addItem(f"{sl.display_name} ({sk})")
                    if sk == want_sk:
                        sel_i = len(self._slot_keys) - 1
            if self._slot_keys:
                self.cmb_slot.setCurrentIndex(sel_i)
        finally:
            self._updating_ui = False
        self._refresh_locked_label()

    def move_slot(self, group_idx: int, from_idx: int, to_idx: int) -> None:
        self.refresh_slots()

    def _append_log(self, text: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_list.insertItem(0, f"[{ts}] {text}")
        while self.log_list.count() > 80:
            self.log_list.takeItem(self.log_list.count() - 1)

    def _refresh_stones_label(self) -> None:
        if not self._session_stone_used:
            self.lbl_stones.setText("📦 Đá phiên này: chưa dùng viên nào")
            return
        parts = [f"{_KNOWN_CRAFT_STONES.get(sid, f'#{sid}')}: {cnt}" for sid, cnt in sorted(self._session_stone_used.items())]
        self.lbl_stones.setText("📦 Đã dùng phiên này: " + " · ".join(parts))

    def _refresh_locked_label(self) -> None:
        sk = self._selected_slot_key()
        has_meta = sk in self._locked_item_meta
        gkey = self._target_gear_key.get(sk, "")
        gmap = self._latest_gear.get(sk) or {}
        if has_meta and gkey and gkey in gmap:
            tiers, desc = parse_gear_line_tiers(gmap[gkey], self._affix_names)
            self.lbl_locked.setText(f"✅ Khóa [{gkey}] · {desc}")
            self.lbl_locked.setStyleSheet(
                "background-color: #0d1117; color: #56d364; border: 1px solid #2ea043; "
                "border-radius: 4px; padding: 4px 6px; font-size: 10px; font-weight: bold;"
            )
        elif has_meta:
            self.lbl_locked.setText("✅ Đã bắt ô đồ (chờ nhận 0x5e...)")
            self.lbl_locked.setStyleSheet(
                "background-color: #0d1117; color: #79c0ff; border: 1px solid #2b4568; "
                "border-radius: 4px; padding: 4px 6px; font-size: 10px; font-weight: bold;"
            )
        else:
            self.lbl_locked.setText("⏳ Chưa khóa món đồ — hãy bấm tay 1 viên đá lên đồ")
            self.lbl_locked.setStyleSheet(
                "background-color: #0d1117; color: #f2cc60; border: 1px solid #30363d; "
                "border-radius: 4px; padding: 4px 6px; font-size: 10px; font-weight: bold;"
            )

    # ==================== MÁY TRẠNG THÁI CHỌN ĐÁ ====================

    def _line_matches_goal(self, a: dict, target_tier: int, target_side: str, target_aid: int) -> bool:
        if int(a.get("tier", 0)) < target_tier:
            return False
        if target_aid > 0 and int(a.get("id", 0)) != target_aid:
            return False
        if target_side in ("cuong", "nhu") and a.get("side") != target_side:
            return False
        return True

    def _decide_next_action(self, gear_val: str) -> Tuple[str, int, str]:
        """
        Quyết định bước kế tiếp dựa trên trạng thái thật từ 0x5e & 5 quy tắc người dùng chọn.
        Trả về: (action: 'hit' | 'stone' | 'stop', stone_id, reason_text)
        """
        affixes = parse_gear_affixes(gear_val)
        n = len(affixes)
        target_tier = int(self.spn_tier.value())
        min_lines = int(self.spn_lines.value())
        target_side = str(self.cmb_target_side.currentData() or "any")
        target_aid = int(self.cmb_target_affix.currentData() or 0)

        # Kiểm tra đã đạt điều kiện dừng chưa
        hit_cnt = sum(1 for a in affixes if self._line_matches_goal(a, target_tier, target_side, target_aid))
        if hit_cnt >= min_lines:
            return ("hit", 0, f"ĐẠT {hit_cnt} dòng ≥ C{target_tier}")

        # Tình huống 1: 0 dòng (Thường)
        if n == 0:
            sid = int(self.cmb_stone_0.currentData() or 0)
            if sid <= 0:
                return ("stop", 0, "Món đang 0 dòng (Thường) — quy tắc chọn Dừng")
            return ("stone", sid, "0 dòng -> mở dòng đầu")

        # Tình huống 2 & 3 & 4: 1 dòng (Tốt 1 dòng)
        if n == 1:
            a0 = affixes[0]
            # 2a. Sai bên Cương / Nhu -> tránh kẹt Tẩy Luyện bên kia!
            if target_side in ("cuong", "nhu") and a0.get("side") not in (target_side, "unknown"):
                sid = int(self.cmb_stone_1_wrong.currentData() or 0)
                if sid <= 0:
                    side_vn = "Cương" if target_side == "cuong" else "Nhu"
                    return ("stop", 0, f"Còn 1 dòng sai bên (cần {side_vn}) — quy tắc chọn Dừng")
                return ("stone", sid, "1 dòng sai bên -> Reset về Thường")

            # 2b. Đúng bên & ĐÃ ĐẠT dòng 1, nhưng cần ≥ 2 dòng -> ép dòng 2
            if self._line_matches_goal(a0, target_tier, target_side, target_aid) and min_lines >= 2:
                sid = int(self.cmb_stone_1_hit.currentData() or 0)
                if sid <= 0:
                    return ("stop", 0, "Dòng 1 đã đạt mục tiêu — quy tắc '1d đạt → 2d' chọn Dừng")
                return ("stone", sid, "1 dòng đã đạt -> ép dòng 2")

            # 2c. Đúng bên nhưng chưa đạt cấp/dòng -> Tẩy
            sid = int(self.cmb_stone_1_miss.currentData() or 0)
            if sid <= 0:
                return ("stop", 0, "1 dòng chưa đạt — quy tắc chọn Dừng")
            return ("stone", sid, "1 dòng chưa đạt -> tẩy tiếp")

        # Tình huống 5: 2 dòng chưa đủ mục tiêu
        if n == 2:
            sid = int(self.cmb_stone_2_miss.currentData() or 0)
            if sid <= 0:
                return ("stop", 0, "Món đang 2 dòng chưa đạt — quy tắc chọn Dừng")
            return ("stone", sid, "2 dòng chưa đạt -> rút/xử lý")

        # ≥ 3 dòng (Hiếm/Cực phẩm) chưa đạt mục tiêu: dừng an toàn tránh phá đồ Hiếm ngoài ý muốn
        return ("stop", 0, f"Món đã lên {n} dòng (Hiếm) — dừng an toàn để bạn tự kiểm tra")

    # ==================== NHẬN GÓI TIN WEBSOCKET ====================

    def _write_craft_track_log(
        self,
        slot_key: str,
        mode: str,
        roll_no: int,
        gear_key: str,
        before_raw: str,
        after_raw: str,
        stone_id: int,
        hit_target: bool = False,
    ) -> None:
        try:
            logs_dir = Path(self.context.config.base_dir) / "memory" / "logs"
            logs_dir.mkdir(parents=True, exist_ok=True)
            out_file = logs_dir / f"craft_{datetime.now().strftime('%Y%m%d')}.jsonl"
            sl = self._get_slot_by_key(slot_key)
            meta = self._locked_item_meta.get(slot_key) or {}
            affixes = parse_gear_affixes(after_raw)
            tiers = [int(a["tier"]) for a in affixes]
            rec = {
                "ts": datetime.now().isoformat(timespec="milliseconds"),
                "event": "result",
                "slot_key": slot_key,
                "char_name": sl.display_name if sl else slot_key,
                "mode": mode,
                "roll_no": int(roll_no),
                "gear_key": gear_key,
                "gear_item_id": int(meta.get("gear_item_id", 0)),
                "stone_id": int(stone_id),
                "affixes": affixes,
                "tiers": tiers,
                "max_tier": max(tiers) if tiers else 0,
                "hit_target": bool(hit_target),
                "before_raw": before_raw,
                "after_raw": after_raw,
            }
            with open(out_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception as _exc:
            log_suppressed('reforge_helper._write_craft_track_log', _exc)

    def handle_reforge_send(self, slot_key: str, raw_pkt: bytes) -> None:
        """Bắt bất kỳ phát bấm đá chế tác nào của người chơi để khóa đúng (bag_slot, gear_item_id) & tự học mode đá."""
        if not raw_pkt:
            return
        meta = parse_reforge_send_pkt(raw_pkt)
        if meta is None:
            return
        sid = int(meta["stone_id"])
        smode = int(meta["mode"])
        self._learned_stone_modes[sid] = smode
        # Không tự đổi ô đồ đang khóa khi đang chạy Auto
        if not (self._running and slot_key == self._active_slot_key):
            self._locked_item_meta[slot_key] = {
                "bag_slot": int(meta["bag_slot"]),
                "gear_item_id": int(meta["gear_item_id"]),
            }
            if slot_key == self._selected_slot_key():
                self._refresh_locked_label()

    def handle_reforge_ack(self, slot_key: str, ok: bool) -> None:
        if not (self._running and slot_key == self._active_slot_key):
            return
        if ok:
            if self._waiting_result:
                self._got_ack_for_roll = True
            return
        sl = self._get_slot_by_key(slot_key)
        sname = sl.display_name if sl else slot_key
        st_nm = _KNOWN_CRAFT_STONES.get(self._last_dispatched_stone[0], f"#{self._last_dispatched_stone[0]}")
        get_verifier().finish("REFORGE", slot_key, "FAIL", f"Hết {st_nm} / bị từ chối sau {self._rolls_done} viên", slot_name=sname)
        self._stop_running(f"Hết {st_nm} hoặc server từ chối!", color="#f85149")

    def handle_gear_snapshot(self, slot_key: str, gear_map: Dict[str, str]) -> None:
        if not gear_map:
            return
        prev = self._latest_gear.get(slot_key)
        changed_keys: List[str] = []
        if prev is not None:
            for k, v in gear_map.items():
                if prev.get(k) != v:
                    changed_keys.append(k)
        self._latest_gear[slot_key] = dict(gear_map)

        if changed_keys and slot_key in self._locked_item_meta:
            with_lines = [k for k in changed_keys if ".." in gear_map.get(k, "")]
            picked = with_lines[0] if with_lines else changed_keys[0]
            if not self._running or slot_key != self._active_slot_key or not self._target_gear_key.get(slot_key):
                self._target_gear_key[slot_key] = picked

        if slot_key == self._selected_slot_key():
            self._refresh_locked_label()

        if self._running and slot_key == self._active_slot_key and self._waiting_result and self._got_ack_for_roll:
            gkey = self._target_gear_key.get(slot_key, "")
            if not gkey or gkey not in gear_map:
                return
            self._waiting_result = False
            self._got_ack_for_roll = False
            self._consec_5e_timeouts = 0
            self._timeout_timer.stop()
            self._rolls_done += 1

            used_sid = int(self._last_dispatched_stone[0])
            self._session_stone_used[used_sid] = self._session_stone_used.get(used_sid, 0) + 1
            self._refresh_stones_label()

            before_val = (prev or {}).get(gkey, "")
            after_val = gear_map[gkey]
            tiers, desc = parse_gear_line_tiers(after_val, self._affix_names)
            action, next_sid, reason_txt = self._decide_next_action(after_val)

            self._write_craft_track_log(
                slot_key,
                "auto",
                self._rolls_done,
                gkey,
                before_val,
                after_val,
                stone_id=used_sid,
                hit_target=(action == "hit"),
            )

            sl = self._get_slot_by_key(slot_key)
            sname = sl.display_name if sl else slot_key
            st_short = _KNOWN_CRAFT_STONES.get(used_sid, f"#{used_sid}")
            max_stones = int(self.spn_max.value())

            if action == "hit":
                msg = f"🎉 #{self._rolls_done} ({st_short}): {reason_txt} [{desc}] -> DỪNG!"
                self._append_log(msg)
                self.context.log("Tẩy Luyện", f"[{sname}] {msg}")
                get_verifier().finish("REFORGE", slot_key, "PASS", f"Trúng sau {self._rolls_done} viên: {desc}", slot_name=sname)
                try:
                    from modules.boss_radar import play_sfx_profile
                    play_sfx_profile("game_drop_treasure")
                except Exception as _exc:
                    log_suppressed('reforge_helper.handle_gear_snapshot', _exc)
                self.context.show_toast(
                    f"🎉 Chế tác thành công! · {sname}",
                    f"Ô [{gkey}] sau {self._rolls_done} viên:\n{desc}",
                    accent_color="#56d364",
                    timeout_ms=10000,
                )
                self._stop_running(f"🎉 Thành công sau {self._rolls_done} viên!", color="#56d364")
                return

            self._append_log(f"#{self._rolls_done}/{max_stones} [{st_short}] -> {desc}")
            self.lbl_status.setText(f"Đang chạy #{self._rolls_done}/{max_stones} · {desc}")
            self.lbl_status.setStyleSheet("color: #79c0ff; font-size: 10px; font-weight: bold;")

            if action == "stop":
                self._stop_running(reason_txt, color="#f2cc60")
                return

            if self._rolls_done >= max_stones:
                get_verifier().finish("REFORGE", slot_key, "FAIL", f"Chạm giới hạn {max_stones} viên", slot_name=sname)
                self._stop_running(f"Đã dừng — chạm giới hạn {max_stones} viên.", color="#f2cc60")
                return

            base_delay = int(self.spn_delay_ms.value())
            self._next_timer.start(random.randint(base_delay, base_delay + 180))

    # ==================== ĐIỀU KHIỂN CHẠY / DỪNG ====================

    def _toggle_running(self) -> None:
        if self._running:
            self._stop_running("Người dùng bấm dừng", color="#8b949e")
        else:
            self._start_running()

    def _start_running(self) -> None:
        sk = self._selected_slot_key()
        sl = self._get_slot_by_key(sk)
        if sl is None or not sl.is_open:
            self._append_log("⚠ Cửa sổ đã chọn chưa mở game!")
            return
        if sk not in self._locked_item_meta or not self._target_gear_key.get(sk):
            self._append_log("⚠ Hãy bấm tay 1 viên đá lên món đồ trước để khóa ô đồ!")
            return

        gkey = self._target_gear_key[sk]
        cur_val = (self._latest_gear.get(sk) or {}).get(gkey, "")
        action, _sid, reason_txt = self._decide_next_action(cur_val)
        _, cur_desc = parse_gear_line_tiers(cur_val, self._affix_names)
        if action == "hit":
            self._append_log(f"🛑 Ô [{gkey}] ĐÃ ĐẠT mục tiêu ({cur_desc}) — không đập đè!")
            return
        if action == "stop":
            self._append_log(f"⚠ {reason_txt} — hãy chọn đá tương ứng trước khi Bắt đầu!")
            return

        self._running = True
        self._active_slot_key = sk
        self._waiting_result = False
        self._got_ack_for_roll = False
        self._consec_5e_timeouts = 0
        self._rolls_done = 0
        self._session_stone_used.clear()
        self._refresh_stones_label()

        self.btn_toggle.setText("⏹ Dừng Tự Chế Tác")
        self.btn_toggle.setObjectName("DangerBtn")
        self.btn_toggle.style().unpolish(self.btn_toggle)
        self.btn_toggle.style().polish(self.btn_toggle)
        self.lbl_status.setText(f"Bắt đầu chế tác [{gkey}]...")
        self.lbl_status.setStyleSheet("color: #56d364; font-size: 10px; font-weight: bold;")
        self._append_log(
            f"▶ Bắt đầu [{gkey}] (C≥{self.spn_tier.value()}, {self.spn_lines.value()}d, bên={self.cmb_target_side.currentData()}, max={self.spn_max.value()}v)"
        )
        get_verifier().begin("REFORGE", sk, sl.display_name, detail=f"Craft Pro [{gkey}]", timeout_sec=600.0)
        self._send_next_roll()

    def _send_next_roll(self) -> None:
        if not self._running:
            return
        sk = self._active_slot_key
        sl = self._get_slot_by_key(sk)
        meta = self._locked_item_meta.get(sk)
        gkey = self._target_gear_key.get(sk, "")
        if sl is None or not sl.is_open or not meta or not gkey:
            self._stop_running("Cửa sổ đã đóng hoặc mất khóa ô đồ", color="#f85149")
            return

        cur_val = (self._latest_gear.get(sk) or {}).get(gkey, "")
        action, stone_id, reason_txt = self._decide_next_action(cur_val)
        if action == "hit":
            self._stop_running(f"🎉 {reason_txt}", color="#56d364")
            return
        if action != "stone" or stone_id not in STONE_CATALOG:
            self._stop_running(reason_txt, color="#f2cc60")
            return

        mode = self._learned_stone_modes.get(stone_id, STONE_CATALOG[stone_id][1])
        pkt = build_reforge_send_pkt(meta["bag_slot"], meta["gear_item_id"], stone_id, mode)
        self._last_dispatched_stone = (stone_id, mode)
        self._waiting_result = True
        self._got_ack_for_roll = False
        self._timeout_timer.start(4500)
        if not sl.send_ws_bytes(pkt):
            self._waiting_result = False
            self._got_ack_for_roll = False
            self._timeout_timer.stop()
            self._stop_running("Gửi gói WebSocket thất bại!", color="#f85149")

    def _on_roll_timeout(self) -> None:
        if not self._running or not self._waiting_result:
            return
        got_ack = self._got_ack_for_roll
        self._waiting_result = False
        self._got_ack_for_roll = False
        # Chống dừng oan (lỗi 1/135): nếu đã nhận ACK=True nhưng lỡ 1 gói 0x5e -> cho phép bỏ qua 1 nhịp tối đa 1 lần liên tiếp!
        if got_ack and self._consec_5e_timeouts < 1:
            self._consec_5e_timeouts += 1
            self._append_log("⚠ Trễ 1 gói 0x5e sau ACK=True -> tự thử tiếp 1 nhịp...")
            self._next_timer.start(600)
            return
        self._stop_running("Quá 4.5s không nhận kết quả 0x5e từ server (dừng an toàn)", color="#f2cc60")

    def _stop_running(self, reason: str, color: str = "#8b949e") -> None:
        was_running = self._running
        sk = self._active_slot_key
        rolls = self._rolls_done
        self._running = False
        self._waiting_result = False
        self._got_ack_for_roll = False
        self._consec_5e_timeouts = 0
        self._next_timer.stop()
        self._timeout_timer.stop()
        self.btn_toggle.setText("▶ Bắt đầu Tự Chế Tác")
        self.btn_toggle.setObjectName("PrimaryBtn")
        self.btn_toggle.style().unpolish(self.btn_toggle)
        self.btn_toggle.style().polish(self.btn_toggle)
        self.lbl_status.setText(f"Trạng thái: {reason}")
        self.lbl_status.setStyleSheet(f"color: {color}; font-size: 10px; font-weight: bold;")
        if was_running:
            self._append_log(f"⏹ Dừng sau {rolls} viên: {reason}")
            try:
                logs_dir = Path(self.context.config.base_dir) / "memory" / "logs"
                logs_dir.mkdir(parents=True, exist_ok=True)
                out_file = logs_dir / f"craft_{datetime.now().strftime('%Y%m%d')}.jsonl"
                rec = {
                    "ts": datetime.now().isoformat(timespec="milliseconds"),
                    "event": "stop",
                    "slot_key": sk,
                    "rolls_done": int(rolls),
                    "stones_used": {str(k): v for k, v in self._session_stone_used.items()},
                    "reason": str(reason),
                }
                with open(out_file, "a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            except Exception as _exc:
                log_suppressed('reforge_helper._stop_running', _exc)
