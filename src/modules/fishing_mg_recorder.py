"""
Fishing Mini-Game 4-Layer Imitation Recorder (`🎓 Tự học MG`).

Tự động kích hoạt khi `RECV 0x5E` báo mini-game câu cá (Mũi tên, Bóng cá, Đồng hồ quay...)
và ghi đồng bộ 4 luồng dữ liệu chung 1 mốc thời gian `t_ms` vào:
    memory/fishing_learn/mg_<type>_<YYYYMMDD_HHMMSS>_<outcome>/
        ├── session.json     (metadata, inputs, ws_packets, frame_index, outcome)
        └── frames/          (JPEG ~10 FPS + ảnh chụp tức thời ngay khoảnh khắc bấm phím/chuột!)

Tự động xoay vòng giữ tối đa 20 phiên gần nhất để không nặng ổ cứng.
"""
from __future__ import annotations

import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import QObject, QTimer, Qt

from diag_logger import diag_log, log_suppressed
from storage import atomic_save_json

_MAX_SESSIONS = 20
_MAX_SESSION_SEC = 45.0
_FRAME_INTERVAL_MS = 100  # 10 FPS — đủ mịn cho Mũi tên, Bóng cá & Đồng hồ quay
_MAX_FRAME_W = 960
_JPEG_QUALITY = 82
_MAX_WS_PKT_BYTES = 2048  # Bỏ qua gói chợ 0x73 lớn không liên quan


