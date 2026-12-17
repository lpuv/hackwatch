"""IPS patch decoder. IPS has no checksums, so callers verify CRCs themselves."""

from __future__ import annotations

from pathlib import Path

from hackwatch.patching.errors import PatchError


def apply_ips(source: Path, patch_path: Path, out: Path) -> None:
    patch = patch_path.read_bytes()
    if patch[:5] != b"PATCH":
        raise PatchError("not an IPS patch")
    target = bytearray(source.read_bytes())
    pos = 5
    while True:
        if pos + 3 > len(patch):
            raise PatchError("IPS patch ends without EOF marker")
        if patch[pos : pos + 3] == b"EOF":
            pos += 3
            break
        offset = int.from_bytes(patch[pos : pos + 3], "big")
        size = int.from_bytes(patch[pos + 3 : pos + 5], "big")
        pos += 5
        if size == 0:  # run-length record
            size = int.from_bytes(patch[pos : pos + 2], "big")
            data = patch[pos + 2 : pos + 3] * size
            pos += 3
        else:
            data = patch[pos : pos + size]
            pos += size
        if offset + size > len(target):
            target.extend(bytes(offset + size - len(target)))
        target[offset : offset + size] = data
    if pos + 3 <= len(patch):  # optional truncate extension
        del target[int.from_bytes(patch[pos : pos + 3], "big") :]
    out.write_bytes(target)
