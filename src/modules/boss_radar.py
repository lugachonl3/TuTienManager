from diag_logger import log_suppressed
import os
from pathlib import Path
import time
from typing import Any, Dict, List, Tuple

try:
    import winsound
except ImportError:
    winsound = None

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPixmap
try:
    from PySide6.QtMultimedia import QSoundEffect
except Exception:
    QSoundEffect = None
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QStyle,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app_context import AppContext
from boss_catalog import (
    BOSS_CATEGORIES,
    BOSS_ID_TO_INFO,
    BOSS_SUMMON_KINDS,
    KNOWN_BOSS_MAPS,
    MAP_ID_TO_NAME,
    UYEN_BOSS_TYPES,
    format_countdown,
    format_hp_short,
    get_boss_icon_path,
    get_fixed_boss_schedule,
)
from modules.base_module import BaseModule
from packet_decoder import BossRealtimeEvent, LiveBossState

_SOUNDS_DIR = Path(__file__).resolve().parent.parent.parent / "assets" / "sounds"

SOUND_PROFILES: List[Tuple[str, str]] = [
    ("boss_jinja", "🏮 Chuông Đền Tiên Hiệp (Mặc định)"),
    ("boss_belligerent", "🔥 Hồi Chuông Báo Boss (Mạnh)"),
    ("xianxia_flute", "🎋 Sáo Trúc Tiên Hiệp"),
    ("xianxia_guzheng", "🪕 Đàn Tranh Cổ Phong"),
    ("xianxia_guqin", "🎼 Cổ Cầm Thanh Nhã"),
    ("xianxia_sword_bell", "⚔ Kiếm Ngân & Chuông Cổ"),
    ("event_enharpment", "🎵 Đàn Hạc Sự Kiện (Êm)"),
    ("loot_glisten", "✨ Ngọc Bội Trong Trẻo"),
    ("game_drop_treasure", "💎 Rơi Bảo Vật (Game gốc)"),
    ("game_thuong_roar", "🐉 Thần Thú Gầm (Game gốc)"),
    ("game_thuong_recall", "🌀 Triệu Hồi Thượng Giới (Game gốc)"),
    ("game_thuong_roar_seal", "⚡ Phong Ấn Thần Thú (Game gốc)"),
    ("chime_calm", "🔔 Chuông Gió Nhẹ"),
    ("custom_wav", "📁 File .WAV tùy chọn"),
]

_PROFILE_TO_WAV: Dict[str, str] = {
    "boss_jinja": "boss_jinja.wav",
    "boss_belligerent": "boss_belligerent.wav",
    "xianxia_flute": "xianxia_flute.wav",
    "xianxia_guzheng": "xianxia_guzheng.wav",
    "xianxia_guqin": "xianxia_guqin.wav",
    "xianxia_sword_bell": "xianxia_sword_bell.wav",
    "event_enharpment": "event_enharpment.wav",
    "loot_glisten": "loot_glisten.wav",
    "game_drop_treasure": "game_drop_treasure.wav",
    "game_thuong_roar": "game_thuong_roar.wav",
    "game_thuong_recall": "game_thuong_recall.wav",
    "game_thuong_roar_seal": "game_thuong_roar_seal.wav",
    "chime_calm": "chime_calm.wav",
    # Tương thích ngược config cũ
    "boss_siren": "boss_jinja.wav",
    "boss_high": "boss_belligerent.wav",
    "event_chime": "event_enharpment.wav",
    "loot_ding": "loot_glisten.wav",
}


_GLOBAL_SFX_PLAYERS: Dict[str, Any] = {}


