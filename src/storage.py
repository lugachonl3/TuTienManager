"""
Unified safe JSON storage & memory housekeeping utilities for TuTienManager.

- `safe_load_json`: reads UTF-8 JSON safely; if corrupted, backs up to `.corrupt.bak`
  and logs via `log_suppressed` instead of crashing or silently losing evidence.
- `atomic_save_json`: writes to a sibling `.tmp` file then atomically swaps via `os.replace`
  to prevent half-written files on abrupt shutdown.
- `prune_memory_files`: keeps `memory/captures/` and `memory/logs/` within healthy bounds
  and removes obsolete legacy cache files (`dong_phu_cache.json`, `known_portals.json`).
"""

from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path
from typing import Any, Dict, Optional

from diag_logger import diag_log, log_suppressed

_LEGACY_OBSOLETE_FILES = (
    "dong_phu_cache.json",
    "known_portals.json",
)


def safe_load_json(path: Path | str, default: Any = None, tag: str = "storage.load") -> Any:
    """Đọc file JSON UTF-8 an toàn; nếu file hỏng thì sao lưu sang `.corrupt.bak` và trả `default`."""
    p = Path(path)
    if not p.is_file():
        return default
    try:
        raw = p.read_text(encoding="utf-8")
        return json.loads(raw)
    except Exception as exc:
        log_suppressed(f"{tag}:{p.name}", exc)
        try:
            bak = p.with_suffix(p.suffix + ".corrupt.bak")
            shutil.copy2(str(p), str(bak))
        except Exception:
            pass
        return default


def atomic_save_json(
    path: Path | str,
    data: Any,
    *,
    indent: Optional[int] = 2,
    compact: bool = False,
    tag: str = "storage.save",
) -> bool:
    """Ghi file JSON an toàn theo cơ chế nguyên tử (`.tmp` -> `os.replace`), không bao giờ làm hỏng file gốc."""
    p = Path(path)
    tmp = p.with_name(f"{p.name}.tmp")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        if compact:
            text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        else:
            text = json.dumps(data, ensure_ascii=False, indent=indent)
        tmp.write_text(text, encoding="utf-8")
        os.replace(str(tmp), str(p))
        return True
    except Exception as exc:
        log_suppressed(f"{tag}:{p.name}", exc)
        try:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
        except Exception:
            pass
        return False


def prune_memory_files(
    memory_dir: Path | str,
    *,
    max_captures: int = 30,
    max_capture_mb: float = 150.0,
    max_log_days: int = 14,
) -> Dict[str, int]:
    """
    Dọn dẹp định kỳ thư mục `memory/`:
    - Giữ tối đa `max_captures` file mới nhất trong `memory/captures/` và tổng dung lượng <= `max_capture_mb` MB.
    - Xóa file log cũ hơn `max_log_days` ngày trong `memory/logs/`.
    - Dọn các file cache legacy đã ngừng sử dụng (`dong_phu_cache.json`, `known_portals.json`).
    """
    mdir = Path(memory_dir)
    stats = {
        "captures_removed": 0,
        "logs_removed": 0,
        "legacy_removed": 0,
        "bytes_freed": 0,
    }
    if not mdir.is_dir():
        return stats

    # 1. Dọn file capture cũ (giữ newest `max_captures` & tổng <= `max_capture_mb` MB)
    cap_dir = mdir / "captures"
    if cap_dir.is_dir():
        try:
            cap_files = sorted(
                (f for f in cap_dir.iterdir() if f.is_file()),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            max_bytes = int(max(1.0, float(max_capture_mb)) * 1024 * 1024)
            kept_bytes = 0
            for idx, f in enumerate(cap_files):
                try:
                    fsize = f.stat().st_size
                except OSError:
                    continue
                over_count = idx >= max_captures
                over_size = (idx >= 5) and (kept_bytes + fsize > max_bytes)
                if over_count or over_size:
                    try:
                        f.unlink(missing_ok=True)
                        stats["captures_removed"] += 1
                        stats["bytes_freed"] += fsize
                    except OSError as exc:
                        log_suppressed("prune.capture", exc)
                else:
                    kept_bytes += fsize
        except Exception as exc:
            log_suppressed("prune.captures_dir", exc)

    # 2. Dọn file log cũ hơn `max_log_days` ngày (luôn giữ ít nhất 3 file mới nhất)
    log_dir = mdir / "logs"
    if log_dir.is_dir():
        try:
            cutoff_ts = time.time() - (max(1, int(max_log_days)) * 86400.0)
            log_files = sorted(
                (f for f in log_dir.iterdir() if f.is_file()),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            for idx, f in enumerate(log_files):
                if idx < 3:
                    continue
                try:
                    st = f.stat()
                    if st.st_mtime < cutoff_ts:
                        f.unlink(missing_ok=True)
                        stats["logs_removed"] += 1
                        stats["bytes_freed"] += st.st_size
                except OSError as exc:
                    log_suppressed("prune.log", exc)
        except Exception as exc:
            log_suppressed("prune.logs_dir", exc)

    # 3. Dọn file cache legacy đã ngừng sử dụng
    for legacy_name in _LEGACY_OBSOLETE_FILES:
        lp = mdir / legacy_name
        if lp.is_file():
            try:
                fsize = lp.stat().st_size
                lp.unlink(missing_ok=True)
                stats["legacy_removed"] += 1
                stats["bytes_freed"] += fsize
            except OSError as exc:
                log_suppressed("prune.legacy", exc)

    if any(stats[k] > 0 for k in ("captures_removed", "logs_removed", "legacy_removed")):
        mb = stats["bytes_freed"] / (1024.0 * 1024.0)
        diag_log(
            "SYSTEM",
            f"Housekeeping memory/: xóa {stats['captures_removed']} capture, "
            f"{stats['logs_removed']} log cũ, {stats['legacy_removed']} file legacy (giải phóng {mb:.2f} MB).",
        )
    return stats
