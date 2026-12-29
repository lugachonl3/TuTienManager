import base64
import ctypes
from ctypes import wintypes

_CRYPTPROTECT_UI_FORBIDDEN = 0x01
_PREFIX = "dpapi:"


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


def _bytes_to_blob(data: bytes) -> tuple[_DATA_BLOB, ctypes.Array]:
    buf = (ctypes.c_byte * len(data)).from_buffer_copy(data)
    blob = _DATA_BLOB(len(data), buf)
    return blob, buf


def encrypt_secret(plaintext: str) -> str:
    """Mã hóa chuỗi bí mật bằng Windows DPAPI (gắn chặt với tài khoản Windows hiện tại)."""
    if not plaintext:
        return ""
    raw = plaintext.encode("utf-8")
    in_blob, _keep = _bytes_to_blob(raw)
    out_blob = _DATA_BLOB()

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "TuTienManager",
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("Windows DPAPI CryptProtectData failed")

    try:
        encrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return _PREFIX + base64.b64encode(encrypted).decode("ascii")
    finally:
        kernel32.LocalFree(out_blob.pbData)


def decrypt_secret(token: str) -> str:
    """Giải mã chuỗi đã mã hóa bằng Windows DPAPI; trả về '' nếu rỗng hoặc không giải mã được."""
    if not token or not token.startswith(_PREFIX):
        return ""
    try:
        encrypted = base64.b64decode(token[len(_PREFIX) :])
    except Exception:
        return ""
    if not encrypted:
        return ""

    in_blob, _keep = _bytes_to_blob(encrypted)
    out_blob = _DATA_BLOB()

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        return ""

    try:
        raw = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        return raw.decode("utf-8", errors="ignore")
    finally:
        kernel32.LocalFree(out_blob.pbData)
