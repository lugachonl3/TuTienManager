import atexit
from datetime import datetime
import os
from pathlib import Path
import sys
import threading
import time
import traceback
from typing import List, Optional, Tuple

from PySide6.QtCore import QtMsgType, qInstallMessageHandler

_LOG_DIR: Optional[Path] = None
_LOCK = threading.Lock()
_MAX_BYTES = 5 * 1024 * 1024  # 5 MB mỗi file ngày
_KEEP_FILES = 5
_INSTALLED = False
# Chống flood: gộp các dòng lỗi trùng nhau trong cửa sổ 5 giây (vd: Unity IndexOutOfRangeException)
_DEDUP_WINDOW_SEC = 5.0
_LAST_MSG_KEY: Optional[Tuple[str, str]] = None
_LAST_MSG_TS: float = 0.0
_SUPPRESSED_COUNT: int = 0

# Buffered I/O: gom tối đa 20 dòng hoặc 0.5s mới ghi ra đĩa 1 lần -> giảm 10-20x disk I/O trên luồng Qt GUI!
_BUFFER: List[str] = []
_LAST_FLUSH_TS: float = 0.0
_FLUSH_INTERVAL_SEC = 0.5
_FLUSH_BATCH_SIZE = 20
_IMMEDIATE_CATS = frozenset({"PY_ERROR", "QT_CRIT", "SYSTEM"})

_IGNORE_QT_SUBSTRS = (
    "WEBGL_polygon_mode",
    "gl_surface_egl",
    "DirectComposition",
    "shared_image",
    "setGeometry: Unable to set geometry",
)


