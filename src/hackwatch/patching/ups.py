"""UPS patch decoder (forward direction only)."""

from __future__ import annotations

from pathlib import Path

from hackwatch.patching._common import check_footer, mapped, read_varint, write_checked
from hackwatch.patching.errors import PatchError


def apply_ups(source: Path, patch_path: Path, out: Path) -> None:
    patch = patch_path.read_bytes()
    if patch[:4] != b"UPS1":
        raise PatchError("not a UPS patch")
    with mapped(source) as src:
        _, target_crc = check_footer(patch, src)
        pos = 4
        source_size, pos = read_varint(patch, pos)
        target_size, pos = read_varint(patch, pos)
        if len(src) != source_size:
            raise PatchError("source size mismatch")
        target = bytearray(target_size)
        target[: min(source_size, target_size)] = src[: min(source_size, target_size)]
    out_pos = 0
    end = len(patch) - 12
    while pos < end:
        skip, pos = read_varint(patch, pos)
        out_pos += skip
        while True:
            x = patch[pos]
            pos += 1
            if x == 0:
                out_pos += 1
                break
            if out_pos < target_size:
                target[out_pos] ^= x
            out_pos += 1
    write_checked(out, target, target_crc)
