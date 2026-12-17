"""Run Legacy Patcher's core without its Tk window.

Usage: python -m hackwatch.legacy_driver PATCH_ZIP BASE_ROM OUT WORKDIR
       python -m hackwatch.legacy_driver --prefetch TOOLS_DIR

Legacy_Patcher (Unlicense) must be importable as `rom_patcher`. Its ctrtool/makerom come from
HACKWATCH_LEGACY_TOOLS, prefetched at image build so patching needs no downloads.
"""

from __future__ import annotations

import os
import shutil
import sys
import zipfile
from pathlib import Path

from hackwatch.patching.errors import PatchError
from hackwatch.patching.z3ds import decompress_z3ds, is_z3ds

TOOLS_ENV = "HACKWATCH_LEGACY_TOOLS"


def prepare_inputs(patch_zip: Path, base: Path, workdir: Path) -> tuple[Path, Path]:
    """Unpack the patches zip and get a plain .cci; returns (patch set dir, rom path)."""
    shutil.rmtree(workdir, ignore_errors=True)
    workdir.mkdir(parents=True)
    with zipfile.ZipFile(patch_zip) as z:
        z.extractall(workdir / "patches")
    manifests = list((workdir / "patches").rglob("_base_manifest.json"))
    if len(manifests) != 1:
        raise PatchError(f"expected one patch set in {patch_zip.name}, found {len(manifests)}")
    if is_z3ds(base):
        rom = workdir / "base.cci"
        decompress_z3ds(base, rom)
    else:
        rom = base
    return manifests[0].parent, rom


def _tools(tools_dir: Path) -> Path:
    from rom_patcher.tool_downloads import prepare_tools
    from rom_patcher.toolchain import get_platform_tools

    target = get_platform_tools()
    folder = tools_dir / "tools" / target.folder
    if not folder.is_dir():
        prepare_tools([target], tools_dir / "tools", tools_dir / "downloads")
    return folder


def build(patch_zip: Path, base: Path, out: Path, workdir: Path) -> None:
    from rom_patcher.archives import (
        find_patchsets_from_selection,
        match_patchsets_by_code,
        materialize_patchset,
    )
    from rom_patcher.config import CODE_BIN_RELPATH, CTRTOOL_NAME, MAKEROM_NAME
    from rom_patcher.patches import apply_patches_dir, build_patch_plan, prepare_base_validation
    from rom_patcher.rom_builder import capture_original_cci_card_info, run_makerom
    from rom_patcher.runtime import extract_from_rom, resolve_tool, unpack_romfs_bin

    def progress(done, total):
        pass

    try:
        patch_dir, rom = prepare_inputs(patch_zip, base, workdir)
        tools = _tools(Path(os.environ.get(TOOLS_ENV, workdir / "toolcache")))
        ctrtool, makerom = resolve_tool(tools, CTRTOOL_NAME), resolve_tool(tools, MAKEROM_NAME)
        sets = find_patchsets_from_selection(patch_dir)
        build_dir, stage = workdir / "build", workdir / "patchset"
        build_dir.mkdir()
        card = capture_original_cci_card_info(rom)
        romfs = extract_from_rom(ctrtool, rom, build_dir)
        if romfs.is_file():
            unpack_romfs_bin(ctrtool, romfs, build_dir / "romfs")
            romfs.unlink()
        matched, rejected = match_patchsets_by_code(sets, build_dir / Path(CODE_BIN_RELPATH))
        if not matched:
            raise PatchError(f"base ROM doesn't match the patch set: {rejected[:3]}")
        set_dir, rsf = matched[0]
        materialize_patchset(set_dir, stage)
        plan = build_patch_plan(stage, build_dir)
        state = prepare_base_validation(stage, build_dir, progress, plan)
        apply_patches_dir(stage, build_dir, progress, state)
        run_makerom(makerom, build_dir, stage / rsf, out, card, state, progress)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def main(argv: list[str]) -> int:
    if argv[:1] == ["--prefetch"]:
        _tools(Path(argv[1]))
        return 0
    patch_zip, base, out, workdir = map(Path, argv)
    build(patch_zip, base, out, workdir)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
