"""Swap the approved ROM into the library without losing saves."""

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
    backup_saves,
    find_recent_files,
    find_save_files,
    recently_played,
)
from hackwatch.store import Pending, Store

log = logging.getLogger(__name__)

PLAYING = "Looks like you're playing. Save, close the game, then tap Update again."


@dataclass(slots=True)
class InstallResult:
    ok: bool
    message: str
    new_file: str | None = None


def rom_name(hack: Hack, installed: str | None) -> str:
    """The installed file's name, whatever the version: RomM, Amber and saves all follow it."""
    return f"{Path(installed).stem if installed else hack.title}.{hack.ext}"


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
    # syncthing always ignores .syncthing.*.tmp, if the library is synced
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
    version = pending.versions[hack.chain[-1].id]
    # the name on disk wins: its accents may be stored differently (NFD)
    new_name = rom_name(hack, old_path.name if old_path else old_name)
    new_path = folder / new_name

    # a save dir may be the rom folder itself (nds .sav beside the rom): never treat roms as saves
    rom_names = {unicodedata.normalize("NFC", n) for n in (old_name, new_name) if n}
    saves = [
        p
        for p in (find_save_files(Path(old_name).stem, hack.saves) if old_name else [])
        if unicodedata.normalize("NFC", p.name) not in rom_names
        and not (old_path is not None and p == old_path)
    ]
    if recently_played(saves + find_recent_files(hack.saves), settings.guard_minutes, now):
        return InstallResult(False, PLAYING)

    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now))
    backup_saves(saves, settings.data_dir / "save-backups" / hack.id / stamp)

    created_new = False
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if old_path is not None:
            # every version has the same file name, so each gets its own folder
            archived = settings.data_dir / "archive" / hack.id / stamp / old_path.name
            archived.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(old_path, archived)
        created_new = not new_path.exists()
        _copy_synced(staged, new_path)
        if old_path is not None and old_path != new_path:
            old_path.unlink()  # same name, different extension
    except Exception as exc:
        log.exception("install of %s failed, rolling back", hack.id)
        if created_new:
            new_path.unlink(missing_ok=True)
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
