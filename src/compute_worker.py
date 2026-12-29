"""
TuTienManager — Background Compute Worker (v7.90)
Tách toàn bộ tác vụ tính toán nặng (CV phân tích pixel QImage câu cá & tìm đường Weighted A* NavGrid)
khỏi Qt Main Thread sang ThreadPoolExecutor chuyên biệt:
- Chống dồn hàng đợi (coalescing theo khóa (scope, task_key)): nếu 1 khung hình/tuyến đang xử lý, bỏ qua khung trùng lặp -> không bao giờ nghẽn CPU/RAM.
- Giao trả kết quả về Main Thread an toàn 100% qua Qt Signal (QueuedConnection).
- Hỗ trợ chạy cả trong môi trường headless/unit-test không có QApplication.
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Optional, Set, Tuple

from diag_logger import log_suppressed

try:
    from PySide6.QtCore import QObject, Signal
    _HAS_QT = True
except Exception:
    _HAS_QT = False


if _HAS_QT:
    class _QtComputeBridge(QObject):
        result_ready = Signal(str, str, object)


class ComputeWorker:
    """ThreadPool nền dùng chung cho các tác vụ CV (QImage) và A* (NavGrid)."""

    def __init__(self, max_workers: int = 2) -> None:
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="TTCompute")
        self._lock = threading.Lock()
        self._inflight: Set[Tuple[str, str]] = set()
        self._closed: bool = False
        self._bridge: Optional[Any] = None

    @property
    def bridge(self) -> Optional[Any]:
        if _HAS_QT and self._bridge is None:
            try:
                from PySide6.QtCore import QCoreApplication
                if QCoreApplication.instance() is not None:
                    self._bridge = _QtComputeBridge()
            except Exception as _exc:
                log_suppressed("compute_worker.bridge", _exc)
        return self._bridge

    def is_busy(self, scope: str, task_key: str) -> bool:
        with self._lock:
            return (scope, task_key) in self._inflight

    def submit_coalesced(
        self,
        scope: str,
        task_key: str,
        fn: Callable[..., Any],
        *args: Any,
        on_done: Optional[Callable[[Any], None]] = None,
        emit_qt: bool = False,
    ) -> bool:
        """
        Gửi tác vụ nặng sang luồng nền. Nếu (scope, task_key) đang chạy -> trả False (chống dồn queue).
        - emit_qt=True: phát kết quả qua bridge.result_ready(scope, task_key, res) về Qt Main Thread.
        - on_done: callback chạy trực tiếp trên worker thread (dùng cho ghi cache thread-safe như NavGrid).
        """
        key = (scope, task_key)
        with self._lock:
            if self._closed or key in self._inflight:
                return False
            self._inflight.add(key)

        bridge_ref = self.bridge if emit_qt else None

        def _runner() -> None:
            try:
                res = fn(*args)
                if on_done is not None:
                    try:
                        on_done(res)
                    except Exception as _exc:
                        log_suppressed(f"compute_worker.on_done.{task_key}", _exc)
                if bridge_ref is not None:
                    try:
                        bridge_ref.result_ready.emit(scope, task_key, res)
                    except Exception as _exc:
                        log_suppressed(f"compute_worker.emit.{task_key}", _exc)
            except Exception as _exc:
                log_suppressed(f"compute_worker.run.{task_key}", _exc)
            finally:
                with self._lock:
                    self._inflight.discard(key)

        try:
            self._pool.submit(_runner)
            return True
        except Exception as _exc:
            with self._lock:
                self._inflight.discard(key)
            log_suppressed("compute_worker.submit", _exc)
            return False

    def shutdown(self) -> None:
        with self._lock:
            self._closed = True
            self._inflight.clear()
        try:
            self._pool.shutdown(wait=False, cancel_futures=True)
        except Exception as _exc:
            log_suppressed("compute_worker.shutdown", _exc)


_GLOBAL_WORKER: Optional[ComputeWorker] = None
_GLOBAL_LOCK = threading.Lock()


def get_compute_worker() -> ComputeWorker:
    global _GLOBAL_WORKER
    with _GLOBAL_LOCK:
        if _GLOBAL_WORKER is None:
            _GLOBAL_WORKER = ComputeWorker(max_workers=2)
        return _GLOBAL_WORKER


def shutdown_compute_worker() -> None:
    global _GLOBAL_WORKER
    with _GLOBAL_LOCK:
        w = _GLOBAL_WORKER
        _GLOBAL_WORKER = None
    if w is not None:
        w.shutdown()