class FishingMgRecorder(QObject):
    """Bộ tự ghi học 4 lớp (Ảnh + Phím/Chuột + Gói WS + Kết quả) cho mini-game câu cá."""

    def __init__(
        self,
        base_dir: Path,
        on_saved_cb: Optional[Callable[[str, str], None]] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._root = Path(base_dir) / "memory" / "fishing_learn"
        self._on_saved_cb = on_saved_cb
        self.enabled: bool = True
        self._active: Dict[str, Dict[str, Any]] = {}  # slot_key -> session dict

        self._timer = QTimer(self)
        self._timer.setInterval(_FRAME_INTERVAL_MS)
        self._timer.timeout.connect(self._on_tick)

    def is_recording(self, slot_key: str) -> bool:
        return slot_key in self._active

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        if not self.enabled:
            for sk in list(self._active.keys()):
                self.finish_session(sk, outcome="aborted", note="Người dùng tắt Tự học MG")

    def start_session(
        self,
        slot_key: str,
        slot_widget: Any,
        mg_type: int,
        mg_desc: str,
        cast_id: int = 0,
    ) -> bool:
        if not self.enabled or slot_widget is None or mg_type <= 0:
            return False
        # Nếu đang ghi phiên cũ trên cùng slot -> đóng gói trước khi mở phiên mới
        if slot_key in self._active:
            prev = self._active[slot_key]
            if int(prev.get("cast_id", 0)) == int(cast_id) and int(prev.get("mg_type", 0)) == int(mg_type):
                return True  # Đã đang ghi đúng phiên này rồi
            self.finish_session(slot_key, outcome="superseded", note="Bắt đầu mini-game mới")

        now_m = time.monotonic()
        ts_tag = datetime.now().strftime("%Y%m%d_%H%M%S")
        tmp_dir = self._root / f"_tmp_mg{mg_type}_{slot_key}_{ts_tag}"
        frames_dir = tmp_dir / "frames"
        try:
            frames_dir.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            log_suppressed("fishing_mg_recorder.mkdir", exc)
            return False

        sname = str(getattr(slot_widget, "display_name", slot_key) or slot_key)
        sess: Dict[str, Any] = {
            "slot_key": slot_key,
            "slot_name": sname,
            "slot_widget": slot_widget,
            "mg_type": int(mg_type),
            "mg_desc": str(mg_desc or f"MG #{mg_type}"),
            "cast_id": int(cast_id),
            "started_at": datetime.now().isoformat(timespec="seconds"),
            "t0": now_m,
            "ts_tag": ts_tag,
            "tmp_dir": tmp_dir,
            "frames_dir": frames_dir,
            "frame_seq": 0,
            "frames": [],       # [{seq, t_ms, file, trigger, w, h}]
            "inputs": [],       # [{t_ms, k, code, key, nx, ny, btn}]
            "ws_packets": [],   # [{t_ms, dir, op, len, hex}]
        }
        self._active[slot_key] = sess
        try:
            slot_widget.set_mg_learn_capture(True)
        except Exception as exc:
            log_suppressed("fishing_mg_recorder.enable_js", exc)

        # Chụp ngay khung hình mở màn (t_ms=0)
        self._capture_frame(sess, trigger="start")
        if not self._timer.isActive():
            self._timer.start()
        diag_log("FISHING_LEARN", f"[{sname}] Bắt đầu tự ghi học MG={mg_type} ({mg_desc}, cast={cast_id})")
        return True

    def record_input(self, slot_key: str, ev: Dict[str, Any]) -> None:
        sess = self._active.get(slot_key)
        if sess is None or not isinstance(ev, dict):
            return
        t_ms = int((time.monotonic() - float(sess["t0"])) * 1000.0)
        kind = str(ev.get("k") or "")
        rec = {
            "t_ms": t_ms,
            "k": kind,
            "code": str(ev.get("code") or ""),
            "key": str(ev.get("key") or ""),
            "nx": round(float(ev.get("nx", -1.0)), 4),
            "ny": round(float(ev.get("ny", -1.0)), 4),
            "btn": int(ev.get("btn", -1)),
        }
        sess["inputs"].append(rec)
        # Chụp thêm 1 ảnh tức thời ngay khoảnh khắc nhấn phím (kd) hoặc click chuột (pd) để bắt chuẩn góc kim/mũi tên!
        if kind in ("kd", "pd"):
            self._capture_frame(sess, trigger=f"{kind}:{rec['code'] or rec['btn']}")

    def record_ws(self, slot_key: str, direction: str, raw: bytes) -> None:
        sess = self._active.get(slot_key)
        if sess is None or not raw:
            return
        if len(raw) > _MAX_WS_PKT_BYTES:
            return
        t_ms = int((time.monotonic() - float(sess["t0"])) * 1000.0)
        sess["ws_packets"].append(
            {
                "t_ms": t_ms,
                "dir": direction,
                "op": f"0x{raw[0]:02x}",
                "len": len(raw),
                "hex": raw.hex(),
            }
        )

    def finish_session(self, slot_key: str, outcome: str = "win", note: str = "") -> Optional[Path]:
        sess = self._active.pop(slot_key, None)
        if sess is None:
            return None
        if not self._active and self._timer.isActive():
            self._timer.stop()

        sl = sess.get("slot_widget")
        if sl is not None:
            try:
                sl.set_mg_learn_capture(False)
            except Exception as exc:
                log_suppressed("fishing_mg_recorder.disable_js", exc)

        # Chụp 1 ảnh kết thúc
        self._capture_frame(sess, trigger=f"end:{outcome}")

        dur_ms = int((time.monotonic() - float(sess["t0"])) * 1000.0)
        safe_out = "".join(c for c in str(outcome or "done").lower() if c.isalnum() or c == "_") or "done"
        # Kiểm tra gói SEND 15 9e 02: nếu server trả 62 9e 01 01 nhưng client gửi argc=03 & count=00 (hết giờ không bấm được gì) -> đánh dấu fail!
        if safe_out == "win":
            ws9e = [
                w for w in sess["ws_packets"]
                if w.get("dir") == "SEND" and str(w.get("hex") or "").startswith("159e02")
            ]
            if ws9e:
                last_hex = str(ws9e[-1].get("hex") or "")
                # 15 9e 02 03 <cast_id> <elapsed> 00 -> đúng 0 thao tác (timeout/fail)
                if last_hex.startswith("159e0203") and last_hex.endswith("00"):
                    safe_out = "fail"
                    note = (f"{note} | " if note else "") + "SEND 159e count=0 (hết giờ)"

        final_dir = self._root / f"mg{sess['mg_type']}_{sess['ts_tag']}_{slot_key}_{safe_out}"
        tmp_dir: Path = sess["tmp_dir"]

        payload = {
            "schema_version": 1,
            "slot_key": sess["slot_key"],
            "slot_name": sess["slot_name"],
            "mg_type": sess["mg_type"],
            "mg_desc": sess["mg_desc"],
            "cast_id": sess["cast_id"],
            "started_at": sess["started_at"],
            "duration_ms": dur_ms,
            "outcome": safe_out,
            "note": str(note or ""),
            "frame_count": len(sess["frames"]),
            "input_count": len(sess["inputs"]),
            "ws_count": len(sess["ws_packets"]),
            "frames": sess["frames"],
            "inputs": sess["inputs"],
            "ws_packets": sess["ws_packets"],
        }
        atomic_save_json(tmp_dir / "session.json", payload, tag="fishing_mg_recorder.save")

        saved_dir = tmp_dir
        try:
            if final_dir.exists():
                shutil.rmtree(final_dir, ignore_errors=True)
            tmp_dir.rename(final_dir)
            saved_dir = final_dir
        except Exception as exc:
            log_suppressed("fishing_mg_recorder.rename", exc)

        self._prune_old_sessions()

        status_lbl = "THẮNG" if safe_out == "win" else ("HỤT" if safe_out == "fail" else safe_out.upper())
        msg = (
            f"🎓 Đã lưu mẫu học MG [{sess['mg_desc']}] ({status_lbl} · "
            f"{len(sess['frames'])} ảnh · {len(sess['inputs'])} thao tác · {len(sess['ws_packets'])} WS)"
        )
        diag_log("FISHING_LEARN", f"[{sess['slot_name']}] {msg} -> {saved_dir.name}")
        if self._on_saved_cb is not None:
            try:
                self._on_saved_cb(sess["slot_name"], msg)
            except Exception as exc:
                log_suppressed("fishing_mg_recorder.cb", exc)
        return saved_dir

    def _on_tick(self) -> None:
        now_m = time.monotonic()
        for sk in list(self._active.keys()):
            sess = self._active.get(sk)
            if sess is None:
                continue
            if (now_m - float(sess["t0"])) >= _MAX_SESSION_SEC:
                self.finish_session(sk, outcome="timeout", note="Quá thời gian 45s")
                continue
            self._capture_frame(sess, trigger="tick")

    def _capture_frame(self, sess: Dict[str, Any], trigger: str = "tick") -> None:
        sl = sess.get("slot_widget")
        if sl is None or not getattr(sl, "is_open", False):
            return
        web = getattr(sl, "web_view", None) or getattr(sl, "_view", None)
        if web is None:
            return
        try:
            pix = web.grab()
            if pix.isNull() or pix.width() < 64 or pix.height() < 64:
                return
            if pix.width() > _MAX_FRAME_W:
                pix = pix.scaledToWidth(_MAX_FRAME_W, Qt.TransformationMode.FastTransformation)
            seq = int(sess["frame_seq"]) + 1
            sess["frame_seq"] = seq
            t_ms = int((time.monotonic() - float(sess["t0"])) * 1000.0)
            fname = f"f{seq:04d}_{t_ms:06d}.jpg"
            out_path = sess["frames_dir"] / fname
            if pix.save(str(out_path), "JPG", _JPEG_QUALITY):
                sess["frames"].append(
                    {
                        "seq": seq,
                        "t_ms": t_ms,
                        "file": f"frames/{fname}",
                        "trigger": trigger,
                        "w": pix.width(),
                        "h": pix.height(),
                    }
                )
        except Exception as exc:
            log_suppressed("fishing_mg_recorder.grab", exc)

    def _prune_old_sessions(self) -> None:
        if not self._root.is_dir():
            return
        try:
            dirs = sorted(
                (p for p in self._root.iterdir() if p.is_dir() and not p.name.startswith("_tmp_")),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            for old_d in dirs[_MAX_SESSIONS:]:
                shutil.rmtree(old_d, ignore_errors=True)
        except Exception as exc:
            log_suppressed("fishing_mg_recorder.prune", exc)
