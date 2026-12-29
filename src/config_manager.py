import json
import os
from pathlib import Path
from typing import Any, Dict

# URL gốc của game Bát Hoang Lục
DEFAULT_GAME_URL = "https://bathoangluc.online/play/?server=wss://bathoangluc.online/ws"
GROUPS_COUNT = 4
SLOTS_PER_GROUP = 4


class ConfigManager:
    """Quản lý đọc/ghi file cấu hình accounts.json một cách an toàn."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir
        self.config_dir = self.base_dir / "config"
        self.config_path = self.config_dir / "accounts.json"
        self.data: Dict[str, Any] = self._load_or_create()

    def _build_default_config(self) -> Dict[str, Any]:
        groups = []
        for g in range(1, GROUPS_COUNT + 1):
            slots = []
            for s in range(1, SLOTS_PER_GROUP + 1):
                slots.append(
                    {
                        "id": f"acc_g{g}_s{s}",
                        "name": f"Nhóm {g} - Acc {s}",
                        "muted": False if (g == 1 and s == 1) else True,
                        "username": "",
                        "password_enc": "",
                        "auto_login": False,
                        "prefer_quick_relogin": True,
                    }
                )
            groups.append({"id": g, "name": f"Nhóm {g}", "slots": slots})

        return {
            "game_url": DEFAULT_GAME_URL,
            "mem_tier": "low",
            "view_mode": 4,
            "active_group": 0,
            "groups": groups,
        }

    def _load_or_create(self) -> Dict[str, Any]:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        if not self.config_path.exists():
            default_data = self._build_default_config()
            self.data = default_data
            self.save()
            return default_data

        try:
            with self.config_path.open("r", encoding="utf-8") as f:
                loaded = json.load(f)
            # Đảm bảo đủ các khóa cơ bản nếu file cũ thiếu trường & chuẩn hóa đúng 4 nhân vật / 1 nhóm
            default_data = self._build_default_config()
            for key, value in default_data.items():
                loaded.setdefault(key, value)
            if loaded.get("view_mode") == 8:
                loaded["view_mode"] = 4
            for g_idx, grp in enumerate(loaded.get("groups", [])):
                slots = grp.get("slots", [])
                if len(slots) > SLOTS_PER_GROUP:
                    slots = slots[:SLOTS_PER_GROUP]
                while len(slots) < SLOTS_PER_GROUP:
                    s_num = len(slots) + 1
                    slots.append(
                        {
                            "id": f"acc_g{g_idx + 1}_s{s_num}",
                            "name": f"Nhóm {g_idx + 1} - Acc {s_num}",
                            "muted": False if (g_idx == 0 and s_num == 1) else True,
                            "username": "",
                            "password_enc": "",
                            "auto_login": False,
                            "prefer_quick_relogin": True,
                        }
                    )
                grp["slots"] = slots
                for slot in slots:
                    slot.setdefault("username", "")
                    slot.setdefault("password_enc", "")
                    slot.setdefault("auto_login", False)
                    slot.setdefault("prefer_quick_relogin", True)
            return loaded
        except (OSError, json.JSONDecodeError):
            bak_path = self.config_path.with_suffix(".json.bak")
            if bak_path.exists():
                try:
                    with bak_path.open("r", encoding="utf-8") as f:
                        loaded = json.load(f)
                    self.data = loaded
                    self.save()
                    return loaded
                except (OSError, json.JSONDecodeError):
                    pass
            default_data = self._build_default_config()
            self.data = default_data
            self.save()
            return default_data

    def save(self) -> None:
        """Ghi file cấu hình theo cơ chế atomic + tự giữ bản dự phòng .bak chống mất dữ liệu."""
        self.config_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = self.config_path.with_suffix(".json.tmp")
        bak_path = self.config_path.with_suffix(".json.bak")
        with tmp_path.open("w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)
        if self.config_path.exists():
            try:
                os.replace(self.config_path, bak_path)
            except OSError:
                pass
        os.replace(tmp_path, self.config_path)

    def get_game_url(self, mem_tier: str | None = None) -> str:
        base_url = self.data.get("game_url", DEFAULT_GAME_URL)
        tier = mem_tier or self.data.get("mem_tier", "low")
        if tier in ("low", "lowest", "normal"):
            sep = "&" if "?" in base_url else "?"
            return f"{base_url}{sep}mem={tier}"
        return base_url

    def update_slot(self, group_index: int, slot_index: int, **kwargs: Any) -> None:
        slot = self.data["groups"][group_index]["slots"][slot_index]
        slot.update(kwargs)
        self.save()

    def move_slot(self, group_index: int, from_idx: int, to_idx: int) -> None:
        slots = self.data["groups"][group_index]["slots"]
        if 0 <= from_idx < len(slots) and 0 <= to_idx < len(slots) and from_idx != to_idx:
            item = slots.pop(from_idx)
            slots.insert(to_idx, item)
            self.save()

    def set_setting(self, key: str, value: Any) -> None:
        self.data[key] = value
        self.save()