def play_sfx_profile(profile: str, volume: float = 0.85) -> None:
    """Phát 1 nhịp hiệu ứng âm thanh Tiên Hiệp (.wav) sạch bằng QSoundEffect dùng chung toàn app (thay QApplication.beep)."""
    wav_file = BossAlarmPlayer._resolve_wav(profile, "")
    if not wav_file:
        return
    if QSoundEffect is not None:
        try:
            sfx = _GLOBAL_SFX_PLAYERS.get(profile)
            if sfx is None:
                sfx = QSoundEffect(QApplication.instance())
                sfx.setSource(QUrl.fromLocalFile(wav_file))
                _GLOBAL_SFX_PLAYERS[profile] = sfx
            if sfx.isPlaying():
                sfx.stop()
            sfx.setLoopCount(1)
            sfx.setVolume(max(0.0, min(1.0, float(volume))))
            sfx.play()
            return
        except Exception as _exc:
            log_suppressed('boss_radar.play_sfx_profile', _exc)
    if winsound is not None:
        try:
            winsound.PlaySound(wav_file, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except Exception as _exc:
            log_suppressed('boss_radar.play_sfx_profile', _exc)


class BossAlarmPlayer:
    """Phát chuông cảnh báo WAV chất lượng cao bằng QSoundEffect (độc lập 100% với mute tab game, không bao giờ rè/chồng tiếng)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        self._parent = parent
        self._sfx = QSoundEffect(parent) if QSoundEffect is not None else None
        self._current_url: str = ""
        self._remaining: int = 0
        self._volume: float = 0.85
        self._repeat_timer = QTimer(parent)
        self._repeat_timer.setInterval(4500)
        self._repeat_timer.timeout.connect(self._on_repeat_tick)

    def set_volume(self, volume: float) -> None:
        self._volume = max(0.0, min(1.0, float(volume)))
        if self._sfx is not None:
            self._sfx.setVolume(self._volume)

    @staticmethod
    def _resolve_wav(profile: str, wav_path: str) -> str:
        if profile == "custom_wav" and wav_path and os.path.isfile(wav_path):
            return wav_path
        fname = _PROFILE_TO_WAV.get(profile, "boss_jinja.wav")
        cand = _SOUNDS_DIR / fname
        if cand.is_file():
            return str(cand)
        fallback = _SOUNDS_DIR / "boss_jinja.wav"
        return str(fallback) if fallback.is_file() else ""

    def _play_once(self, wav_file: str) -> None:
        if not wav_file or not os.path.isfile(wav_file):
            return
        if self._sfx is not None:
            # Cắt sạch lần phát trước (tránh chồng tiếng / rè khi bấm thử liên tục)
            if self._sfx.isPlaying():
                self._sfx.stop()
            url_str = QUrl.fromLocalFile(wav_file).toString()
            if url_str != self._current_url:
                self._sfx.setSource(QUrl.fromLocalFile(wav_file))
                self._current_url = url_str
            self._sfx.setLoopCount(1)
            self._sfx.setVolume(self._volume)
            self._sfx.play()
        elif winsound is not None:
            try:
                winsound.PlaySound(None, winsound.SND_PURGE)
                winsound.PlaySound(
                    wav_file,
                    winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
                )
            except RuntimeError:
                pass

    def _on_repeat_tick(self) -> None:
        if self._remaining <= 0:
            self._repeat_timer.stop()
            return
        self._remaining -= 1
        wav_file = self._active_wav
        if wav_file:
            self._play_once(wav_file)
        if self._remaining <= 0:
            self._repeat_timer.stop()

    def start(
        self,
        cycles: int = 2,
        profile: str = "boss_jinja",
        wav_path: str = "",
        volume: float | None = None,
    ) -> None:
        self.stop()
        if volume is not None:
            self.set_volume(volume)
        wav_file = self._resolve_wav(profile, wav_path)
        self._active_wav = wav_file
        if not wav_file:
            return
        self._play_once(wav_file)
        extra = max(0, int(cycles) - 1)
        if extra > 0:
            self._remaining = extra
            self._repeat_timer.start()

    def stop(self) -> None:
        self._remaining = 0
        self._repeat_timer.stop()
        if self._sfx is not None:
            try:
                if self._sfx.isPlaying():
                    self._sfx.stop()
            except Exception as _exc:
                log_suppressed('boss_radar.stop', _exc)
        elif winsound is not None:
            try:
                winsound.PlaySound(None, winsound.SND_PURGE)
            except RuntimeError:
                pass


class BossAlertDialog(QDialog):
    """Bảng popup báo động nổi bật — hỗ trợ gộp nhiều Boss/Sự kiện xuất hiện cùng lúc."""

    def __init__(
        self,
        title: str,
        body: str,
        alarm: BossAlarmPlayer,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.alarm = alarm
        self._count = 0
        self.setWindowTitle("🔔 CẢNH BÁO — TuTienManager")
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
        self.setMinimumSize(460, 260)
        self.setStyleSheet(
            "QDialog { background-color: #1c1215; border: 2px solid #f85149; }"
            "QLabel { color: #f0f6fc; }"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        self.lbl_header = QLabel("🔥 CẢNH BÁO BOSS")
        self.lbl_header.setStyleSheet("font-size: 15px; font-weight: bold; color: #ff7b72;")

        self.alert_list = QListWidget()
        self.alert_list.setWordWrap(True)
        self.alert_list.setStyleSheet(
            "QListWidget { background-color: #120d0f; color: #f0f6fc; "
            "border: 1px solid #5c2b2e; border-radius: 4px; font-size: 12px; padding: 4px; }"
            "QListWidget::item { padding: 6px; border-bottom: 1px solid #2d1b1e; }"
        )

        btn_row = QHBoxLayout()
        btn_mute = QPushButton("🔇 Tắt chuông")
        btn_mute.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_mute.setStyleSheet(
            "QPushButton { background-color: #da3633; color: white; font-weight: bold; "
            "padding: 6px 14px; border-radius: 4px; }"
        )
        btn_mute.clicked.connect(self.alarm.stop)

        btn_ok = QPushButton("✔ Đã xem")
        btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ok.setStyleSheet(
            "QPushButton { background-color: #238636; color: white; font-weight: bold; "
            "padding: 6px 14px; border-radius: 4px; }"
        )
        btn_ok.clicked.connect(self.accept)

        btn_row.addStretch()
        btn_row.addWidget(btn_mute)
        btn_row.addWidget(btn_ok)

        layout.addWidget(self.lbl_header)
        layout.addWidget(self.alert_list, 1)
        layout.addLayout(btn_row)

        self.append_alert(title, body)

    def append_alert(self, title: str, body: str) -> None:
        """Thêm 1 thông báo mới vào danh sách (không ghi đè làm mất các Boss trước)."""
        self._count += 1
        self.lbl_header.setText(f"🔥 CẢNH BÁO ({self._count} thông báo)")
        item = QListWidgetItem(f"🔔 {title}\n{body}")
        item.setForeground(Qt.GlobalColor.yellow if self._count % 2 == 0 else Qt.GlobalColor.white)
        self.alert_list.insertItem(0, item)

    def closeEvent(self, event) -> None:
        self.alarm.stop()
        super().closeEvent(event)

    def accept(self) -> None:
        self.alarm.stop()
        super().accept()


class BossCardWidget(QFrame):
    """Thẻ Boss gọn chuẩn Sidebar: Icon 32px + Tên + Nút gộp ⚡ K{ch} (không bao giờ cắt lề) + Map + Badge + Thanh HP."""

    teleport_requested = Signal(int, int, str)  # map_id, channel, boss_name

    def __init__(self, state: LiveBossState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state = state
        self._last_badge_color = ""
        self._last_shared_hp: bool | None = None
        self._suggested_rank = 0
        self._defeated = False
        self._orig_pixmap: QPixmap | None = None
        self.setObjectName("BossCard")

        root = QHBoxLayout(self)
        root.setContentsMargins(5, 4, 5, 4)
        root.setSpacing(6)

        # Icon chân dung Boss gọn 32x32
        self.lbl_icon = QLabel()
        self.lbl_icon.setFixedSize(32, 32)
        self.lbl_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_icon.setStyleSheet(
            "background-color: #0d1117; border: 1px solid #30363d; border-radius: 4px; font-size: 16px;"
        )
        icon_path = get_boss_icon_path(state.boss_id)
        if icon_path is not None:
            pix = QPixmap(str(icon_path))
            if not pix.isNull():
                self._orig_pixmap = pix.scaled(
                    28, 28, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
                )
                self.lbl_icon.setPixmap(self._orig_pixmap)
            else:
                self.lbl_icon.setText("💀")
        else:
            self.lbl_icon.setText("💀")

        # Cột thông tin bên phải (co giãn mượt, không tràn ngang)
        info = QVBoxLayout()
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(2)

        row_top = QHBoxLayout()
        row_top.setContentsMargins(0, 0, 0, 0)
        row_top.setSpacing(4)
        self.lbl_name = QLabel(state.boss_name)
        self.lbl_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_name.setStyleSheet("font-weight: bold; color: #ff7b72; font-size: 11px;")

        # Gộp Khu + nút Bay tới thành 1 nút ⚡ K{ch} (hoặc 🧭 K{ch} nếu map cần đi 2 chặng không có Truyền Tống Trận!)
        _two_hop_info = None
        try:
            from knowledge_engine import get_two_hop_route

            _two_hop_info = get_two_hop_route(int(state.map_id))
        except Exception:
            _two_hop_info = None
        _jump_icon = "🧭" if _two_hop_info is not None else "⚡"
        self.btn_jump = QPushButton(f"{_jump_icon} K{state.channel}")
        self.btn_jump.setFixedHeight(18)
        self.btn_jump.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        if _two_hop_info is not None:
            self.btn_jump.setToolTip(
                f"Map không có Truyền Tống Trận — bấm để tự đi 2 chặng:\n"
                f"Tele tới {_two_hop_info['via_map_name']} K{state.channel} rồi tự chạy KPM2 xuyên cổng vào!"
            )
        else:
            self.btn_jump.setToolTip("Bấm để bay thẳng tới đúng Map & Khu của Boss này")
        self.btn_jump.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_jump.setStyleSheet(
            "QPushButton { background-color: #1f6feb; color: white; border: none; "
            "border-radius: 3px; padding: 0 6px; font-size: 10px; font-weight: bold; }"
            "QPushButton:hover { background-color: #388bfd; }"
        )
        self.btn_jump.clicked.connect(
            lambda: self.teleport_requested.emit(self._state.map_id, self._state.channel, self._state.boss_name)
        )

        row_top.addWidget(self.lbl_name, 1)
        row_top.addWidget(self.btn_jump, 0)

        row_mid = QHBoxLayout()
        row_mid.setContentsMargins(0, 0, 0, 0)
        row_mid.setSpacing(4)
        self.lbl_map = QLabel()
        self.lbl_map.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.lbl_map.setStyleSheet("color: #c9d1d9; font-size: 10px;")

        self.lbl_quota = QLabel("🎁 3/3")
        self.lbl_quota.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.lbl_quota.setToolTip("Số lượt nhận thưởng đầy đủ còn lại hôm nay của nhân vật đang xem")
        self.lbl_quota.setStyleSheet(
            "background-color: #162b20; color: #7ee787; border: 1px solid #238636; "
            "border-radius: 3px; padding: 0px 4px; font-size: 9px; font-weight: bold;"
        )

        self.lbl_badge = QLabel(state.badge_label)
        self.lbl_badge.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.lbl_badge.setStyleSheet(
            f"background-color: {state.badge_color}; color: white; font-weight: bold; "
            "border-radius: 3px; padding: 0px 4px; font-size: 9px;"
        )
        row_mid.addWidget(self.lbl_map, 1)
        row_mid.addWidget(self.lbl_quota, 0)
        row_mid.addWidget(self.lbl_badge, 0)

        self.hp_bar = QProgressBar()
        self.hp_bar.setRange(0, 1000)
        self.hp_bar.setFixedHeight(12)
        self.hp_bar.setTextVisible(True)
        self.hp_bar.setStyleSheet(
            "QProgressBar { background-color: #0d1117; border: 1px solid #30363d; border-radius: 3px; "
            "color: white; font-size: 9px; text-align: center; font-weight: bold; }"
            "QProgressBar::chunk { background-color: #da3633; border-radius: 2px; }"
        )

        info.addLayout(row_top)
        info.addLayout(row_mid)
        info.addWidget(self.hp_bar)

        root.addWidget(self.lbl_icon)
        root.addLayout(info, 1)

        self.update_state(state)

    def _apply_card_style(self) -> None:
        if self._defeated:
            self.setStyleSheet(
                "#BossCard { background-color: #13171d; border: 1px solid #30363d; "
                "border-left: 3px solid #6e7681; border-radius: 4px; }"
            )
            self.lbl_name.setStyleSheet("font-weight: bold; color: #8b949e; font-size: 11px;")
            self.lbl_map.setStyleSheet("color: #6e7681; font-size: 10px;")
            self.lbl_icon.setStyleSheet(
                "background-color: #0d1117; border: 1px solid #484f58; border-radius: 4px; color: #6e7681; font-size: 16px;"
            )
            if self._orig_pixmap is not None:
                gray_img = self._orig_pixmap.toImage().convertToFormat(QImage.Format.Format_Grayscale8)
                self.lbl_icon.setPixmap(QPixmap.fromImage(gray_img))
            self.lbl_badge.setStyleSheet(
                "background-color: #30363d; color: #8b949e; font-weight: bold; "
                "border-radius: 3px; padding: 0px 4px; font-size: 9px;"
            )
            self.btn_jump.setEnabled(False)
            self.btn_jump.setText("💀 Đã hạ")
            self.btn_jump.setStyleSheet(
                "QPushButton { background-color: #21262d; color: #8b949e; border: 1px solid #30363d; "
                "border-radius: 3px; padding: 0 6px; font-size: 10px; font-weight: bold; }"
            )
            self.hp_bar.setValue(0)
            self.hp_bar.setFormat("💀 0.0% · ĐÃ BỊ HẠ")
            self.hp_bar.setStyleSheet(
                "QProgressBar { background-color: #0d1117; border: 1px solid #30363d; border-radius: 3px; "
                "color: #8b949e; font-size: 9px; text-align: center; font-weight: bold; }"
                "QProgressBar::chunk { background-color: #484f58; border-radius: 2px; }"
            )
            return
        if self._orig_pixmap is not None:
            self.lbl_icon.setPixmap(self._orig_pixmap)
        self.lbl_icon.setStyleSheet(
            "background-color: #0d1117; border: 1px solid #30363d; border-radius: 4px; font-size: 16px;"
        )
        self.lbl_map.setStyleSheet("color: #c9d1d9; font-size: 10px;")
        self.btn_jump.setEnabled(True)
        bar_chunk = "#2f81f7" if self._state.shared_hp else "#da3633"
        self.hp_bar.setStyleSheet(
            "QProgressBar { background-color: #0d1117; border: 1px solid #30363d; border-radius: 3px; "
            "color: white; font-size: 9px; text-align: center; font-weight: bold; }"
            f"QProgressBar::chunk {{ background-color: {bar_chunk}; border-radius: 2px; }}"
        )
        if self._suggested_rank > 0:
            self.setStyleSheet(
                "#BossCard { background-color: #241c0a; border: 2px solid #f2cc60; "
                "border-left: 5px solid #f0b90b; border-radius: 5px; }"
            )
            self.lbl_name.setStyleSheet("font-weight: bold; color: #f2cc60; font-size: 11px;")
            self.btn_jump.setStyleSheet(
                "QPushButton { background-color: #d29922; color: #0d1117; border: none; "
                "border-radius: 3px; padding: 0 6px; font-size: 10px; font-weight: bold; }"
                "QPushButton:hover { background-color: #f2cc60; }"
            )
        else:
            bc = self._state.badge_color
            self.setStyleSheet(
                f"#BossCard {{ background-color: #161b22; border: 1px solid #30363d; "
                f"border-left: 3px solid {bc}; border-radius: 4px; }}"
            )
            self.lbl_name.setStyleSheet("font-weight: bold; color: #ff7b72; font-size: 11px;")
            self.btn_jump.setStyleSheet(
                "QPushButton { background-color: #1f6feb; color: white; border: none; "
                "border-radius: 3px; padding: 0 6px; font-size: 10px; font-weight: bold; }"
                "QPushButton:hover { background-color: #388bfd; }"
            )

    def set_defeated(self, defeated: bool = True) -> None:
        val = bool(defeated)
        if val == self._defeated:
            return
        self._defeated = val
        if val:
            self._suggested_rank = 0
        self._apply_card_style()

    def set_suggested(self, rank: int) -> None:
        if self._defeated:
            return
        r = max(0, int(rank))
        if r == self._suggested_rank:
            return
        self._suggested_rank = r
        self._apply_card_style()
        self.update_state(self._state)

    def update_state(self, state: LiveBossState) -> None:
        self._state = state
        if state.badge_color != self._last_badge_color:
            self._last_badge_color = state.badge_color
            self._apply_card_style()
            self.lbl_badge.setStyleSheet(
                f"background-color: {state.badge_color}; color: white; font-weight: bold; "
                "border-radius: 3px; padding: 0px 4px; font-size: 9px;"
            )
        status_tag = " ⚔" if state.in_combat else (" 🟢Trống" if state.hp_pct >= 99.9 else "")
        prefix_nm = f"⭐#{self._suggested_rank} " if self._suggested_rank > 0 else ""
        self.lbl_name.setText(f"{prefix_nm}{state.boss_name}")
        self.lbl_badge.setText(state.badge_label)
        chs = state.channels or ([state.channel] if state.channel > 0 else [])
        if len(chs) > 1:
            ch_txt = f"⚡ K{chs[0]}+{len(chs) - 1}"
            self.btn_jump.setToolTip(f"Các Khu đang có Boss: {', '.join(str(c) for c in chs)}\nBấm để bay thẳng tới Khu {chs[0]} (không dính debuff 60s)")
        elif len(chs) == 1:
            is_vip_ch = 31 <= int(chs[0]) <= 40
            ch_txt = f"👑 K{chs[0]}" if is_vip_ch else f"⚡ K{chs[0]}"
            vip_note = " (Khu Ưu Tiên VIP ≥1000 Tiên Thạch)" if is_vip_ch else ""
            self.btn_jump.setToolTip(f"Bấm để bay thẳng tới {state.map_name} · Khu {chs[0]}{vip_note} (không dính debuff 60s)")
        else:
            ch_txt = "⚡ Bay"
        self.btn_jump.setText(ch_txt)
        self.lbl_map.setText(f"📍 {state.map_name} ({state.x},{state.y}){status_tag}")
        if not self._defeated:
            if state.shared_hp != self._last_shared_hp:
                self._last_shared_hp = state.shared_hp
                bar_chunk = "#2f81f7" if state.shared_hp else "#da3633"
                self.hp_bar.setStyleSheet(
                    "QProgressBar { background-color: #0d1117; border: 1px solid #30363d; border-radius: 3px; "
                    "color: white; font-size: 9px; text-align: center; font-weight: bold; }"
                    f"QProgressBar::chunk {{ background-color: {bar_chunk}; border-radius: 2px; }}"
                )
            self.hp_bar.setValue(int(round(state.hp_pct * 10)))
            if state.shared_hp:
                if state.hp_pct >= 99.9:
                    self.hp_bar.setFormat("Sống · 100% (mọi khu)")
                else:
                    self.hp_bar.setFormat(f"Sống · Thấp nhất map: {state.hp_pct:.1f}%")
            else:
                self.hp_bar.setFormat(
                    f"{state.hp_pct:.1f}% · {format_hp_short(state.hp)}/{format_hp_short(state.max_hp)}"
                )

    def set_daily_kills(self, kills_today: int) -> None:
        if self._state.boss_id <= 0:
            self.lbl_quota.hide()
            return
        rem = max(0, 3 - max(0, int(kills_today)))
        self.lbl_quota.show()
        self.lbl_quota.setText(f"🎁 {rem}/3")
        if rem > 0:
            self.lbl_quota.setStyleSheet(
                "background-color: #162b20; color: #7ee787; border: 1px solid #238636; "
                "border-radius: 3px; padding: 0px 4px; font-size: 9px; font-weight: bold;"
            )
        else:
            self.lbl_quota.setStyleSheet(
                "background-color: #1c2128; color: #6e7681; border: 1px solid #30363d; "
                "border-radius: 3px; padding: 0px 4px; font-size: 9px; font-weight: bold;"
            )


class BossRadarModule(BaseModule):
    """Module Boss Radar & Báo động trực quan (Lịch cố định + Realtime Map/Chat kèm số Khu)."""

    module_id = "boss_radar"
    title = "🔥 Boss"

    next_boss_badge_changed = Signal(str)
    boss_alert_triggered = Signal()  # Phát khi Boss sắp ra / vừa xuất hiện để nhấp nháy ô đếm giờ trên Toolbar
    teleport_boss_requested = Signal(int, int, str)  # map_id, channel, boss_name
    sticker_tag_requested = Signal(str, str)  # (tag_key, detail) cho dải Sticker Tag trên đầu LogPanel

    def __init__(self, context: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(context, parent)
        self.alarm = BossAlarmPlayer(self)
        self._triggered_keys: Dict[str, float] = {}
        self._realtime_events: Dict[str, BossRealtimeEvent] = {}
        self._live_cards: Dict[str, BossCardWidget] = {}
        self._live_states: Dict[str, LiveBossState] = {}
        self._active_boss_kills: Dict[int, int] = {}
        self._last_0x58_ui_ts: float = 0.0

        self.cfg: Dict[str, Any] = self.context.get_module_config(
            self.module_id,
            {
                "sound_enabled": True,
                "sound_profile": "boss_jinja",
                "sound_volume": 85,
                "sound_wav": "",
                "popup_enabled": True,
                "win_notify_enabled": True,
                "warn_minutes": [10, 5, 2, 0],
                "enabled_categories": [c[0] for c in BOSS_CATEGORIES],
                "all_maps": True,
                "enabled_maps": list(KNOWN_BOSS_MAPS),
                "blacklisted_bosses": [],
            },
        )
        # Quy đổi profile cũ sang gói âm thanh WAV mới nếu người dùng nâng cấp từ bản cũ
        _legacy_map = {
            "boss_siren": "boss_jinja",
            "boss_high": "boss_belligerent",
            "event_chime": "event_enharpment",
            "loot_ding": "loot_glisten",
        }
        if self.cfg.get("sound_profile") in _legacy_map:
            self.cfg["sound_profile"] = _legacy_map[self.cfg["sound_profile"]]
        self.alarm.set_volume(float(self.cfg.get("sound_volume", 85)) / 100.0)
        self._tray: QSystemTrayIcon | None = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            app = QApplication.instance()
            icon = app.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxWarning) if app else None
            self._tray = QSystemTrayIcon(self)
            if icon is not None:
                self._tray.setIcon(icon)
            self._tray.setToolTip("TuTienManager — Cảnh báo Boss")
            self._tray.messageClicked.connect(self._bring_main_window_front)
            self._tray.show()

        self._cat_checks: Dict[str, QCheckBox] = {}
        self._map_checks: Dict[str, QCheckBox] = {}
        self._warn_checks: Dict[int, QCheckBox] = {}
        self._all_char_boss_kills: Dict[str, Tuple[str, Dict[int, int]]] = {}  # slot_key -> (char_name, {boss_id: kills})
        self._quota_updating_combo = False
        self._suggested_keys: List[str] = []  # Top 3 Boss gợi ý ghim trên đầu sau khi hạ Boss
        self._suggest_ctx: Tuple[int, int] = (-1, 0)  # (cur_map_id, cur_ch)
        self._suggest_origin_mc: Tuple[int, int] = (-1, 0)
        self._suggest_lock_until: float = 0.0
        self._exact_ch_hp: Dict[Tuple[int, int, int], Tuple[int, int, float]] = {}  # (boss_id, map_id, ch) -> (hp, max_hp, expire_ts)
        self._dying_cards: Dict[str, float] = {}  # key -> expire_ts (giữ thẻ xám 0% HP trong 3 giây trước khi xóa)

        self._build_ui()

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick_schedule)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(4)

        # Thanh nút báo động nhanh
        top_bar = QHBoxLayout()
        top_bar.setSpacing(4)
        btn_test = QPushButton("🔊 Thử")
        btn_test.setToolTip("Phát thử chuông báo động Boss")
        btn_test.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_test.clicked.connect(self._test_alarm)

        btn_stop = QPushButton("🔇 Tắt chuông")
        btn_stop.setObjectName("DangerBtn")
        btn_stop.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_stop.clicked.connect(self.alarm.stop)

        top_bar.addWidget(btn_test)
        top_bar.addWidget(btn_stop)
        root.addLayout(top_bar)

        self.sub_tabs = QTabWidget()
        self.sub_tabs.setStyleSheet(
            "QTabBar::tab { padding: 3px 6px; font-size: 11px; }"
        )

        # Tab 1: Boss Realtime (Hiển thị toàn bộ máu Boss đang sống ở mọi Khu trên toàn thế giới từ 0x58)
        rt_page = QWidget()
        rt_lay = QVBoxLayout(rt_page)
        rt_lay.setContentsMargins(2, 4, 2, 2)
        rt_lay.setSpacing(4)

        self.lbl_live_hdr = QLabel("🔴 Boss toàn thế giới (0) · ưu tiên cấp cao mất máu")
        self.lbl_live_hdr.setStyleSheet("color: #ff7b72; font-weight: bold; font-size: 10px;")
        rt_lay.addWidget(self.lbl_live_hdr)

        # Thanh thông báo Gợi ý Top 3 Boss (chỉ hiện sau khi hạ Boss cho đến khi chạm Boss kế tiếp)
        self.suggest_banner = QFrame()
        self.suggest_banner.setStyleSheet(
            "QFrame { background-color: #2c2210; border: 1px solid #f2cc60; border-radius: 4px; }"
        )
        sb_lay = QHBoxLayout(self.suggest_banner)
        sb_lay.setContentsMargins(6, 3, 4, 3)
        sb_lay.setSpacing(4)
        self.lbl_suggest = QLabel("⭐ Gợi ý Top 3 Boss tiếp theo (bấm ⚡ bay thẳng)")
        self.lbl_suggest.setStyleSheet("color: #f2cc60; font-weight: bold; font-size: 10px; border: none;")
        btn_clr_sug = QPushButton("✕")
        btn_clr_sug.setFixedSize(18, 18)
        btn_clr_sug.setToolTip("Bỏ ghim gợi ý, trả về bảng Real-Time bình thường")
        btn_clr_sug.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clr_sug.setStyleSheet(
            "QPushButton { background: transparent; color: #f2cc60; border: none; font-weight: bold; font-size: 11px; }"
            "QPushButton:hover { color: #ffffff; }"
        )
        btn_clr_sug.clicked.connect(lambda: self.clear_post_kill_suggestions(force=True))
        sb_lay.addWidget(self.lbl_suggest, 1)
        sb_lay.addWidget(btn_clr_sug, 0)
        self.suggest_banner.hide()
        rt_lay.addWidget(self.suggest_banner)

        live_scroll = QScrollArea()
        live_scroll.setWidgetResizable(True)
        live_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        live_scroll.setFrameShape(QFrame.Shape.NoFrame)
        live_inner = QWidget()
        self.live_cards_layout = QVBoxLayout(live_inner)
        self.live_cards_layout.setContentsMargins(0, 0, 4, 0)
        self.live_cards_layout.setSpacing(4)
        self.live_cards_layout.addStretch()
        live_scroll.setWidget(live_inner)
        rt_lay.addWidget(live_scroll, 1)

        btn_clear_rt = QPushButton("🗑 Xóa danh sách")
        btn_clear_rt.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear_rt.clicked.connect(self._clear_realtime)
        rt_lay.addWidget(btn_clear_rt)
        self.sub_tabs.addTab(rt_page, "🔴 Realtime")

        # Tab 2: Số lượt nhận thưởng còn lại của TẤT CẢ Boss theo từng nhân vật (thay tab Lịch; lịch vẫn chạy nền cho báo động)
        quota_page = QWidget()
        q_lay = QVBoxLayout(quota_page)
        q_lay.setContentsMargins(4, 4, 4, 4)
        q_lay.setSpacing(4)

        q_top = QHBoxLayout()
        q_top.setSpacing(4)
        self.cmb_quota_char = QComboBox()
        self.cmb_quota_char.setToolTip("Chọn nhân vật để xem số lượt nhận thưởng Boss còn lại hôm nay (reset 00:00)")
        self.cmb_quota_char.setStyleSheet("font-size: 11px;")
        self.cmb_quota_char.currentIndexChanged.connect(self._render_boss_quota_table)
        self.cmb_quota_filter = QComboBox()
        self.cmb_quota_filter.addItem("Tất cả", "all")
        self.cmb_quota_filter.addItem("Còn lượt", "avail")
        self.cmb_quota_filter.addItem("Đã đánh", "used")
        self.cmb_quota_filter.addItem("Hết lượt", "done")
        self.cmb_quota_filter.setToolTip("Lọc Boss theo trạng thái lượt hôm nay: Tất cả / Còn lượt / Đã đánh / Hết lượt")
        self.cmb_quota_filter.setStyleSheet("font-size: 10px;")
        self.cmb_quota_filter.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_quota_filter.setMinimumWidth(94)
        self.cmb_quota_filter.currentIndexChanged.connect(self._render_boss_quota_table)
        q_top.addWidget(self.cmb_quota_char, 1)
        q_top.addWidget(self.cmb_quota_filter)
        q_lay.addLayout(q_top)

        q_search_row = QHBoxLayout()
        q_search_row.setSpacing(4)
        self.ed_quota_search = QLineEdit()
        self.ed_quota_search.setPlaceholderText("🔍 Tìm Boss / map...")
        self.ed_quota_search.setStyleSheet("font-size: 10px; padding: 2px 5px;")
        self.ed_quota_search.textChanged.connect(self._render_boss_quota_table)
        btn_hide_boss = QPushButton("🙈 Ẩn")
        btn_hide_boss.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_hide_boss.setToolTip("Ẩn hoặc hiện lại Boss đang chọn khỏi danh sách Boss (Lượt Boss & Real-Time)")
        btn_hide_boss.setStyleSheet("font-size: 10px; padding: 2px 6px;")
        btn_hide_boss.clicked.connect(self._toggle_hide_selected_boss)
        self.chk_quota_show_hidden = QCheckBox("Ẩn")
        self.chk_quota_show_hidden.setToolTip("Tick để xem các Boss đã ẩn (bấm 🙈 Ẩn hoặc chuột phải để hiện lại)")
        self.chk_quota_show_hidden.setStyleSheet("font-size: 10px; color: #8b949e;")
        self.chk_quota_show_hidden.toggled.connect(self._render_boss_quota_table)
        q_search_row.addWidget(self.ed_quota_search, 1)
        q_search_row.addWidget(btn_hide_boss)
        q_search_row.addWidget(self.chk_quota_show_hidden)
        q_lay.addLayout(q_search_row)

        self.lbl_quota_summary = QLabel("Chờ dữ liệu lượt Boss từ nhân vật...")
        self.lbl_quota_summary.setStyleSheet("color: #8b949e; font-size: 10px;")
        q_lay.addWidget(self.lbl_quota_summary)

        self.quota_table = QTableWidget(0, 3)
        self.quota_table.setHorizontalHeaderLabels(["Boss", "Cấp", "Còn"])
        self.quota_table.verticalHeader().setVisible(False)
        self.quota_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.quota_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.quota_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.quota_table.setAlternatingRowColors(True)
        self.quota_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.quota_table.customContextMenuRequested.connect(self._on_quota_context_menu)
        self.quota_table.setStyleSheet(
            "QTableWidget { background-color: #0d1117; alternate-background-color: #12171f; "
            "border: 1px solid #2b323c; font-size: 10px; gridline-color: #21262d; }"
            "QHeaderView::section { background-color: #161b22; color: #8b949e; font-size: 10px; "
            "font-weight: bold; border: none; padding: 3px; }"
        )
        qh = self.quota_table.horizontalHeader()
        qh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        qh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        qh.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.quota_table.setColumnWidth(1, 56)
        self.quota_table.setColumnWidth(2, 38)
        q_lay.addWidget(self.quota_table, 1)

        self.sub_tabs.addTab(quota_page, "🎁 Lượt Boss")

        # Tab 3: Lọc Boss / Map & Chuông
        filter_scroll = QScrollArea()
        filter_scroll.setWidgetResizable(True)
        filter_scroll.setFrameShape(QFrame.Shape.NoFrame)
        filter_inner = QWidget()
        f_lay = QVBoxLayout(filter_inner)
        f_lay.setContentsMargins(6, 6, 6, 6)
        f_lay.setSpacing(5)

        self.chk_sound = QCheckBox("Bật chuông báo Boss")
        self.chk_sound.setChecked(self.cfg.get("sound_enabled", True))
        self.chk_sound.toggled.connect(self._save_filters)

        snd_row = QHBoxLayout()
        self.cmb_sound = QComboBox()
        self.cmb_sound.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_sound.setMinimumContentsLength(6)
        self.cmb_sound.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        for sid, slabel in SOUND_PROFILES:
            self.cmb_sound.addItem(slabel, sid)
        s_idx = self.cmb_sound.findData(self.cfg.get("sound_profile", "boss_jinja"))
        if s_idx >= 0:
            self.cmb_sound.setCurrentIndex(s_idx)
        self.cmb_sound.currentIndexChanged.connect(self._on_sound_profile_changed)

        btn_pick_wav = QPushButton("📁")
        btn_pick_wav.setFixedWidth(28)
        btn_pick_wav.setToolTip("Chọn file .WAV riêng cho báo động Boss")
        btn_pick_wav.clicked.connect(self._pick_wav)

        snd_row.addWidget(self.cmb_sound, 1)
        snd_row.addWidget(btn_pick_wav)

        vol_row = QHBoxLayout()
        vol_row.setSpacing(6)
        vol_val = int(self.cfg.get("sound_volume", 85))
        self.lbl_vol = QLabel(f"🔊 Chuông: {vol_val}%")
        self.lbl_vol.setStyleSheet("color: #c9d1d9; font-size: 11px;")
        self.sld_volume = QSlider(Qt.Orientation.Horizontal)
        self.sld_volume.setRange(0, 100)
        self.sld_volume.setValue(vol_val)
        self.sld_volume.setToolTip("Chỉnh âm lượng chuông Boss độc lập hoàn toàn với tiếng game các tab")
        self.sld_volume.valueChanged.connect(self._on_volume_changed)
        vol_row.addWidget(self.lbl_vol)
        vol_row.addWidget(self.sld_volume, 1)

        self.chk_popup = QCheckBox("Hiện thông báo Toast")
        self.chk_popup.setToolTip("Hiện thông báo Toast góc trên trái màn hình")
        self.chk_popup.setChecked(self.cfg.get("popup_enabled", True))
        self.chk_popup.toggled.connect(self._save_filters)

        self.chk_win_notify = QCheckBox("🔔 Thông báo Windows")
        self.chk_win_notify.setChecked(self.cfg.get("win_notify_enabled", True))
        self.chk_win_notify.setStyleSheet("color: #f2cc60; font-weight: bold;")
        self.chk_win_notify.setToolTip("Hiển thị thông báo Windows góc dưới phải + phát âm thanh kể cả khi thu nhỏ tool hoặc đang ở ứng dụng khác")
        self.chk_win_notify.toggled.connect(self._save_filters)

        self.chk_hide_vip = QCheckBox("👑 Ẩn Khu VIP (31–40)")
        self.chk_hide_vip.setChecked(bool(self.cfg.get("hide_vip_channels", True)))
        self.chk_hide_vip.setStyleSheet("color: #f2cc60; font-weight: bold;")
        self.chk_hide_vip.setToolTip(
            "Ẩn toàn bộ Boss ở Khu Ưu Tiên (Khu 31–40, yêu cầu Mốc Nạp 1.000 Tiên Thạch) khỏi danh sách Real-Time và Top 3 Gợi ý."
        )
        self.chk_hide_vip.toggled.connect(self._save_filters)

        f_lay.addWidget(self.chk_sound)
        f_lay.addLayout(snd_row)
        f_lay.addLayout(vol_row)
        f_lay.addWidget(self.chk_popup)
        f_lay.addWidget(self.chk_win_notify)
        f_lay.addWidget(self.chk_hide_vip)

        lbl_m = QLabel("Mốc báo trước (lịch cố định):")
        lbl_m.setWordWrap(True)
        lbl_m.setStyleSheet("color: #9ecbff; font-weight: bold; margin-top: 4px;")
        f_lay.addWidget(lbl_m)
        warn_row = QHBoxLayout()
        warn_row.setSpacing(4)
        saved_warns = set(self.cfg.get("warn_minutes", [10, 5, 2, 0]))
        for mins, txt in ((10, "10p"), (5, "5p"), (2, "2p"), (0, "Ra")):
            cb = QCheckBox(txt)
            if mins == 0:
                cb.setToolTip("Báo ngay lúc Boss xuất hiện")
            cb.setChecked(mins in saved_warns)
            cb.toggled.connect(self._save_filters)
            self._warn_checks[mins] = cb
            warn_row.addWidget(cb)
        f_lay.addLayout(warn_row)

        lbl_bl = QLabel("🚫 Danh sách đen Boss:")
        lbl_bl.setWordWrap(True)
        lbl_bl.setStyleSheet("color: #ff7b72; font-weight: bold; margin-top: 4px;")
        f_lay.addWidget(lbl_bl)

        bl_row = QHBoxLayout()
        bl_row.setSpacing(4)
        self.ed_blacklist = QLineEdit()
        self.ed_blacklist.setPlaceholderText("Nhập tên Boss cần chặn...")
        self.ed_blacklist.returnPressed.connect(self._add_blacklist_boss)
        btn_add_bl = QPushButton("+ Chặn")
        btn_add_bl.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add_bl.clicked.connect(self._add_blacklist_boss)
        bl_row.addWidget(self.ed_blacklist, 1)
        bl_row.addWidget(btn_add_bl)
        f_lay.addLayout(bl_row)

        self.blacklist_widget = QListWidget()
        self.blacklist_widget.setMaximumHeight(78)
        self.blacklist_widget.setStyleSheet(
            "QListWidget { background-color: #0d1117; border: 1px solid #30363d; font-size: 11px; }"
        )
        f_lay.addWidget(self.blacklist_widget)

        btn_del_bl = QPushButton("🗑 Gỡ Boss đã chọn")
        btn_del_bl.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del_bl.clicked.connect(self._remove_blacklist_boss)
        f_lay.addWidget(btn_del_bl)
        self._render_blacklist()

        lbl_c = QLabel("Chọn loại Boss theo dõi:")
        lbl_c.setWordWrap(True)
        lbl_c.setStyleSheet("color: #9ecbff; font-weight: bold; margin-top: 4px;")
        f_lay.addWidget(lbl_c)
        saved_cats = set(self.cfg.get("enabled_categories", []))
        _short_cat_names = {
            "world_boss": "Boss Thế Giới",
            "echo_boss": "Hư Ảnh / Tái Hiện",
            "yeu_vuong": "Boss Sự Kiện",
            "roaming_dragon": "Boss Lang Thang",
            "map_boss": "Boss Bản Đồ",
            "other_boss": "Boss Ma Vực / Khác",
        }
        for cat_id, cat_label in BOSS_CATEGORIES:
            short_lbl = _short_cat_names.get(cat_id, cat_label.split("(")[0].strip()[:22])
            cb = QCheckBox(short_lbl)
            cb.setToolTip(cat_label)
            cb.setChecked(cat_id in saved_cats)
            cb.toggled.connect(self._save_filters)
            self._cat_checks[cat_id] = cb
            f_lay.addWidget(cb)

        lbl_map = QLabel("Lọc theo Bản đồ (Realtime):")
        lbl_map.setWordWrap(True)
        lbl_map.setStyleSheet("color: #9ecbff; font-weight: bold; margin-top: 4px;")
        f_lay.addWidget(lbl_map)

        self.chk_all_maps = QCheckBox("Theo dõi mọi bản đồ")
        self.chk_all_maps.setChecked(self.cfg.get("all_maps", True))
        self.chk_all_maps.toggled.connect(self._save_filters)
        f_lay.addWidget(self.chk_all_maps)

        saved_maps = set(self.cfg.get("enabled_maps", []))
        for m_name in KNOWN_BOSS_MAPS:
            cb = QCheckBox(m_name)
            cb.setChecked(m_name in saved_maps)
            cb.toggled.connect(self._save_filters)
            self._map_checks[m_name] = cb
            f_lay.addWidget(cb)

        f_lay.addStretch()
        filter_scroll.setWidget(filter_inner)
        self.sub_tabs.addTab(filter_scroll, "⚙ Cài đặt & Lọc")

        root.addWidget(self.sub_tabs, 1)

    def _clear_realtime(self) -> None:
        self._realtime_events.clear()
        self._live_states.clear()
        for card in self._live_cards.values():
            self.live_cards_layout.removeWidget(card)
            card.deleteLater()
        self._live_cards.clear()
        self.lbl_live_hdr.setText("🔴 Boss đang sống toàn bản đồ (0) · ưu tiên sắp chết:")

    def update_exact_boss_hp(self, boss_id: int, map_id: int, channel: int, hp: int, max_hp: int) -> None:
        """Hòa trộn máu THẬT từng Khu từ RECV 0x49 của bất kỳ acc nào đang đứng đúng (map_id, channel) (TTL 15s)."""
        bid, mid, ch = int(boss_id), int(map_id), int(channel)
        hp_i, mhp_i = int(hp), int(max_hp)
        if bid <= 0 or mid <= 0 or ch <= 0 or mhp_i < 1000 or not (0 < hp_i <= mhp_i):
            return
        now = time.monotonic()
        self._exact_ch_hp[(bid, mid, ch)] = (hp_i, mhp_i, now + 15.0)
        key = f"{bid}:{mid}:{ch}"
        st = self._live_states.get(key)
        card = self._live_cards.get(key)
        if st is not None and card is not None and key not in self._dying_cards:
            st.hp = hp_i
            st.max_hp = mhp_i
            st.hp_pct = min(100.0, max(0.0, hp_i * 100.0 / float(mhp_i)))
            st.shared_hp = False
            card.update_state(st)

    def update_live_bosses_0x58(self, bosses: List[LiveBossState]) -> None:
        """Cập nhật danh sách thẻ Boss từ gói 0x58 (throttle 1.5s để tránh nhiều tab vẽ trùng lên nhau)."""
        now = time.monotonic()
        if self._live_cards and (now - self._last_0x58_ui_ts) < 1.5:
            return
        self._last_0x58_ui_ts = now
        # Dọn cache máu thật 0x49 đã quá hạn 15s
        if self._exact_ch_hp:
            self._exact_ch_hp = {k: v for k, v in self._exact_ch_hp.items() if now < v[2]}
        hidden_ids = self._get_hidden_boss_ids()
        hide_vip = bool(self.cfg.get("hide_vip_channels", True))
        bosses = [
            b
            for b in bosses
            if int(b.boss_id) not in hidden_ids and not (hide_vip and 31 <= int(b.channel) <= 40)
        ]
        for b in bosses:
            ex = self._exact_ch_hp.get((int(b.boss_id), int(b.map_id), int(b.channel)))
            if ex is not None:
                b.hp = ex[0]
                b.max_hp = ex[1]
                b.hp_pct = min(100.0, max(0.0, ex[0] * 100.0 / float(max(1, ex[1]))))
                b.shared_hp = False
        incoming_keys = {b.key for b in bosses}

        # Boss vừa biến mất khỏi 0x58 -> giữ thẻ xám + 0% HP trong 3 giây rồi mới xóa để người chơi dễ nhận biết!
        for old_key in list(self._live_cards.keys()):
            if old_key not in incoming_keys:
                if old_key not in self._dying_cards:
                    self._dying_cards[old_key] = now + 3.0
                    st_old = self._live_states.get(old_key)
                    if st_old is not None:
                        st_old.hp = 0
                        st_old.hp_pct = 0.0
                        st_old.in_combat = False
                    self._live_cards[old_key].set_defeated(True)
                    QTimer.singleShot(3000, lambda k=old_key: self._remove_dying_card(k))
            else:
                if old_key in self._dying_cards:
                    self._dying_cards.pop(old_key, None)
                    self._live_cards[old_key].set_defeated(False)

        # Cập nhật hoặc tạo thẻ mới cho từng Boss ở từng Khu
        for b in bosses:
            self._live_states[b.key] = b
            if b.key in self._live_cards:
                self._live_cards[b.key].update_state(b)
                self._live_cards[b.key].set_daily_kills(self._active_boss_kills.get(b.boss_id, 0))
            else:
                card = BossCardWidget(b, parent=self)
                card.set_daily_kills(self._active_boss_kills.get(b.boss_id, 0))
                card.teleport_requested.connect(self.teleport_boss_requested.emit)
                insert_pos = max(0, self.live_cards_layout.count() - 1)
                self.live_cards_layout.insertWidget(insert_pos, card)
                self._live_cards[b.key] = card

                # Báo động nếu Boss mới khớp bộ lọc loại Boss, Map & không nằm trong danh sách đen
                if (
                    self._is_category_enabled(b.category)
                    and self._is_map_enabled(b.map_name)
                    and not self._is_boss_blacklisted(b.boss_name)
                ):
                    akey = f"live58_{b.boss_id}:{b.map_id}"
                    if not self._mark_triggered(akey):
                        self._trigger_alert(
                            f"{b.boss_name} [{b.badge_label}]",
                            f"📍 {b.map_name} · Khu {b.channel}\n"
                            f"❤ Máu: {b.hp_pct:.1f}% ({format_hp_short(b.hp)} / {format_hp_short(b.max_hp)})",
                        )

        self._reorder_live_cards()

        alive_cnt = sum(1 for k in self._live_cards if k not in self._dying_cards)
        self.lbl_live_hdr.setText(
            f"🔴 Boss đang sống ({alive_cnt}) · Cấp cao mất máu lên trên:"
        )

    def _remove_dying_card(self, key: str) -> None:
        if key not in self._dying_cards:
            return
        self._dying_cards.pop(key, None)
        card = self._live_cards.pop(key, None)
        self._live_states.pop(key, None)
        if card is not None:
            self.live_cards_layout.removeWidget(card)
            card.deleteLater()
        self._reorder_live_cards()
        alive_cnt = sum(1 for k in self._live_cards if k not in self._dying_cards)
        self.lbl_live_hdr.setText(
            f"🔴 Boss đang sống ({alive_cnt}) · Cấp cao mất máu lên trên:"
        )

    @staticmethod
    def _realm_sort_rank(realm_str: str) -> int:
        s = str(realm_str or "")
        if "Hóa Thần" in s:
            return 0
        if "Nguyên Anh" in s:
            return 1
        if "Kim Đan" in s or "Kết Đan" in s:
            return 2
        if "Trúc Cơ" in s:
            return 3
        if "Luyện Khí" in s:
            return 4
        return 5

    def _pick_top_suggestions(
        self, cur_map_id: int, cur_ch: int, exclude: set | None = None, limit: int = 3
    ) -> List[str]:
        if not self._live_states or limit <= 0:
            return []
        tg_maps = {41, 42, 43, 44, 45, 46}
        excl = exclude or set()

        def _sug_score(k: str):
            b = self._live_states[k]
            kills = int(self._active_boss_kills.get(b.boss_id, 0) or 0)
            rem = max(0, 3 - kills)
            has_quota = 0 if rem > 0 else 1
            r_rk = self._realm_sort_rank(b.realm)
            is_tg = 0 if b.map_id in tg_maps else 1
            chs = b.channels or [b.channel]
            same_ch = 0 if (cur_ch > 0 and cur_ch in chs) else 1
            is_empty = 0 if (not b.in_combat and b.hp_pct >= 99.9) else (1 if b.hp_pct >= 95.0 else 2)
            return (has_quota, is_empty, r_rk, is_tg, same_ch, -b.hp_pct, b.boss_name)

        cands = [
            k
            for k in self._live_states.keys()
            if k in self._live_cards and k not in self._dying_cards and k not in excl
        ]
        cands.sort(key=_sug_score)
        return cands[:limit]

    def _reorder_live_cards(self) -> None:
        # Lọc các gợi ý đã chết khỏi danh sách ghim; nếu đang trong chế độ gợi ý thì tự bù ứng viên sống kế tiếp!
        was_suggesting = bool(self._suggested_keys)
        self._suggested_keys = [k for k in self._suggested_keys if k in self._live_cards and k not in self._dying_cards]
        if was_suggesting and len(self._suggested_keys) < 3:
            need = 3 - len(self._suggested_keys)
            refill = self._pick_top_suggestions(
                self._suggest_ctx[0], self._suggest_ctx[1], exclude=set(self._suggested_keys), limit=need
            )
            self._suggested_keys.extend(refill)
        if not self._suggested_keys and hasattr(self, "suggest_banner"):
            self.suggest_banner.hide()

        sug_rank_map = {k: i + 1 for i, k in enumerate(self._suggested_keys)}

        def _sort_key(k: str):
            b = self._live_states[k]
            if k in sug_rank_map:
                return (0, sug_rank_map[k], 0, 0.0, "")
            # Nhóm 1: Boss đã mất máu (< 99.9%) -> ưu tiên Cấp độ cao (NA -> KD -> TC -> LK) rồi tới % máu thấp hơn!
            # Nhóm 2: Boss còn nguyên 100% máu -> đẩy xuống cuối cùng!
            untouched = 1 if b.hp_pct >= 99.9 else 0
            r_rk = self._realm_sort_rank(b.realm)
            return (1, untouched, r_rk, b.hp_pct, b.boss_name)

        ordered_keys = sorted(self._live_cards.keys(), key=_sort_key)
        for idx, k in enumerate(ordered_keys):
            card = self._live_cards[k]
            card.set_suggested(sug_rank_map.get(k, 0))
            if self.live_cards_layout.indexOf(card) != idx:
                self.live_cards_layout.removeWidget(card)
                self.live_cards_layout.insertWidget(idx, card)

    def trigger_post_kill_suggestions(self, cur_map_id: int = -1, cur_ch: int = 0) -> None:
        """Ngay sau khi hạ Boss -> chọn Top 3 Boss còn nhiều máu/100% tốt nhất ghim nổi bật lên đầu tab Real-Time."""
        self._suggest_ctx = (int(cur_map_id), int(cur_ch))
        self._suggest_origin_mc = (int(cur_map_id), int(cur_ch))
        self._suggest_lock_until = time.monotonic() + 4.0
        if not self._live_states:
            return
        self._suggested_keys = self._pick_top_suggestions(int(cur_map_id), int(cur_ch), limit=3)
        if self._suggested_keys:
            self.suggest_banner.show()
            self._reorder_live_cards()

    def clear_post_kill_suggestions(self, force: bool = False, cur_mc: Tuple[int, int] = (-1, 0)) -> None:
        """Thả 3 Boss gợi ý khi Đội trưởng thực sự chạm Boss tiếp theo (bỏ qua gói rơi rớt 4s đầu cùng map/khu)."""
        if not self._suggested_keys:
            return
        if not force:
            now = time.monotonic()
            same_origin = cur_mc[0] < 0 or (int(cur_mc[0]), int(cur_mc[1])) == self._suggest_origin_mc
            if same_origin and now < self._suggest_lock_until:
                return
        self._suggested_keys.clear()
        self._suggest_lock_until = 0.0
        self.suggest_banner.hide()
        self._reorder_live_cards()

    def is_boss_name_on_map(self, boss_name: str, map_id: int) -> bool:
        """Kiểm tra tên Boss vừa chết (0x5a toàn server) có thực sự thuộc bản đồ `map_id` hiện tại hay không."""
        bn = str(boss_name or "").strip().lower()
        mid = int(map_id)
        if not bn or mid < 0:
            return False
        for st in self._live_states.values():
            if int(st.map_id) == mid:
                sn = str(st.boss_name or "").strip().lower()
                if sn and (bn in sn or sn in bn):
                    return True
        mname_cur = str(MAP_ID_TO_NAME.get(mid, "") or "").strip().lower()
        for bid, info in BOSS_ID_TO_INFO.items():
            inm = str(info.get("n") or "").strip().lower()
            if not inm or not (bn in inm or inm in bn):
                continue
            bmid = int(info.get("map_id", -1) if info.get("map_id") is not None else -1)
            if bmid == mid:
                return True
            tg_m = str(self._THUONG_GIOI_BOSS_MAPS.get(int(bid), "") or "").strip().lower()
            if tg_m and mname_cur and tg_m == mname_cur:
                return True
        return False

    def get_live_bosses_on(self, map_id: int, channel: int = 0) -> List[LiveBossState]:
        """Lấy danh sách Boss còn sống đang có mặt tại (map_id, channel) từ dữ liệu 0x58."""
        out: List[LiveBossState] = []
        for k, b in self._live_states.items():
            if k in self._dying_cards:
                continue
            if b.map_id != int(map_id):
                continue
            chs = b.channels or [b.channel]
            if channel <= 0 or channel in chs:
                out.append(b)
        return out

    def set_active_boss_kills(self, kills_map: Dict[int, int], slot_key: str = "", char_name: str = "") -> None:
        """Cập nhật số lượt nhận thưởng Boss còn lại hôm nay (🎁 X/3) theo nhân vật đang xem."""
        self._active_boss_kills = dict(kills_map or {})
        for key, card in self._live_cards.items():
            st = self._live_states.get(key)
            if st is not None:
                card.set_daily_kills(self._active_boss_kills.get(st.boss_id, 0))
        if slot_key:
            self.update_char_boss_kills(slot_key, char_name or slot_key, self._active_boss_kills, select_if_empty=True)

    def update_char_boss_kills(
        self, slot_key: str, char_name: str, kills_map: Dict[int, int], select_if_empty: bool = False
    ) -> None:
        """Cập nhật bảng lượt thưởng Boss hôm nay cho từng nhân vật (tab 🎁 Lượt Boss)."""
        self._all_char_boss_kills[slot_key] = (char_name or slot_key, dict(kills_map or {}))
        prev_sk = self.cmb_quota_char.currentData()
        self._quota_updating_combo = True
        try:
            self.cmb_quota_char.clear()
            for sk in sorted(self._all_char_boss_kills.keys()):
                nm, kmap = self._all_char_boss_kills[sk]
                used_tot = sum(int(v) for v in kmap.values() if int(v) > 0)
                self.cmb_quota_char.addItem(f"{sk} · {nm} ({used_tot} lượt)", sk)
            if prev_sk and prev_sk in self._all_char_boss_kills:
                idx = self.cmb_quota_char.findData(prev_sk)
                if idx >= 0:
                    self.cmb_quota_char.setCurrentIndex(idx)
            elif select_if_empty and slot_key in self._all_char_boss_kills:
                idx = self.cmb_quota_char.findData(slot_key)
                if idx >= 0:
                    self.cmb_quota_char.setCurrentIndex(idx)
        finally:
            self._quota_updating_combo = False
        self._render_boss_quota_table()

    # Bản đồ Thượng Giới & Tiên Ma cố định cho nhóm Boss Thượng Giới (khi catalog chưa gán map_id)
    _THUONG_GIOI_BOSS_MAPS: Dict[int, str] = {
        1040: "Phù Không Quần Đảo",
        1041: "Thần Hài Cốt Nguyên",
        1042: "Vạn Yêu Linh Sơn",
        1043: "Hư Không Liệt Cốc",
        1044: "Quy Khư Hải Nhãn",
        1045: "Thái Hư Tinh Hà",
        1046: "Thượng Giới · Thế Giới",
        1088: "Thượng Giới · Lang Thang",
        1090: "Tiên Ma Chiến Trường",
        1091: "Tiên Ma Chiến Trường",
        1092: "Tiên Ma Chiến Trường",
        1093: "Thiên Ma Cổ Điện",
        1098: "Tiên Ma Chiến Trường",
        1099: "Tiên Ma Chiến Trường",
    }

    def _get_hidden_boss_ids(self) -> set:
        raw = self.cfg.get("hidden_boss_ids", [])
        return {int(x) for x in raw if str(x).isdigit()}

    def _set_boss_hidden(self, boss_id: int, hidden: bool) -> None:
        s = self._get_hidden_boss_ids()
        if hidden:
            s.add(int(boss_id))
        else:
            s.discard(int(boss_id))
        self.cfg["hidden_boss_ids"] = sorted(s)
        self.context.save_module_config(self.module_id, self.cfg)
        # Nếu vừa ẩn Boss -> gỡ ngay khỏi danh sách Real-Time nếu đang hiển thị
        if hidden:
            for k in [k for k, st in self._live_states.items() if int(st.boss_id) == int(boss_id)]:
                card = self._live_cards.pop(k, None)
                self._live_states.pop(k, None)
                self._dying_cards.pop(k, None)
                if card is not None:
                    self.live_cards_layout.removeWidget(card)
                    card.deleteLater()
            self._reorder_live_cards()
        self._render_boss_quota_table()

    def _toggle_hide_selected_boss(self) -> None:
        row = self.quota_table.currentRow()
        if row < 0:
            return
        it = self.quota_table.item(row, 0)
        if it is None:
            return
        bid = it.data(Qt.ItemDataRole.UserRole)
        if not bid:
            return
        bid_i = int(bid)
        is_hid = bid_i in self._get_hidden_boss_ids()
        self._set_boss_hidden(bid_i, not is_hid)

    def _on_quota_context_menu(self, pos) -> None:
        item = self.quota_table.itemAt(pos)
        if item is None:
            return
        it0 = self.quota_table.item(item.row(), 0)
        if it0 is None:
            return
        bid = it0.data(Qt.ItemDataRole.UserRole)
        if not bid:
            return
        bid_i = int(bid)
        is_hid = bid_i in self._get_hidden_boss_ids()
        menu = QMenu(self)
        act = menu.addAction("👁 Hiện lại vào List Boss" if is_hid else "🙈 Ẩn Boss này khỏi List Boss")
        if menu.exec(self.quota_table.viewport().mapToGlobal(pos)) == act:
            self._set_boss_hidden(bid_i, not is_hid)

    @staticmethod
    def _short_realm(rn: str) -> str:
        s = str(rn or "").strip()
        if not s:
            return "-"
        s = (
            s.replace("Nguyên Anh", "NA")
            .replace("Kim Đan", "KD")
            .replace("Kết Đan", "KD")
            .replace("Trúc Cơ", "TC")
            .replace("Luyện Khí", "LK")
            .replace("Viên mãn", "VM")
            .replace("Trung", "Tr")
        )
        return s

    def _render_boss_quota_table(self) -> None:
        if self._quota_updating_combo:
            return
        sk = self.cmb_quota_char.currentData()
        if not sk or sk not in self._all_char_boss_kills:
            self.quota_table.setRowCount(0)
            self.lbl_quota_summary.setText("Chờ dữ liệu lượt Boss từ nhân vật...")
            return
        char_name, kills_map = self._all_char_boss_kills[sk]
        q = self.ed_quota_search.text().strip().lower()
        q_filter = str(self.cmb_quota_filter.currentData() or "all")
        hidden_ids = self._get_hidden_boss_ids()
        show_hidden = bool(getattr(self, "chk_quota_show_hidden", None) and self.chk_quota_show_hidden.isChecked())

        # Tổng hợp Boss (LOẠI BỎ Boss Uyên & vật triệu hồi), luôn đảm bảo đủ toàn bộ Boss Thượng Giới!
        all_ids = (
            set(BOSS_ID_TO_INFO.keys()) | set(kills_map.keys()) | set(self._THUONG_GIOI_BOSS_MAPS.keys())
        ) - UYEN_BOSS_TYPES - BOSS_SUMMON_KINDS
        realm_rank = {"Nguyên Anh": 0, "Kim Đan": 1, "Trúc Cơ": 2, "Luyện Khí": 3}

        def _r_ord(rn: str) -> int:
            for k, v in realm_rank.items():
                if k in rn:
                    return v
            return 4

        tg_rows = []
        roaming_rows = []
        map_rows = []
        avail_bosses = 0
        used_total = 0
        valid_total = 0
        hidden_cnt = 0

        for bid in all_ids:
            info = BOSS_ID_TO_INFO.get(bid, {})
            bname = str(info.get("n") or f"Boss #{bid}")
            rn = str(info.get("rn") or "")
            kind_s = str(info.get("kind") or "")
            k_code = str(info.get("k") or "")
            mid_b = int(info.get("map_id", -1) if info.get("map_id") is not None else -1)
            if mid_b == 80 or "bích diễm uyên" in rn.lower() or "uyên khích" in kind_s.lower() or ("uyên" in rn.lower() and "nguyên" not in rn.lower()):
                continue
            is_hidden = int(bid) in hidden_ids
            if is_hidden:
                hidden_cnt += 1
                if not show_hidden:
                    continue
            valid_total += 1
            killed = max(0, int(kills_map.get(bid, 0) or 0))
            rem = max(0, 3 - killed)
            used_total += killed
            if rem > 0:
                avail_bosses += 1
            if q_filter == "avail" and rem <= 0:
                continue
            if q_filter == "used" and killed == 0:
                continue
            if q_filter == "done" and rem > 0:
                continue
            mname = self._THUONG_GIOI_BOSS_MAPS.get(int(bid)) or (MAP_ID_TO_NAME.get(mid_b, "") if mid_b >= 0 else "")
            if q and (q not in bname.lower() and q not in rn.lower() and q not in mname.lower() and q not in str(bid)):
                continue
            is_tg = int(bid) in self._THUONG_GIOI_BOSS_MAPS or mid_b in (41, 42, 43, 44, 45, 46) or ("Nguyên Anh" in rn)
            is_roaming = (
                "lang thang" in kind_s.lower()
                or "thế giới" in kind_s.lower()
                or k_code in ("Roaming", "World")
            )
            r_idx = _r_ord(rn)
            tier_num = int(info.get("r", 0) or 0)
            entry = (r_idx, -tier_num, mname or "Thế giới", bname, rn, rem, killed, kind_s, int(bid), is_hidden)
            if is_tg:
                tg_rows.append(entry)
            elif is_roaming:
                roaming_rows.append(entry)
            else:
                map_rows.append(entry)

        tg_rows.sort(key=lambda x: (x[1], x[2], x[3]))
        roaming_rows.sort(key=lambda x: (x[0], x[1], x[3]))
        map_rows.sort(key=lambda x: (x[0], x[2], x[1], x[3]))

        display_items: List[tuple] = []
        if tg_rows:
            display_items.append(("HDR", f"⚡ BOSS THƯỢNG GIỚI ({len(tg_rows)})", "#f2cc60", "#251e0e"))
            for item in tg_rows:
                display_items.append(("ROW", item, "tg"))
        if roaming_rows:
            display_items.append(("HDR", f"🌟 BOSS LANG THANG & THẾ GIỚI ({len(roaming_rows)})", "#ffa657", "#24190e"))
            for item in roaming_rows:
                display_items.append(("ROW", item, "roam"))
        if map_rows:
            cur_map_hdr = None
            for item in map_rows:
                m_lbl = item[2]
                r_lbl = self._short_realm(item[4])
                hdr_key = (item[0], m_lbl)
                if hdr_key != cur_map_hdr:
                    cur_map_hdr = hdr_key
                    display_items.append(("HDR", f"🗺 {m_lbl} · {r_lbl}", "#79c0ff", "#121d2b"))
                display_items.append(("ROW", item, "map"))

        hid_note = f" · 🙈 {hidden_cnt} ẩn" if hidden_cnt > 0 else ""
        self.lbl_quota_summary.setText(
            f"🎁 {char_name}: còn {avail_bosses}/{valid_total} Boss · Đã ăn {used_total} lượt{hid_note}"
        )
        self.quota_table.clearSpans()
        self.quota_table.setRowCount(len(display_items))
        bold = QFont()
        bold.setBold(True)
        for r, d_it in enumerate(display_items):
            if d_it[0] == "HDR":
                hdr_item = QTableWidgetItem(d_it[1])
                hdr_item.setFont(bold)
                hdr_item.setForeground(QColor(d_it[2]))
                hdr_item.setBackground(QColor(d_it[3]))
                self.quota_table.setItem(r, 0, hdr_item)
                self.quota_table.setSpan(r, 0, 1, 3)
                self.quota_table.setRowHeight(r, 22)
                continue
            _r_idx, _nt, mname, bname, rn, rem, killed, kind_s, bid_i, is_hid = d_it[1]
            grp_kind = d_it[2]
            prefix = "🙈 " if is_hid else ("⚡ " if grp_kind == "tg" else ("⭐ " if grp_kind == "roam" else ""))
            c0 = QTableWidgetItem(f"{prefix}{bname}")
            c0.setData(Qt.ItemDataRole.UserRole, bid_i)
            c0.setToolTip(f"{bname} (#{bid_i})\n📍 {mname} · {rn or '-'}\n🎁 Còn {rem}/3 lượt hôm nay\n(Chuột phải để Ẩn/Hiện khỏi List Boss)")
            c1 = QTableWidgetItem(self._short_realm(rn))
            c1.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            c2 = QTableWidgetItem(f"{rem}/3")
            c2.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            c2.setFont(bold)
            if is_hid:
                c0.setForeground(QColor("#6e7681"))
                c1.setForeground(QColor("#484f58"))
                c2.setForeground(QColor("#6e7681"))
            elif rem == 0:
                c0.setForeground(QColor("#8b949e"))
                c1.setForeground(QColor("#6e7681"))
                c2.setForeground(QColor("#f85149"))
            elif killed > 0:
                c0.setForeground(QColor("#f2cc60"))
                c1.setForeground(QColor("#c9d1d9"))
                c2.setForeground(QColor("#f2cc60"))
            else:
                c0.setForeground(QColor("#e6edf3"))
                c1.setForeground(QColor("#8b949e"))
                c2.setForeground(QColor("#7ee787"))
            self.quota_table.setItem(r, 0, c0)
            self.quota_table.setItem(r, 1, c1)
            self.quota_table.setItem(r, 2, c2)
            self.quota_table.setRowHeight(r, 23)

    def on_attach(self) -> None:
        self._tick_schedule()
        self._timer.start()

    def on_shutdown(self) -> None:
        self._timer.stop()
        self.alarm.stop()
        if self._tray is not None:
            self._tray.hide()

    def _bring_main_window_front(self) -> None:
        win = self.window()
        if win is not None:
            win.showNormal()
            win.raise_()
            win.activateWindow()

    def _mark_triggered(self, key: str) -> bool:
        """Trả về True nếu key đã từng báo gần đây; ngược lại lưu key + dọn các key cũ quá 6 giờ để tránh rò RAM 24/7."""
        now = time.monotonic()
        if len(self._triggered_keys) > 400:
            cutoff = now - 21600.0
            self._triggered_keys = {k: ts for k, ts in self._triggered_keys.items() if ts >= cutoff}
        if key in self._triggered_keys:
            return True
        self._triggered_keys[key] = now
        return False

    def _on_volume_changed(self, value: int) -> None:
        self.lbl_vol.setText(f"🔊 Âm lượng chuông: {value}%")
        self.alarm.set_volume(value / 100.0)
        self._save_filters()

    def _on_sound_profile_changed(self) -> None:
        self._save_filters()

    def _pick_wav(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Chọn file âm thanh (.wav)", "", "Audio (*.wav)")
        if path:
            self.cfg["sound_wav"] = path
            idx = self.cmb_sound.findData("custom_wav")
            if idx >= 0:
                self.cmb_sound.setCurrentIndex(idx)
            self._save_filters()

    def _render_blacklist(self) -> None:
        self.blacklist_widget.clear()
        for nm in self.cfg.get("blacklisted_bosses", []):
            self.blacklist_widget.addItem(f"🚫 {nm}")

    def _add_blacklist_boss(self) -> None:
        cleaned = self.ed_blacklist.text().strip()
        if not cleaned:
            return
        lst = list(self.cfg.get("blacklisted_bosses", []))
        if not any(x.lower() == cleaned.lower() for x in lst):
            lst.append(cleaned)
            self.cfg["blacklisted_bosses"] = lst
            self._render_blacklist()
            self._save_filters()
        self.ed_blacklist.clear()

    def _remove_blacklist_boss(self) -> None:
        row = self.blacklist_widget.currentRow()
        lst = list(self.cfg.get("blacklisted_bosses", []))
        if 0 <= row < len(lst):
            lst.pop(row)
            self.cfg["blacklisted_bosses"] = lst
            self._render_blacklist()
            self._save_filters()

    def _is_boss_blacklisted(self, boss_name: str) -> bool:
        name_low = str(boss_name or "").strip().lower()
        if not name_low:
            return False
        for bl in self.cfg.get("blacklisted_bosses", []):
            b_low = str(bl).strip().lower()
            if b_low and b_low in name_low:
                return True
        return False

    def _save_filters(self) -> None:
        self.cfg = {
            "sound_enabled": self.chk_sound.isChecked(),
            "sound_profile": self.cmb_sound.currentData() or "boss_jinja",
            "sound_volume": self.sld_volume.value(),
            "sound_wav": self.cfg.get("sound_wav", ""),
            "popup_enabled": self.chk_popup.isChecked(),
            "win_notify_enabled": self.chk_win_notify.isChecked(),
            "hide_vip_channels": self.chk_hide_vip.isChecked() if hasattr(self, "chk_hide_vip") else True,
            "hidden_boss_ids": list(self.cfg.get("hidden_boss_ids", [])),
            "warn_minutes": [m for m, cb in self._warn_checks.items() if cb.isChecked()],
            "enabled_categories": [k for k, cb in self._cat_checks.items() if cb.isChecked()],
            "all_maps": self.chk_all_maps.isChecked(),
            "enabled_maps": [m for m, cb in self._map_checks.items() if cb.isChecked()],
            "blacklisted_bosses": list(self.cfg.get("blacklisted_bosses", [])),
        }
        self.context.save_module_config(self.module_id, self.cfg)

    def _is_category_enabled(self, category: str) -> bool:
        return category in self.cfg.get("enabled_categories", [])

    def _is_map_enabled(self, map_name: str) -> bool:
        if self.cfg.get("all_maps", True) or not map_name or map_name == "Xem chi tiết":
            return True
        enabled = [m.lower() for m in self.cfg.get("enabled_maps", [])]
        return any(m in map_name.lower() for m in enabled)

    def handle_realtime_event(self, ev: BossRealtimeEvent) -> None:
        """Nhận sự kiện Boss/Yêu Vương từ PacketDecoder (100% WebSocket) và phát báo động Toast nếu khớp lọc."""
        self._realtime_events[ev.event_key] = ev

        if ev.status == "ended":
            return
        if not self._is_category_enabled(ev.category):
            return
        if not self._is_map_enabled(ev.map_name):
            return
        if self._is_boss_blacklisted(ev.boss_name):
            return

        alert_key = f"rt_{ev.event_key}_{ev.status}"
        if self._mark_triggered(alert_key):
            return

        status_vi = "SẮP XUẤT HIỆN" if ev.status == "upcoming" else "ĐANG XUẤT HIỆN"
        title = f"{ev.boss_name} — {status_vi}!"
        body = (
            f"📍 Bản đồ: {ev.map_name}\n"
            f"📺 Kênh (Khu): {ev.channels}\n"
            f"ℹ Chi tiết: {ev.detail}"
        )
        self._trigger_alert(title, body)
        if ev.category in ("roaming_dragon", "spider_queen"):
            self.boss_alert_triggered.emit()
        skey = self._match_sticker_boss_key(ev.boss_name)
        if skey:
            self.sticker_tag_requested.emit(skey, f"{ev.boss_name} · {ev.map_name} ({ev.channels}) · {status_vi}")

    @staticmethod
    def _match_sticker_boss_key(name: str) -> str:
        low = str(name or "").lower()
        if "tử tiêu" in low:
            return "tu_tieu"
        if "huyền quy" in low:
            return "huyen_quy"
        if "thanh tiêu" in low:
            return "thanh_tieu"
        if "huyền tinh" in low:
            return "huyen_tinh"
        return ""

    def _tick_schedule(self) -> None:
        schedule = get_fixed_boss_schedule()

        next_filtered = None
        warn_mins = set(self.cfg.get("warn_minutes", [5, 2, 0]))

        for entry in schedule[:10]:
            enabled = self._is_category_enabled(entry["category"])
            if enabled and next_filtered is None and entry["seconds_left"] >= -60:
                next_filtered = entry

            # Nhấp nháy ô đếm giờ góc trên (vàng-đỏ) đúng 10 phút trước khi Boss Lang Thang theo lịch sắp xuất hiện
            if entry["category"] in ("roaming_dragon", "spider_queen"):
                sec_roam = entry["seconds_left"]
                if 0 <= sec_roam <= 600:
                    bkey = f"blink10m_{entry['id']}"
                    if not self._mark_triggered(bkey):
                        self.boss_alert_triggered.emit()
                        self.context.log(
                            "Boss Radar",
                            f"🚨 Boss Lang Thang sắp ra trong <=10 phút: {entry['name']} ({entry['time_str']})",
                        )

            # Phát Sticker Tag viền nhấp nháy trên đầu Log khi 4 Boss trọng điểm sắp xuất hiện (<= 5 phút)
            skey_sched = self._match_sticker_boss_key(entry["name"])
            if skey_sched and 0 <= entry["seconds_left"] <= 305:
                st_mark = f"sticker_{entry['id']}"
                if not self._mark_triggered(st_mark):
                    self.sticker_tag_requested.emit(
                        skey_sched,
                        f"{entry['name']} sắp ra lúc {entry['time_str']} ({entry['maps']} · {entry['channels']})",
                    )

            # Kiểm tra ngưỡng phát báo động cố định (+ luôn báo Windows + âm thanh ở mốc 10p & 5p cho Boss Bản Đồ)
            if enabled and not self._is_boss_blacklisted(entry["name"]):
                sec = entry["seconds_left"]
                eff_warns = set(warn_mins)
                if entry["category"] == "map_boss" and self.cfg.get("win_notify_enabled", True):
                    eff_warns.update((10, 5))
                for wm in eff_warns:
                    target_sec = wm * 60
                    if target_sec - 2 <= sec <= target_sec + 2:
                        akey = f"sched_{entry['id']}_{wm}m"
                        if not self._mark_triggered(akey):
                            when_txt = "ĐÃ TỚI GIỜ RA!" if wm == 0 else f"Còn {wm} phút nữa xuất hiện!"
                            want_win = (
                                self.cfg.get("win_notify_enabled", True)
                                and entry["category"] == "map_boss"
                                and wm in (10, 5)
                            )
                            self._trigger_alert(
                                f"{entry['name']} ({entry['time_str']})",
                                f"⏰ {when_txt}\n📍 Khu vực: {entry['maps']}\n📺 Kênh: {entry['channels']}",
                                win_notify=want_win,
                            )

        if next_filtered is not None:
            short_name = next_filtered["name"].split("(")[0].strip()
            disp_name = (short_name[:17] + "…") if len(short_name) > 18 else short_name
            cd = format_countdown(next_filtered["seconds_left"])
            # Ưu tiên đưa đồng hồ đếm ngược & giờ ra lên ĐẦU để luôn đọc rõ ràng, không bao giờ bị cắt chữ!
            self.next_boss_badge_changed.emit(f"🔔 {cd} ({next_filtered['time_str']}) · {disp_name}")
        else:
            self.next_boss_badge_changed.emit("🔔 Boss: Không có lịch bật")

    def play_sfx(self, profile: str, cycles: int = 1) -> None:
        """Phát 1 hiệu ứng âm thanh Tiên Hiệp theo profile chỉ định, giữ đúng mức âm lượng người dùng chọn."""
        vol = float(self.cfg.get("sound_volume", 85)) / 100.0
        if cycles <= 1:
            play_sfx_profile(profile, volume=vol)
        else:
            self.alarm.start(cycles=cycles, profile=profile, wav_path="", volume=vol)

    def _trigger_alert(
        self,
        title: str,
        body: str,
        win_notify: bool = False,
        cycles: int = 2,
        force_sound: bool | None = None,
        profile_override: str | None = None,
    ) -> None:
        self.context.log("Boss Radar", f"{title} | {body.replace(chr(10), ' · ')}")
        play_sound = bool(force_sound) if force_sound is not None else bool(self.cfg.get("sound_enabled", True) or win_notify)
        if play_sound:
            prof = profile_override or self.cfg.get("sound_profile", "boss_jinja")
            self.alarm.start(
                cycles=cycles,
                profile=prof,
                wav_path="" if profile_override else self.cfg.get("sound_wav", ""),
                volume=float(self.cfg.get("sound_volume", 85)) / 100.0,
            )
        if win_notify and self._tray is not None:
            self._tray.showMessage(
                f"🔥 {title}",
                body,
                QSystemTrayIcon.MessageIcon.Warning,
                9000,
            )
        if self.cfg.get("popup_enabled", True):
            self.context.show_toast(
                title=title,
                body=body,
                accent_color="#ff7b72",
                on_mute=self.alarm.stop,
                timeout_ms=8000,
            )

    def handle_channel_bosses(self, info: dict) -> None:
        """Đã gỡ bỏ Quét Khu (0xaa); toàn bộ Boss sống mọi Khu hiển thị trực tiếp từ gói 0x58."""
        return

    def handle_wanted_boss(self, wb: dict) -> None:
        """Bắt Boss 「Truy nã」 từ gói 0x49 khi nhân vật vào map và đưa lên thẻ Live + Toast."""
        key = f"wanted_{wb['entity_id']}_{wb['map_id']}_{wb['channel']}"
        if self._mark_triggered(key):
            return
        hp = int(wb.get("hp", 0))
        mhp = max(1, int(wb.get("max_hp", 1)))
        state = LiveBossState(
            key=key,
            boss_id=0,
            boss_name=str(wb["name"]),
            realm="Truy nã",
            category="map_boss",
            badge_label="Truy nã",
            badge_color="#d29922",
            map_id=int(wb["map_id"]),
            map_name=str(wb["map_name"]),
            channel=int(wb["channel"]),
            entity_id=int(wb["entity_id"]),
            x=int(wb["x"]),
            y=int(wb["y"]),
            hp=hp,
            max_hp=mhp,
            hp_pct=min(100.0, hp * 100.0 / mhp),
            in_combat=hp < mhp,
            expire_ts=0,
        )
        self._live_states[key] = state
        card = self._live_cards.get(key)
        if card is None:
            card = BossCardWidget(state)
            card.teleport_requested.connect(self.teleport_boss_requested.emit)
            self._live_cards[key] = card
            self.live_cards_layout.insertWidget(0, card)
        else:
            card.update_state(state)
        self.lbl_live_hdr.setText(f"🔴 Boss đang sống ({len(self._live_cards)}) · ưu tiên sắp chết")
        self.context.log("Boss Radar", f"🎯 Phát hiện {wb['name']} tại {wb['map_name']} K{wb['channel']} ({wb['x']},{wb['y']})!")

    def _test_alarm(self) -> None:
        self._trigger_alert(
            "Thử chuông báo động Boss",
            "📍 Bản đồ: Long Uyên Phong\n📺 Kênh (Khu): Khu 9, 30, 47\nℹ Đây là tín hiệu thử nghiệm.",
            cycles=1,
        )