def init_diag_logger(base_dir: Path) -> Path:
    """Khởi tạo Diagnostic File Logger tại memory/logs/diag_YYYYMMDD.log và móc các lỗi Python/Qt ngầm."""
    global _LOG_DIR, _INSTALLED
    _LOG_DIR = Path(base_dir) / "memory" / "logs"
    _LOG_DIR.mkdir(parents=True, exist_ok=True)
    _prune_old_logs()

    if not _INSTALLED:
        _INSTALLED = True
        atexit.register(flush_diag_logger)
        _orig_excepthook = sys.excepthook

        def _py_excepthook(exc_type, exc_value, exc_tb):
            tb_txt = "".join(traceback.format_exception(exc_type, exc_value, exc_tb)).strip()
            diag_log("PY_ERROR", f"Uncaught exception:\n{tb_txt}")
            try:
                _orig_excepthook(exc_type, exc_value, exc_tb)
            except Exception:
                pass

        sys.excepthook = _py_excepthook

        if hasattr(threading, "excepthook"):
            _orig_thread_hook = threading.excepthook

            def _thread_excepthook(args):
                tb_txt = "".join(
                    traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)
                ).strip()
                diag_log("PY_ERROR", f"Thread exception ({getattr(args.thread, 'name', '?')}):\n{tb_txt}")
                try:
                    _orig_thread_hook(args)
                except Exception:
                    pass

            threading.excepthook = _thread_excepthook

        def _qt_msg_handler(mode, _ctx, message):
            msg = str(message or "")
            if any(ig in msg for ig in _IGNORE_QT_SUBSTRS):
                return
            if mode in (QtMsgType.QtWarningMsg, QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
                lvl = "QT_CRIT" if mode != QtMsgType.QtWarningMsg else "QT_WARN"
                diag_log(lvl, msg[:500])

        try:
            qInstallMessageHandler(_qt_msg_handler)
        except Exception:
            pass

        diag_log("SYSTEM", "=== Khởi động TuTienManager Diagnostic Logger ===")

    return get_current_log_path()


def get_log_dir() -> Optional[Path]:
    return _LOG_DIR


def get_current_log_path() -> Path:
    d = _LOG_DIR or (Path.cwd() / "memory" / "logs")
    d.mkdir(parents=True, exist_ok=True)
    return d / f"diag_{datetime.now().strftime('%Y%m%d')}.log"


def _prune_old_logs() -> None:
    if _LOG_DIR is None:
        return
    try:
        files = sorted(_LOG_DIR.glob("diag_*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in files[_KEEP_FILES:]:
            old.unlink(missing_ok=True)
    except Exception:
        pass


def _flush_locked() -> None:
    """Ghi toàn bộ buffer đang chờ xuống đĩa (phải gọi bên trong _LOCK)."""
    global _LAST_FLUSH_TS
    if not _BUFFER or _LOG_DIR is None:
        return
    payload = "".join(_BUFFER)
    _BUFFER.clear()
    _LAST_FLUSH_TS = time.monotonic()
    path = get_current_log_path()
    try:
        if path.exists() and path.stat().st_size >= _MAX_BYTES:
            rotated = path.with_name(f"{path.stem}_{datetime.now().strftime('%H%M%S')}.log")
            try:
                path.rename(rotated)
            except Exception:
                pass
            _prune_old_logs()
        with open(path, "a", encoding="utf-8", errors="replace") as f:
            f.write(payload)
    except Exception:
        pass


def flush_diag_logger() -> None:
    """Đẩy ngay toàn bộ log đệm xuống đĩa (gọi khi đóng app hoặc mở thư mục log)."""
    with _LOCK:
        _flush_locked()


def diag_log(category: str, message: str) -> None:
    """Ghi 1 dòng chẩn đoán siêu nhẹ (buffered I/O + chống flood 5s) ra memory/logs/diag_YYYYMMDD.log."""
    global _LAST_MSG_KEY, _LAST_MSG_TS, _SUPPRESSED_COUNT
    if _LOG_DIR is None:
        return
    try:
        now_mono = time.monotonic()
        key = (category, str(message)[:140])
        with _LOCK:
            if _LAST_MSG_KEY == key and (now_mono - _LAST_MSG_TS) < _DEDUP_WINDOW_SEC:
                _SUPPRESSED_COUNT += 1
                return
            flush_note = ""
            if _SUPPRESSED_COUNT > 0 and _LAST_MSG_KEY is not None:
                now_f = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                flush_note = (
                    f"[{now_f}] [{_LAST_MSG_KEY[0]}] "
                    f"(Đã gộp {_SUPPRESSED_COUNT} dòng lặp giống nhau trong {_DEDUP_WINDOW_SEC:.0f}s)\n"
                )
                _SUPPRESSED_COUNT = 0
            _LAST_MSG_KEY = key
            _LAST_MSG_TS = now_mono

            now = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            _BUFFER.append(f"{flush_note}[{now}] [{category}] {message}\n")
            if (
                category in _IMMEDIATE_CATS
                or len(_BUFFER) >= _FLUSH_BATCH_SIZE
                or (now_mono - _LAST_FLUSH_TS) >= _FLUSH_INTERVAL_SEC
            ):
                _flush_locked()
    except Exception:
        pass


_SUPPRESSED_RATE: dict = {}  # (tag, exc_type) -> (last_ts, suppressed_cnt)


def log_suppressed(tag: str, exc: BaseException, cooldown_sec: float = 60.0) -> bool:
    """Ghi nhận lỗi bị bắt thay cho `except Exception: pass` có giới hạn tần suất (mặc định 1 lần/60s cho mỗi cặp tag+loại lỗi)."""
    key = (str(tag), type(exc).__name__)
    now_m = time.monotonic()
    should_log = False
    sup_cnt = 0
    with _LOCK:
        prev = _SUPPRESSED_RATE.get(key)
        if prev is None or (now_m - float(prev[0])) >= float(cooldown_sec):
            sup_cnt = int(prev[1]) if prev is not None else 0
            _SUPPRESSED_RATE[key] = (now_m, 0)
            if len(_SUPPRESSED_RATE) > 512:
                # Dọn bớt khóa quá cũ để tránh phình RAM
                cutoff = now_m - 600.0
                for old_k in [k for k, v in _SUPPRESSED_RATE.items() if float(v[0]) < cutoff]:
                    _SUPPRESSED_RATE.pop(old_k, None)
            should_log = True
        else:
            _SUPPRESSED_RATE[key] = (float(prev[0]), int(prev[1]) + 1)
    if should_log:
        extra = f" (đã gộp {sup_cnt} lần trước)" if sup_cnt > 0 else ""
        diag_log("SUPPRESSED", f"[{tag}] {type(exc).__name__}: {exc}{extra}")
    return should_log


def open_diag_log_folder() -> None:
    flush_diag_logger()
    path = get_current_log_path()
    try:
        os.startfile(str(path if path.exists() else path.parent))
    except Exception:
        pass
