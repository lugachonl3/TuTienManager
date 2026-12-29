"""
FeatureVerifier — Hệ thống tự đối chiếu kết quả đầu–cuối (End-to-End Self-Verification)
cho các chức năng tự động hóa của TuTienManager.

Ghi nhật ký kiểm định vào: memory/logs/verify_YYYYMMDD.log
Theo dõi chuỗi: TRIGGER -> ACTION -> ACK -> OUTCOME (PASS | FAIL | TIMEOUT)
cho các chức năng:
  - MARKET_BUY : Khớp bộ lọc -> gửi 15 da 01 03 -> ACK 62 da 01 -> kiểm chứng vật phẩm về túi/0x51
  - FISHING    : Quăng cần -> cast_ack -> 0x5e bite -> kéo cá (CV) -> trúng/hụt
  - TAN_VAN    : Bi văn 0x51 + K= 0x5e -> gửi 0x13 -> Phù văn sáng rực / thất bại
  - BOSS_DODGE : Tuyệt sát 0x59 -> điều khiển né -> sống sót / tử vong sau khi chiêu nổ
  - AUTO_LOGIN : Màn hình login (0x40) -> tự bấm -> vào thế giới (in_world) / timeout
"""

from __future__ import annotations
from diag_logger import log_suppressed

import os
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional


