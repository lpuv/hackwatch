"""Swap the approved ROM into the synced library without losing saves."""

from __future__ import annotations

import logging
import os
import secrets
import shutil
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from hackwatch.config import Hack, Settings
from hackwatch.saves import (
    apply_renames,
    backup_saves,
    find_recent_files,
    find_save_files,
    plan_renames,
    recently_played,
    undo_renames,
)
from hackwatch.store import Pending, Store

log = logging.getLogger(__name__)

PLAYING = "Looks like you're playing. Save, close the game, then tap Update again."


@dataclass(slots=True)
class InstallResult:
    ok: bool
    message: str
    new_file: str | None = None


def rom_name(hack: Hack, version: str) -> str:
    return f"{hack.title} (v{version}).{hack.ext}"


def _find(folder: Path, name: str | None) -> Path | None:
    """The file in folder whose NFC name equals name (syncthing may have stored NFD)."""
    if not name or not folder.is_dir():
        return None
    wanted = unicodedata.normalize("NFC", name)
    for path in folder.iterdir():
        if unicodedata.normalize("NFC", path.name) == wanted:
            return path
    return None


def _copy_synced(src: Path, dest: Path) -> None:
    # syncthing always ignores .syncthing.*.tmp, so it never sends a half-written rom
    tmp = dest.with_name(f".syncthing.hackwatch-{secrets.token_hex(4)}.tmp")
    try:
        with open(src, "rb") as s, open(tmp, "wb") as d:
            shutil.copyfileobj(s, d, 4 * 1024 * 1024)
            d.flush()
            os.fsync(d.fileno())
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def install(
    pending: Pending, hack: Hack, settings: Settings, store: Store, now: float
) -> InstallResult:
    staged = Path(pending.staged_path or "")
    if not staged.is_file():
        return InstallResult(
            False, "The staged ROM is missing; it will be rebuilt at the next check."
        )

    folder = settings.roms_dir / hack.platform
    old_name = store.installed_file(hack.id) or hack.installed_file
    old_path = _find(folder, old_name)
    old_stem = Path(old_name).stem if old_name else None
    version = pending.versions[hack.chain[-1].id]
    new_name = rom_name(hack, version)
    new_path = folder / new_name

    # a save dir may be the rom folder itself (nds .sav beside the rom): never treat roms as saves
    rom_names = {unicodedata.normalize("NFC", n) for n in (old_name, new_name) if n}
    saves = [
        p
        for p in (find_save_files(old_stem, hack.saves) if old_stem else [])
        if unicodedata.normalize("NFC", p.name) not in rom_names
        and not (old_path is not None and p == old_path)
    ]
    if recently_played(saves + find_recent_files(hack.saves), settings.guard_minutes, now):
        return InstallResult(False, PLAYING)

    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
    backup_saves(saves, settings.data_dir / "save-backups" / hack.id / stamp)

    archived: Path | None = None
    renames: list[tuple[Path, Path]] = []
    created_new = False
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if old_path is not None:
            archived = settings.data_dir / "archive" / hack.id / old_path.name
            archived.parent.mkdir(parents=True, exist_ok=True)
            if old_path.name == new_name:
                # same file name: keep a copy, the new rom replaces it in place
                shutil.copy2(old_path, archived)
                archived = None
            else:
                shutil.move(old_path, archived)
        created_new = not new_path.exists()
        _copy_synced(staged, new_path)
        if old_stem and unicodedata.normalize("NFC", old_stem) != Path(new_name).stem:
            renames = plan_renames(saves, old_stem, Path(new_name).stem, hack.saves)
            apply_renames(renames)
    except Exception as exc:
        log.exception("install of %s failed, rolling back", hack.id)
        undo_renames(renames)
        if created_new:
            new_path.unlink(missing_ok=True)
        if archived is not None and archived.exists() and old_path is not None:
            shutil.move(archived, old_path)
        return InstallResult(False, f"Update failed and was rolled back: {exc}")

    store.set_installed(hack.id, pending.versions, new_name)
    shutil.rmtree(staged.parent, ignore_errors=True)
    return InstallResult(True, f"{hack.title} v{version} installed.", new_name)


def reconcile(store: Store, settings: Settings) -> None:
    """At startup: an install interrupted by a crash goes back to ready, temp files are removed."""
    for pending in store.open_pendings():
        if pending.status == "applying":
            store.set_status(
                pending.token,
                "ready",
                "The last install was interrupted. Check the library, then retry.",
            )
    if settings.roms_dir.is_dir():
        for tmp in settings.roms_dir.glob("*/.syncthing.hackwatch-*.tmp"):
            tmp.unlink(missing_ok=True)
