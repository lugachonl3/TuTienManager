from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import QObject, Signal


class AppContext(QObject):
    """
    Cầu nối trung tâm giữa bộ khung TuTienManager và các Module tự động hóa sau này.
    Mọi module mới chỉ cần gọi API qua AppContext mà không cần sửa code giao diện chính.
    """

    slot_state_changed = Signal(int, int, str)  # group_idx, slot_idx, state
    active_group_changed = Signal(int)
    ws_packet_received = Signal(int, int, str, bytes)  # group_idx, slot_idx, dir (SEND|RECV), raw_bytes
    http_resource_captured = Signal(int, int, str, int, str, str)  # group_idx, slot_idx, method, status, url, body_text

    def __init__(
        self,
        config_manager: Any,
        get_groups: Callable[[], List[Any]],
        get_current_group_index: Callable[[], int],
        log_callback: Callable[[str, str], None],
        toast_callback: Callable[..., None] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.config = config_manager
        self._get_groups = get_groups
        self._get_current_group_index = get_current_group_index
        self._log_callback = log_callback
        self._toast_callback = toast_callback

    def log(self, source: str, message: str) -> None:
        self._log_callback(source, message)

    def show_toast(
        self,
        title: str,
        body: str,
        accent_color: str = "#ff7b72",
        on_mute: Callable[[], None] | None = None,
        timeout_ms: int = 8000,
    ) -> None:
        if self._toast_callback is not None:
            self._toast_callback(title, body, accent_color, on_mute, timeout_ms)

    def get_groups(self) -> List[Any]:
        return self._get_groups()

    def get_current_group(self) -> Any:
        groups = self._get_groups()
        idx = self._get_current_group_index()
        return groups[idx]

    def get_open_slots(self, group_index: Optional[int] = None) -> List[Any]:
        """Trả về danh sách các GameSlotWidget đang mở (toàn bộ hoặc theo 1 nhóm)."""
        result = []
        groups = self._get_groups()
        targets = [groups[group_index]] if group_index is not None else groups
        for gw in targets:
            for slot in gw.slots:
                if slot.is_open:
                    result.append(slot)
        return result

    def get_module_config(self, module_id: str, defaults: Dict[str, Any]) -> Dict[str, Any]:
        """Đọc cấu hình riêng của 1 module trong accounts.json['modules'][module_id]."""
        modules_cfg = self.config.data.setdefault("modules", {})
        cfg = modules_cfg.setdefault(module_id, {})
        changed = False
        for k, v in defaults.items():
            if k not in cfg:
                cfg[k] = v
                changed = True
        if changed:
            self.config.save()
        return cfg

    def save_module_config(self, module_id: str, data: Dict[str, Any]) -> None:
        modules_cfg = self.config.data.setdefault("modules", {})
        modules_cfg[module_id] = data
        self.config.save()
