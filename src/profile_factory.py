from pathlib import Path
from typing import Dict

from PySide6.QtCore import QObject
from PySide6.QtWebEngineCore import QWebEngineProfile, QWebEngineScript, QWebEngineSettings

from ws_hook import WS_OBSERVER_JS


class ProfileFactory:
    """Tạo và quản lý QWebEngineProfile độc lập cho từng tài khoản."""

    def __init__(self, profiles_root: Path, parent: QObject | None = None) -> None:
        self.profiles_root = profiles_root
        self.profiles_root.mkdir(parents=True, exist_ok=True)
        self._parent = parent
        self._cache: Dict[str, QWebEngineProfile] = {}

    def get_profile(self, account_id: str) -> QWebEngineProfile:
        if account_id in self._cache:
            return self._cache[account_id]

        account_dir = self.profiles_root / account_id
        storage_dir = account_dir / "storage"
        cache_dir = account_dir / "cache"
        storage_dir.mkdir(parents=True, exist_ok=True)
        cache_dir.mkdir(parents=True, exist_ok=True)

        # Đặt tên storage riêng biệt để QtWebEngine cô lập hoàn toàn cookie/localStorage/IndexedDB
        profile = QWebEngineProfile(f"tutien_{account_id}", self._parent)
        profile.setPersistentStoragePath(str(storage_dir))
        profile.setCachePath(str(cache_dir))
        profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
        )
        profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.DiskHttpCache)
        # Khóa trần 256MB/profile: đủ giữ trọn bộ file Unity WebGL tải nhanh mà không phình rác hàng GB
        profile.setHttpCacheMaximumSize(256 * 1024 * 1024)

        # Cấu hình WebEngine tối ưu cho Unity WebGL
        settings = profile.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.WebGLEnabled, True)
        settings.setAttribute(
            QWebEngineSettings.WebAttribute.Accelerated2dCanvasEnabled, True
        )
        settings.setAttribute(
            QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture, False
        )
        settings.setAttribute(
            QWebEngineSettings.WebAttribute.FocusOnNavigationEnabled, False
        )

        # Gắn script quan sát WebSocket thụ động (chỉ đọc) trước khi trang game khởi chạy
        ws_script = QWebEngineScript()
        ws_script.setName("tutien_ws_observer")
        ws_script.setSourceCode(WS_OBSERVER_JS)
        ws_script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        ws_script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        ws_script.setRunsOnSubFrames(False)
        profile.scripts().insert(ws_script)

        self._cache[account_id] = profile
        return profile

    def clear_all(self) -> None:
        self._cache.clear()
