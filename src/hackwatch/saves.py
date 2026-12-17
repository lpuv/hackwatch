"""Find, guard, back up and rename an emulator's save files for one ROM."""

from __future__ import annotations

import shutil
import unicodedata
from pathlib import Path

from hackwatch.config import SaveDir


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def find_save_files(stem: str, dirs: list[SaveDir]) -> list[Path]:
    """Files named stem or stem.<anything> (.srm, .srm.bak, .state.auto...) in each dir."""
    stem = _nfc(stem)
    found = []
    for save_dir in dirs:
        if not save_dir.path.is_dir():
            continue
        for path in save_dir.path.iterdir():
            name = _nfc(path.name)
            if path.is_file() and (name == stem or name.startswith(stem + ".")):
                found.append(path)
    return sorted(found)


def find_recent_files(dirs: list[SaveDir]) -> list[Path]:
    """Every file under dirs that don't follow the ROM name (azahar keys saves by title id)."""
    return [
        p
        for d in dirs
        if not d.rename and d.path.is_dir()
        for p in d.path.rglob("*")
        if p.is_file()
    ]


def recently_played(files: list[Path], minutes: int, now: float) -> bool:
    cutoff = now - minutes * 60
    return any(path.stat().st_mtime >= cutoff for path in files if path.exists())


def backup_saves(files: list[Path], dest_dir: Path) -> list[Path]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    copies = []
    for path in files:
        # same name from two dirs (mGBA saves vs states) can't collide: suffixes differ,
        # but prefix the parent name anyway so a backup never overwrites another
        target = dest_dir / path.name
        if target.exists():
            target = dest_dir / f"{path.parent.name}-{path.name}"
        shutil.copy2(path, target)
        copies.append(target)
    return copies


def plan_renames(
    files: list[Path], old_stem: str, new_stem: str, dirs: list[SaveDir]
) -> list[tuple[Path, Path]]:
    renamable = {d.path.resolve() for d in dirs if d.rename}
    old_stem = _nfc(old_stem)
    pairs = []
    for path in files:
        if path.parent.resolve() not in renamable:
            continue
        target = path.with_name(_nfc(new_stem) + _nfc(path.name)[len(old_stem) :])
        if target.exists():
            raise FileExistsError(f"{target} already exists")
        pairs.append((path, target))
    return pairs


def apply_renames(pairs: list[tuple[Path, Path]]) -> None:
    done = []
    try:
        for old, new in pairs:
            old.rename(new)
            done.append((old, new))
    except BaseException:
        undo_renames(done)
        raise


def undo_renames(pairs: list[tuple[Path, Path]]) -> None:
    for old, new in reversed(pairs):
        if new.exists() and not old.exists():
            new.rename(old)
