"""Helpers shared by the BPS and UPS decoders."""

from __future__ import annotations

import mmap
import struct
import zlib
from contextlib import contextmanager
from pathlib import Path

from hackwatch.patching.errors import PatchError


def read_varint(data: bytes | memoryview, pos: int) -> tuple[int, int]:
    value, shift = 0, 1
    while True:
        x = data[pos]
        pos += 1
        value += (x & 0x7F) * shift
        if x & 0x80:
            return value, pos
        shift <<= 7
        value += shift


def check_footer(patch: bytes, source: bytes | mmap.mmap) -> tuple[int, int]:
    """Validate patch and source CRCs; returns (source_crc, target_crc)."""
    source_crc, target_crc, patch_crc = struct.unpack_from("<III", patch, len(patch) - 12)
    if zlib.crc32(patch[:-4]) != patch_crc:
        raise PatchError("patch CRC mismatch: the patch file is damaged")
    if zlib.crc32(source) != source_crc:
        raise PatchError("source CRC mismatch: wrong base ROM for this patch")
    return source_crc, target_crc


@contextmanager
def mapped(path: Path):
    with open(path, "rb") as f:
        if f.seek(0, 2) == 0:
            yield b""
            return
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
            yield m


def write_checked(out: Path, data: bytearray, target_crc: int) -> None:
    if zlib.crc32(data) != target_crc:
        raise PatchError("target CRC mismatch after patching")
    out.write_bytes(data)
