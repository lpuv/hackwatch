"""BPS patch decoder."""

from __future__ import annotations

from pathlib import Path

from hackwatch.patching._common import check_footer, mapped, read_varint, write_checked
from hackwatch.patching.errors import PatchError


def apply_bps(source: Path, patch_path: Path, out: Path) -> None:
    patch = patch_path.read_bytes()
    if patch[:4] != b"BPS1":
        raise PatchError("not a BPS patch")
    with mapped(source) as src:
        _, target_crc = check_footer(patch, src)
        pos = 4
        source_size, pos = read_varint(patch, pos)
        target_size, pos = read_varint(patch, pos)
        meta_size, pos = read_varint(patch, pos)
        pos += meta_size
        if len(src) != source_size:
            raise PatchError("source size mismatch")
        target = bytearray(target_size)
        out_pos = source_rel = target_rel = 0
        end = len(patch) - 12
        while pos < end:
            data, pos = read_varint(patch, pos)
            action, length = data & 3, (data >> 2) + 1
            if action == 0:  # source read
                target[out_pos : out_pos + length] = src[out_pos : out_pos + length]
            elif action == 1:  # target read
                target[out_pos : out_pos + length] = patch[pos : pos + length]
                pos += length
            else:
                offset, pos = read_varint(patch, pos)
                delta = -(offset >> 1) if offset & 1 else offset >> 1
                if action == 2:  # source copy
                    source_rel += delta
                    target[out_pos : out_pos + length] = src[source_rel : source_rel + length]
                    source_rel += length
                else:  # target copy, may overlap itself so go byte by byte
                    target_rel += delta
                    for i in range(length):
                        target[out_pos + i] = target[target_rel + i]
                    target_rel += length
            out_pos += length
    write_checked(out, target, target_crc)
