"""Streaming file digests."""

from __future__ import annotations

import hashlib
import zlib
from dataclasses import dataclass
from pathlib import Path

BLOCK = 4 * 1024 * 1024


@dataclass(slots=True, frozen=True)
class Digests:
    crc32: str
    sha1: str
    sha256: str


def file_digests(path: Path) -> Digests:
    crc = 0
    sha1 = hashlib.sha1()
    sha256 = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(BLOCK):
            crc = zlib.crc32(block, crc)
            sha1.update(block)
            sha256.update(block)
    return Digests(f"{crc:08X}", sha1.hexdigest(), sha256.hexdigest())


def file_crc32(path: Path) -> str:
    crc = 0
    with open(path, "rb") as f:
        while block := f.read(BLOCK):
            crc = zlib.crc32(block, crc)
    return f"{crc:08X}"
