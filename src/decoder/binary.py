"""Low-level ZigZag / Varint & 0xDE batch container primitives."""
from __future__ import annotations

from typing import List, Optional, Tuple


def _read_varint(buf: bytes, off: int):
    val = 0
    shift = 0
    n = len(buf)
    while off < n:
        b = buf[off]
        off += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, off
        shift += 7
    return None, off


def _zigzag_decode(v: int) -> int:
    return (v >> 1) ^ -(v & 1)


def encode_zigzag_varint(val: int) -> bytes:
    """Mã hóa số nguyên có dấu thành ZigZag + Varint (định dạng gốc của Bát Hoang Lục)."""
    zz = (val << 1) ^ (val >> 63) if val < 0 else (val << 1)
    out = bytearray()
    while True:
        b = zz & 0x7F
        zz >>= 7
        if zz:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def unpack_0xde(raw: bytes) -> List[bytes]:
    """Bung gói gộp 0xde thành danh sách các gói con độc lập [zigzag_varint(len)][payload]."""
    if not raw or raw[0] != 0xDE:
        return []
    subs: List[bytes] = []
    off = 1
    n = len(raw)
    while off < n:
        v, off2 = _read_varint(raw, off)
        if v is None:
            break
        sub_len = v >> 1
        if sub_len <= 0 or off2 + sub_len > n:
            break
        subs.append(raw[off2 : off2 + sub_len])
        off = off2 + sub_len
    return subs

