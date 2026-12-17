"""Tiny patch encoders, only good enough to round-trip test fixtures."""

from __future__ import annotations

import struct
import zlib


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        x = n & 0x7F
        n >>= 7
        if n == 0:
            out.append(0x80 | x)
            return bytes(out)
        out.append(x)
        n -= 1


def _runs(src: bytes, dst: bytes):
    """Yield (same, start, end) runs where dst matches src at the same offset."""
    i = 0
    while i < len(dst):
        same = i < len(src) and src[i] == dst[i]
        j = i
        while j < len(dst) and (j < len(src) and src[j] == dst[j]) == same:
            j += 1
        yield same, i, j
        i = j


def _footer(body: bytes, src: bytes, dst: bytes) -> bytes:
    body += struct.pack("<II", zlib.crc32(src), zlib.crc32(dst))
    return body + struct.pack("<I", zlib.crc32(body))


def make_bps(src: bytes, dst: bytes) -> bytes:
    body = bytearray(b"BPS1" + _varint(len(src)) + _varint(len(dst)) + _varint(0))
    for same, start, end in _runs(src, dst):
        length = end - start
        body += _varint(((length - 1) << 2) | (0 if same else 1))
        if not same:
            body += dst[start:end]
    return _footer(bytes(body), src, dst)


def make_ups(src: bytes, dst: bytes) -> bytes:
    body = bytearray(b"UPS1" + _varint(len(src)) + _varint(len(dst)))
    padded = src.ljust(len(dst), b"\0")
    pos = 0
    for same, start, end in _runs(padded, dst):
        if same:
            continue
        body += _varint(start - pos)
        body += bytes(a ^ b for a, b in zip(padded[start:end], dst[start:end])) + b"\0"
        pos = end + 1
    return _footer(bytes(body), src, dst)


def make_ips(src: bytes, dst: bytes) -> bytes:
    out = bytearray(b"PATCH")
    for same, start, end in _runs(src, dst):
        if same:
            continue
        for chunk in range(start, end, 0xFFFF):
            data = dst[chunk : min(end, chunk + 0xFFFF)]
            out += chunk.to_bytes(3, "big") + len(data).to_bytes(2, "big") + data
    return bytes(out + b"EOF")