class _PendingAudit:
    __slots__ = ("feature", "key", "slot_name", "started_mono", "timeout_sec", "meta", "steps")

    def __init__(
        self,
        feature: str,
        key: str,
        slot_name: str,
        timeout_sec: float,
        meta: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.feature = feature
        self.key = key
        self.slot_name = slot_name
        self.started_mono = time.monotonic()
        self.timeout_sec = max(2.0, float(timeout_sec))
        self.meta: Dict[str, Any] = dict(meta or {})
        self.steps: List[str] = []


class FeatureVerifier:
    def __init__(self, logs_dir: str) -> None:
        self._logs_dir = logs_dir
        os.makedirs(self._logs_dir, exist_ok=True)
        self._lock = threading.Lock()
        self._pending: Dict[str, _PendingAudit] = {}  # f"{feature}:{key}" -> audit
        self._stats: Dict[str, Dict[str, int]] = {}  # feature -> {PASS, FAIL, TIMEOUT}
        self._cur_day = ""
        self._fh = None
        self._last_sweep_ts = 0.0

    def _ensure_file(self) -> None:
        today = datetime.now().strftime("%Y%m%d")
        if today != self._cur_day or self._fh is None:
            if self._fh is not None:
                try:
                    self._fh.close()
                except Exception as _exc:
                    log_suppressed('feature_verifier._ensure_file', _exc)
            self._cur_day = today
            path = os.path.join(self._logs_dir, f"verify_{today}.log")
            self._fh = open(path, "a", encoding="utf-8", buffering=1)

    def _write_line(self, line: str) -> None:
        try:
            self._ensure_file()
            if self._fh is not None:
                self._fh.write(line + "\n")
        except Exception as _exc:
            log_suppressed('feature_verifier._write_line', _exc)

    @staticmethod
    def _audit_id(feature: str, key: str) -> str:
        return f"{feature}:{key}"

    def begin(
        self,
        feature: str,
        key: str,
        slot_name: str,
        detail: str = "",
        timeout_sec: float = 20.0,
        meta: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Bắt đầu theo dõi 1 phiên kiểm định đầu–cuối."""
        now = time.monotonic()
        with self._lock:
            self._sweep_timeouts_locked(now)
            aid = self._audit_id(feature, key)
            aud = _PendingAudit(feature, key, slot_name, timeout_sec, meta=meta)
            if detail:
                aud.steps.append(f"BEGIN({detail})")
            self._pending[aid] = aud

    def step(self, feature: str, key: str, note: str, meta_update: Optional[Dict[str, Any]] = None) -> None:
        """Ghi nhận 1 bước trung gian (vd SENT_BUY, ACK_OK, BITE, REEL_START)."""
        with self._lock:
            aud = self._pending.get(self._audit_id(feature, key))
            if aud is None:
                return
            dt = time.monotonic() - aud.started_mono
            aud.steps.append(f"{note}@{dt:.2f}s")
            if meta_update:
                aud.meta.update(meta_update)

    def get_meta(self, feature: str, key: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            aud = self._pending.get(self._audit_id(feature, key))
            return dict(aud.meta) if aud is not None else None

    def find_pending_by_feature(self, feature: str) -> List[tuple[str, Dict[str, Any]]]:
        """Trả về danh sách (key, meta) đang chờ đối chiếu của 1 chức năng."""
        with self._lock:
            out = []
            for aid, aud in self._pending.items():
                if aud.feature == feature:
                    out.append((aud.key, dict(aud.meta)))
            return out

    def finish(
        self,
        feature: str,
        key: str,
        status: str,
        reason: str = "",
        slot_name: str = "",
    ) -> None:
        """Chốt kết quả kiểm định: status in ('PASS', 'FAIL', 'TIMEOUT')."""
        st = status.upper()
        if st not in ("PASS", "FAIL", "TIMEOUT"):
            st = "FAIL"
        now = time.monotonic()
        with self._lock:
            aid = self._audit_id(feature, key)
            aud = self._pending.pop(aid, None)
            dur = (now - aud.started_mono) if aud is not None else 0.0
            sname = (aud.slot_name if aud is not None else "") or slot_name or key
            chain = " -> ".join(aud.steps) if (aud is not None and aud.steps) else ""

            bucket = self._stats.setdefault(feature, {"PASS": 0, "FAIL": 0, "TIMEOUT": 0})
            bucket[st] = bucket.get(st, 0) + 1

            icon = "✅" if st == "PASS" else ("❌" if st == "FAIL" else "⏱")
            ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            chain_txt = f" | chain=[{chain}]" if chain else ""
            line = (
                f"[{ts}] {icon} {st:7s} [{feature}] [{sname}] ({dur:.2f}s) "
                f"{reason}{chain_txt}"
            )
            self._write_line(line)

    def sweep_timeouts(self) -> None:
        now = time.monotonic()
        with self._lock:
            self._sweep_timeouts_locked(now)

    def _sweep_timeouts_locked(self, now: float) -> None:
        if now - self._last_sweep_ts < 2.0:
            return
        self._last_sweep_ts = now
        expired = [
            (aid, aud)
            for aid, aud in list(self._pending.items())
            if (now - aud.started_mono) >= aud.timeout_sec
        ]
        for aid, aud in expired:
            self._pending.pop(aid, None)
            dur = now - aud.started_mono
            bucket = self._stats.setdefault(aud.feature, {"PASS": 0, "FAIL": 0, "TIMEOUT": 0})
            bucket["TIMEOUT"] = bucket.get("TIMEOUT", 0) + 1
            ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
            chain = " -> ".join(aud.steps)
            self._write_line(
                f"[{ts}] ⏱ TIMEOUT [{aud.feature}] [{aud.slot_name}] ({dur:.2f}s) "
                f"Không nhận đủ kết quả đối chiếu trong {aud.timeout_sec:.0f}s | chain=[{chain}]"
            )

    def summary_text(self) -> str:
        with self._lock:
            if not self._stats:
                return "Chưa có dữ liệu kiểm định."
            parts = []
            for feat, cnts in sorted(self._stats.items()):
                parts.append(
                    f"{feat}: ✅{cnts.get('PASS',0)} ❌{cnts.get('FAIL',0)} ⏱{cnts.get('TIMEOUT',0)}"
                )
            return " | ".join(parts)


_INSTANCE: Optional[FeatureVerifier] = None


def get_verifier() -> FeatureVerifier:
    global _INSTANCE
    if _INSTANCE is None:
        root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        _INSTANCE = FeatureVerifier(os.path.join(root_dir, "memory", "logs"))
    return _INSTANCE
