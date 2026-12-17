"""Azahar's Z3DS container (.zcci): a small header, metadata, then seekable zstd frames."""

from __future__ import annotations

import struct
from pathlib import Path

import zstandard

from hackwatch.patching.errors import PatchError

MAGIC = b"Z3DS"
# azahar writes 256 KiB frames and lists them in a seekable-format table at the end
FRAME_SIZE = 256 * 1024
_SKIPPABLE_MAGIC = 0x184D2A5E
_SEEKABLE_MAGIC = 0x8F92EAB1
_HEADER_SIZE = 0x20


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


def _metadata(items: dict[str, str]) -> bytes:
    out = bytearray(b"\x01")
    for name, value in items.items():
        data = value.encode()
        out += struct.pack("<BBH", 1, len(name), len(data)) + name.encode() + data
    out += bytes(4)  # END item: a full zeroed item header
    return bytes(out.ljust(-(-len(out) // 0x10) * 0x10, b"\x00"))


def compress_z3ds(source: Path, out: Path, frame_size: int = FRAME_SIZE) -> None:
    """Write source (a plain .3ds/.cci) as a Z3DS file Azahar can open."""
    with open(source, "rb") as f:
        f.seek(0x100)
        underlying = f.read(4)
    if underlying not in (b"NCSD", b"NCCH"):
        raise PatchError(f"{source.name} is not a 3DS cartridge image")
    from datetime import UTC, datetime

    from hackwatch import __version__

    meta = _metadata(
        {
            "compressor": f"hackwatch {__version__}",
            "date": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "maxframesize": str(frame_size),
        }
    )
    compressor = zstandard.ZstdCompressor(level=3, write_content_size=False)
    table = bytearray()
    frames = compressed = uncompressed = 0
    try:
        with open(source, "rb") as f, open(out, "wb") as o:
            o.write(bytes(_HEADER_SIZE) + meta)
            while block := f.read(frame_size):
                frame = compressor.compress(block)
                o.write(frame)
                table += struct.pack("<II", len(frame), len(block))
                frames += 1
                compressed += len(frame)
                uncompressed += len(block)
            footer = struct.pack("<IBI", frames, 0, _SEEKABLE_MAGIC)
            skippable = struct.pack("<II", _SKIPPABLE_MAGIC, len(table) + len(footer))
            o.write(skippable + table + footer)
            compressed += len(skippable) + len(table) + len(footer)
            header = (
                MAGIC
                + underlying
                + struct.pack("<BBHIQQ", 1, 0, _HEADER_SIZE, len(meta), compressed, uncompressed)
            )
            o.seek(0)
            o.write(header)
    except BaseException:
        out.unlink(missing_ok=True)
        raise
