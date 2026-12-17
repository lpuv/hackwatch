import io
import json
import random
import shutil
import struct
import subprocess
import zipfile

import pytest
import zstandard

from hackwatch.legacy_driver import prepare_inputs
from hackwatch.patching import PatchError, apply_patch
from hackwatch.patching.z3ds import decompress_z3ds, is_z3ds
from patchgen import make_bps, make_ips, make_ups


def _pair(grow: bool):
    rng = random.Random(1)
    src = bytes(rng.randrange(256) for _ in range(4096))
    dst = bytearray(src)
    for offset in (10, 1000, 3000):
        dst[offset : offset + 20] = bytes(rng.randrange(256) for _ in range(20))
    if grow:
        dst += bytes(rng.randrange(256) for _ in range(100))
    return src, bytes(dst)


@pytest.mark.parametrize(
    ("kind", "encode"), [("bps", make_bps), ("ups", make_ups), ("ips", make_ips)]
)
def test_roundtrip(tmp_path, kind, encode):
    src, dst = _pair(grow=True)
    (tmp_path / "src").write_bytes(src)
    (tmp_path / "patch").write_bytes(encode(src, dst))
    apply_patch(kind, tmp_path / "src", tmp_path / "patch", tmp_path / "out")
    assert (tmp_path / "out").read_bytes() == dst


def test_bps_wrong_source_raises(tmp_path):
    src, dst = _pair(grow=False)
    (tmp_path / "patch").write_bytes(make_bps(src, dst))
    bad = bytearray(src)
    bad[0] ^= 0xFF
    (tmp_path / "src").write_bytes(bad)
    with pytest.raises(PatchError, match="source CRC"):
        apply_patch("bps", tmp_path / "src", tmp_path / "patch", tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_bps_target_copy(tmp_path):
    # TargetRead "AB" then TargetCopy 4 bytes from relative offset 0 -> "ABABAB"
    import zlib

    body = b"BPS1" + bytes([0x80, 0x86, 0x80]) + bytes([0x85]) + b"AB" + bytes([0x8F, 0x80])
    body += struct.pack("<II", zlib.crc32(b""), zlib.crc32(b"ABABAB"))
    body += struct.pack("<I", zlib.crc32(body))
    (tmp_path / "src").write_bytes(b"")
    (tmp_path / "patch").write_bytes(body)
    apply_patch("bps", tmp_path / "src", tmp_path / "patch", tmp_path / "out")
    assert (tmp_path / "out").read_bytes() == b"ABABAB"


@pytest.mark.skipif(shutil.which("xdelta3") is None, reason="xdelta3 not installed")
def test_xdelta_roundtrip(tmp_path):
    src, dst = _pair(grow=True)
    (tmp_path / "src").write_bytes(src)
    (tmp_path / "dst").write_bytes(dst)
    subprocess.run(
        ["xdelta3", "-e", "-s", tmp_path / "src", tmp_path / "dst", tmp_path / "patch"], check=True
    )
    apply_patch("xdelta", tmp_path / "src", tmp_path / "patch", tmp_path / "out")
    assert (tmp_path / "out").read_bytes() == dst


def _z3ds(payload: bytes) -> bytes:
    frames = b"".join(
        zstandard.ZstdCompressor().compress(payload[i : i + 1000])
        for i in range(0, len(payload), 1000)
    )
    header = bytearray(0x20)
    header[0:8] = b"Z3DSNCSD"
    header[8] = 1
    struct.pack_into("<H", header, 0x0A, 0x20)
    struct.pack_into("<I", header, 0x0C, 0x80)
    struct.pack_into("<Q", header, 0x10, len(frames))
    struct.pack_into("<Q", header, 0x18, len(payload))
    return bytes(header) + bytes(0x80) + frames


def test_z3ds_decompress(tmp_path):
    payload = bytes(range(256)) * 20
    (tmp_path / "game.zcci").write_bytes(_z3ds(payload))
    assert is_z3ds(tmp_path / "game.zcci")
    decompress_z3ds(tmp_path / "game.zcci", tmp_path / "game.cci")
    assert (tmp_path / "game.cci").read_bytes() == payload


def test_legacy_prepare_inputs_unpacks_zip_and_z3ds(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("x_legacy_patches/_base_manifest.json", json.dumps({"files": []}))
        z.writestr("x_legacy_patches/PokemonX.rsf", "rsf")
    (tmp_path / "patches.zip").write_bytes(buf.getvalue())
    payload = b"NCSD" * 512
    (tmp_path / "base.zcci").write_bytes(_z3ds(payload))
    patch_dir, rom = prepare_inputs(
        tmp_path / "patches.zip", tmp_path / "base.zcci", tmp_path / "work"
    )
    assert (patch_dir / "_base_manifest.json").is_file()
    assert rom.read_bytes() == payload


def test_z3ds_compress_roundtrip_and_seek_table(tmp_path):
    from hackwatch.patching.z3ds import FRAME_SIZE, compress_z3ds

    payload = (b"NCSD" * 64 + bytes(range(256))) * 3000  # a bit over 2 frames
    rom = tmp_path / "game.3ds"
    rom.write_bytes(bytes(0x100) + payload)
    compress_z3ds(rom, tmp_path / "game.zcci")
    data = (tmp_path / "game.zcci").read_bytes()
    assert data[:8] == b"Z3DSNCSD"
    header_size, meta_size = struct.unpack_from("<HI", data, 0x0A)
    compressed, uncompressed = struct.unpack_from("<QQ", data, 0x10)
    assert (header_size, meta_size % 0x10) == (0x20, 0)
    assert compressed == len(data) - header_size - meta_size
    assert uncompressed == rom.stat().st_size
    frames, descriptor, magic = struct.unpack_from("<IBI", data, len(data) - 9)
    assert magic == 0x8F92EAB1 and descriptor == 0
    assert frames == -(-uncompressed // FRAME_SIZE)
    decompress_z3ds(tmp_path / "game.zcci", tmp_path / "back.3ds")
    assert (tmp_path / "back.3ds").read_bytes() == rom.read_bytes()


def test_truncated_bps_is_patch_error(tmp_path):
    src, dst = _pair(grow=False)
    patch = make_bps(src, dst)
    (tmp_path / "src").write_bytes(src)
    (tmp_path / "patch").write_bytes(patch[:20])
    with pytest.raises(PatchError):
        apply_patch("bps", tmp_path / "src", tmp_path / "patch", tmp_path / "out")


def test_z3ds_metadata_ends_with_full_item_header():
    from hackwatch.patching.z3ds import _metadata

    for pad in range(40):
        meta = _metadata({"compressor": "x" * pad})
        end = meta.rstrip(b"\x00")
        assert len(meta) % 0x10 == 0
        assert len(meta) - len(end) >= 4
