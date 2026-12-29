from collections import deque
import random
import time
from typing import Any, Callable, Deque, Dict, List, Tuple

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QGridLayout, QWidget

from game_slot_widget import GameSlotWidget
from profile_factory import ProfileFactory

_MAX_CONCURRENT_BOOTS = 2
_BOOT_TIMEOUT_SEC = 15.0


class GroupGridWidget(QWidget):
    """Quản lý lưới 8 ô tài khoản trong 1 nhóm với 3 chế độ xem: 1, 4, 8 cửa sổ."""

    log_emitted = Signal(str, str)
    slot_renamed = Signal(int, int, str)
    slot_mute_changed = Signal(int, int, bool)
    slot_state_changed = Signal(int, int, str)
    slot_ws_packet_received = Signal(int, int, str, bytes)
    slot_http_resource_captured = Signal(int, int, str, int, str, str)
    slot_ws_disconnected = Signal(int, int)
    slot_user_input_detected = Signal(int, int)
    slot_boss_aggro = Signal(int, int)  # (g_idx, s_idx) khi bị Boss target/đánh trúng
    slot_credentials_changed = Signal(int, int, dict)
    view_state_changed = Signal()

    def __init__(
        self,
        group_index: int,
        slots_config: List[Dict[str, Any]],
        profile_factory: ProfileFactory,
        url_provider: Callable[[], str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.group_index = group_index
        self.view_mode = 4  # 1 | 4 | 8
        self.page_index = 0  # Dùng cho chế độ 4 ô: 0 = slot 0..3, 1 = slot 4..7
        self.focused_slot = 0  # Dùng cho chế độ 1 ô
        self._previous_grid_mode = 4
        self.mini_strip_enabled = True  # Thanh màn hình thu nhỏ bên tay phải khi xem chế độ 1×1
        self.low_gpu_bg = False  # Chế độ tiết kiệm GPU & Adaptive FPS
        self.overview_active = False  # True khi người dùng đang xem tab 📊 Tổng

        # Hàng đợi mở / tải lại lệch pha (Staggered Boot Queue): tối đa 2 tab tải Unity WASM cùng lúc
        self._boot_queue: Deque[Tuple[GameSlotWidget, str]] = deque()
        self._boot_loading: Dict[GameSlotWidget, float] = {}
        self._boot_last_launch: float = 0.0
        self._boot_next_gap: float = 0.0
        self._boot_timer = QTimer(self)
        self._boot_timer.setInterval(400)
        self._boot_timer.timeout.connect(self._pump_boot_queue)

        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(4, 4, 4, 4)
        self.grid.setSpacing(4)

        self.slots: List[GameSlotWidget] = []
        for idx, cfg in enumerate(slots_config):
            slot = GameSlotWidget(
                slot_index=idx,
                account_id=cfg["id"],
                display_name=cfg["name"],
                muted=cfg.get("muted", True),
                profile_factory=profile_factory,
                url_provider=url_provider,
                username=cfg.get("username", ""),
                password_enc=cfg.get("password_enc", ""),
                auto_login=cfg.get("auto_login", False),
                prefer_quick_relogin=cfg.get("prefer_quick_relogin", True),
                parent=self,
            )
            slot.log_emitted.connect(self.log_emitted.emit)
            slot.focus_requested.connect(self.toggle_slot_focus)
            slot.renamed.connect(
                lambda s_idx, name: self.slot_renamed.emit(self.group_index, s_idx, name)
            )
            slot.mute_changed.connect(
                lambda s_idx, m: self.slot_mute_changed.emit(self.group_index, s_idx, m)
            )
            slot.state_changed.connect(
                lambda s_idx, st, sl_ref=slot: self._on_slot_state_changed(s_idx, st, sl_ref)
            )
            slot.ws_packet_received.connect(
                lambda s_idx, d, b: self.slot_ws_packet_received.emit(self.group_index, s_idx, d, b)
            )
            slot.http_resource_captured.connect(
                lambda s_idx, m, st, u, txt: self.slot_http_resource_captured.emit(self.group_index, s_idx, m, st, u, txt)
            )
            slot.ws_disconnected.connect(
                lambda s_idx: self.slot_ws_disconnected.emit(self.group_index, s_idx)
            )
            slot.user_input_detected.connect(
                lambda s_idx: self.slot_user_input_detected.emit(self.group_index, s_idx)
            )
            slot.boss_aggro_triggered.connect(
                lambda s_idx: self.slot_boss_aggro.emit(self.group_index, s_idx)
            )
            slot.credentials_changed.connect(
                lambda s_idx, creds: self.slot_credentials_changed.emit(self.group_index, s_idx, creds)
            )
            slot.auto_login_active_changed.connect(self._on_slot_auto_login_active_changed)
            slot.fishing_active_changed.connect(lambda _s_idx, _act: self._apply_layout())
            slot.perf_state_changed.connect(lambda _s_idx: self._apply_perf_profiles())
            slot.reconnect_reload_requested.connect(
                lambda _s_idx, sl_ref=slot: self._enqueue_boot(sl_ref, "reload")
            )
            self.slots.append(slot)

        self._apply_layout()

    def _on_slot_state_changed(self, slot_index: int, state: str, slot_ref: GameSlotWidget) -> None:
        if state != "loading" and slot_ref in self._boot_loading:
            self._boot_loading.pop(slot_ref, None)
            if self._boot_queue:
                QTimer.singleShot(0, self._pump_boot_queue)
        self.slot_state_changed.emit(self.group_index, slot_index, state)

    def _on_slot_auto_login_active_changed(self, _slot_index: int, _running: bool) -> None:
        """Ở chế độ 1x1, tạm giữ tab đang tự đăng nhập ở lớp nền phía sau; vào game xong tự ẩn lại ngay."""
        if self.view_mode == 1:
            self._apply_layout()
        else:
            self._apply_perf_profiles()

    def set_overview_active(self, active: bool) -> None:
        want = bool(active)
        if want != self.overview_active:
            self.overview_active = want
            self._apply_perf_profiles()

    def count_open_slots(self) -> int:
        return sum(1 for s in self.slots if s.is_open)

    def move_slot(self, from_idx: int, to_idx: int) -> None:
        """Kéo thả đổi vị trí tab (như Chrome) mà không đóng hay tải lại bất kỳ ô game nào."""
        if not (0 <= from_idx < len(self.slots) and 0 <= to_idx < len(self.slots)) or from_idx == to_idx:
            return
        focused_widget = self.slots[self.focused_slot]
        moved = self.slots.pop(from_idx)
        self.slots.insert(to_idx, moved)
        for i, sl in enumerate(self.slots):
            sl.slot_index = i
        self.focused_slot = self.slots.index(focused_widget)
        self._apply_layout()
        self.view_state_changed.emit()

    def set_mini_strip_enabled(self, enabled: bool) -> None:
        want = bool(enabled)
        if want != self.mini_strip_enabled:
            self.mini_strip_enabled = want
            if self.view_mode == 1:
                self._apply_layout()

    def set_view_mode(self, mode: int) -> None:
        if mode not in (1, 4, 8):
            return
        if mode != 1:
            self._previous_grid_mode = mode
        self.view_mode = mode
        self._apply_layout()
        self.view_state_changed.emit()

    def set_page(self, page_index: int) -> None:
        if page_index in (0, 1):
            self.page_index = page_index
            if self.view_mode == 4:
                self._apply_layout()
                self.view_state_changed.emit()

    def set_focused_slot(self, slot_index: int) -> None:
        if 0 <= slot_index < len(self.slots):
            self.focused_slot = slot_index
            self.view_mode = 1
            self._apply_layout()
            self.view_state_changed.emit()
            target = self.slots[self.focused_slot]
            QTimer.singleShot(35, target.focus_game_canvas)

    def toggle_slot_focus(self, slot_index: int) -> None:
        """Nhấn nút phóng to trên 1 ô: nếu đang ở lưới thì phóng to 1x1; nếu đang 1x1 thì thu về lưới cũ."""
        if self.view_mode == 1 and self.focused_slot == slot_index:
            self.view_mode = self._previous_grid_mode
        else:
            if self.view_mode != 1:
                self._previous_grid_mode = self.view_mode
            self.focused_slot = slot_index
            self.view_mode = 1
        self._apply_layout()
        self.view_state_changed.emit()
        if self.view_mode == 1:
            target = self.slots[self.focused_slot]
            QTimer.singleShot(35, target.focus_game_canvas)

    def get_visible_slots(self) -> List[GameSlotWidget]:
        if self.view_mode == 1:
            return [self.slots[self.focused_slot]]
        if self.view_mode == 4:
            start = self.page_index * 4
            return self.slots[start : start + 4]
        return list(self.slots)

    def _apply_layout(self) -> None:
        for slot in self.slots:
            self.grid.removeWidget(slot)
            slot.hide()
            slot.set_mini_mode(False)
            slot.set_focus_state(False)

        for r in range(8):
            self.grid.setRowStretch(r, 0)
        for c in range(4):
            self.grid.setColumnStretch(c, 0)

        if self.view_mode == 1:
            focused = self.slots[self.focused_slot]
            other_slots = [sl for idx, sl in enumerate(self.slots) if idx != self.focused_slot]
            if self.mini_strip_enabled and other_slots:
                n_mini = len(other_slots)
                focused.set_focus_state(True)
                self.grid.addWidget(focused, 0, 0, n_mini, 1)
                focused.show()
                focused.raise_()
                for r_i, msl in enumerate(other_slots):
                    msl.set_mini_mode(True)
                    self.grid.addWidget(msl, r_i, 1, 1, 1)
                    self.grid.setRowStretch(r_i, 1)
                    msl.show()
                self.grid.setColumnStretch(0, 1)
                self.grid.setColumnStretch(1, 0)
            else:
                # Chế độ 1×1 toàn màn hình thuần: giữ các ô đang chạy auto ở lớp nền phía sau
                for sl in other_slots:
                    if sl.is_open and (sl.keep_alive_in_bg or sl.is_auto_login_active or getattr(sl, "is_fishing_active", False)):
                        self.grid.addWidget(sl, 0, 0)
                        sl.show()
                        sl.lower()
                focused.set_focus_state(True)
                self.grid.addWidget(focused, 0, 0)
                self.grid.setRowStretch(0, 1)
                self.grid.setColumnStretch(0, 1)
                focused.show()
                focused.raise_()

        elif self.view_mode == 4:
            visible = self.get_visible_slots()
            for i, slot in enumerate(visible):
                row, col = divmod(i, 2)
                self.grid.addWidget(slot, row, col)
                slot.show()
            for r in range(2):
                self.grid.setRowStretch(r, 1)
            for c in range(2):
                self.grid.setColumnStretch(c, 1)

        elif self.view_mode == 8:
            for i, slot in enumerate(self.slots):
                row, col = divmod(i, 4)
                self.grid.addWidget(slot, row, col)
                slot.show()
            for r in range(2):
                self.grid.setRowStretch(r, 1)
            for c in range(4):
                self.grid.setColumnStretch(c, 1)

        self._apply_perf_profiles()

    def _apply_perf_profiles(self) -> None:
        """Phân tầng Adaptive FPS & độ phân giải Canvas theo đúng trạng thái thực tế của từng ô."""
        if not self.low_gpu_bg:
            for sl in self.slots:
                sl.set_perf_profile(False, 0)
            return

        if self.overview_active:
            for sl in self.slots:
                if getattr(sl, "is_fishing_active", False):
                    sl.set_perf_profile(False, 30)
                elif sl.is_auto_login_active or getattr(sl, "_fps_boost_active", False):
                    sl.set_perf_profile(True, 20)
                elif sl.keep_alive_in_bg:
                    sl.set_perf_profile(True, 13)
                else:
                    sl.set_perf_profile(True, 5)
            return

        if self.view_mode == 1:
            for idx, sl in enumerate(self.slots):
                if idx == self.focused_slot:
                    sl.set_perf_profile(False, 0)
                elif getattr(sl, "is_fishing_active", False):
                    sl.set_perf_profile(False, 30)
                elif sl.is_auto_login_active or getattr(sl, "_fps_boost_active", False):
                    sl.set_perf_profile(True, 20)
                elif sl.keep_alive_in_bg:
                    sl.set_perf_profile(True, 13)
                else:
                    sl.set_perf_profile(True, 5)
        else:
            visible_set = set(self.get_visible_slots())
            for sl in self.slots:
                if getattr(sl, "is_fishing_active", False):
                    sl.set_perf_profile(False, 30)
                elif sl in visible_set:
                    fps = 20 if (sl.is_auto_login_active or getattr(sl, "_fps_boost_active", False)) else 15
                    sl.set_perf_profile(False, fps)
                elif sl.is_auto_login_active or getattr(sl, "_fps_boost_active", False):
                    sl.set_perf_profile(True, 20)
                elif sl.keep_alive_in_bg:
                    sl.set_perf_profile(True, 13)
                else:
                    sl.set_perf_profile(True, 5)

    def _enqueue_boot(self, slot: GameSlotWidget, action: str) -> None:
        if action == "open" and slot.is_open:
            return
        if action == "reload" and not slot.is_open:
            return
        for queued_sl, queued_act in self._boot_queue:
            if queued_sl is slot and queued_act == action:
                return
        self._boot_queue.append((slot, action))
        if action == "open":
            slot.set_queued_state(True)
        if not self._boot_timer.isActive():
            self._boot_timer.start()
        self._pump_boot_queue()

    def _pump_boot_queue(self) -> None:
        now = time.monotonic()
        # Giải phóng những ô tải quá lâu (>15s) để tuyệt đối không kẹt hàng đợi
        expired = [sl for sl, ts in self._boot_loading.items() if now - ts >= _BOOT_TIMEOUT_SEC]
        for sl in expired:
            self._boot_loading.pop(sl, None)

        if not self._boot_queue:
            self._boot_timer.stop()
            return

        if len(self._boot_loading) >= _MAX_CONCURRENT_BOOTS:
            return
        if self._boot_last_launch > 0.0 and (now - self._boot_last_launch) < self._boot_next_gap:
            return

        while self._boot_queue and len(self._boot_loading) < _MAX_CONCURRENT_BOOTS:
            sl, action = self._boot_queue.popleft()
            if action == "open":
                if sl.is_open:
                    continue
                sl.set_queued_state(False)
                self._boot_loading[sl] = now
                self._boot_last_launch = now
                self._boot_next_gap = random.uniform(1.8, 2.5)
                sl.open_game()
                break
            elif action == "reload":
                if not sl.is_open:
                    continue
                self._boot_loading[sl] = now
                self._boot_last_launch = now
                self._boot_next_gap = random.uniform(1.8, 2.5)
                sl.reload_game()
                break

        if not self._boot_queue:
            self._boot_timer.stop()

    def _clear_boot_queue(self) -> None:
        self._boot_timer.stop()
        while self._boot_queue:
            sl, _ = self._boot_queue.popleft()
            sl.set_queued_state(False)
        self._boot_loading.clear()
        self._boot_last_launch = 0.0
        self._boot_next_gap = 0.0

    def open_visible_slots(self) -> None:
        for slot in self.get_visible_slots():
            self._enqueue_boot(slot, "open")

    def open_all_slots(self) -> None:
        for slot in self.slots:
            self._enqueue_boot(slot, "open")

    def reload_visible_slots(self) -> None:
        for slot in self.get_visible_slots():
            if slot.is_open:
                self._enqueue_boot(slot, "reload")

    def close_all_slots(self) -> None:
        self._clear_boot_queue()
        for slot in self.slots:
            slot.close_game()

    def set_all_muted(self, muted: bool) -> None:
        for slot in self.slots:
            slot.set_muted(muted)
