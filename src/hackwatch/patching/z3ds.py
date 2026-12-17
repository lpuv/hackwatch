"""Decompress Azahar's Z3DS container (.zcci/.zcia) back to the plain ROM."""

from __future__ import annotations

import struct
from pathlib import Path

import zstandard

from hackwatch.patching.errors import PatchError

MAGIC = b"Z3DS"


def is_z3ds(path: Path) -> bool:
    with open(path, "rb") as f:
        return f.read(4) == MAGIC


def decompress_z3ds(source: Path, out: Path) -> None:
    with open(source, "rb") as f:
        header = f.read(0x20)
        if header[:4] != MAGIC:
            raise PatchError(f"{source.name} is not a Z3DS file")
        header_size = struct.unpack_from("<H", header, 0x0A)[0]
        meta_size = struct.unpack_from("<I", header, 0x0C)[0]
        expected = struct.unpack_from("<Q", header, 0x18)[0]
        f.seek(header_size + meta_size)
        reader = zstandard.ZstdDecompressor().stream_reader(f, read_across_frames=True)
        written = 0
        with open(out, "wb") as o:
            while chunk := reader.read(1 << 22):
                o.write(chunk)
                written += len(chunk)
    if written != expected:
        out.unlink(missing_ok=True)
        raise PatchError(f"Z3DS size mismatch: got {written}, header says {expected}")
