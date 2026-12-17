import os
import time
import unicodedata
from pathlib import Path

import pytest

from hackwatch.config import SaveDir
from hackwatch.saves import (
    apply_renames,
    backup_saves,
    find_save_files,
    plan_renames,
    recently_played,
    undo_renames,
)

STEM = "Pokémon Unbound (v2.1.1.1)"


def touch(path: Path, age: float = 3600) -> Path:
    path.write_bytes(b"save")
    then = time.time() - age
    os.utime(path, (then, then))
    return path


def test_find_matches_suffixes(tmp_path):
    for name in [f"{STEM}.srm", f"{STEM}.srm.bak", f"{STEM}.state.auto"]:
        touch(tmp_path / name)
    touch(tmp_path / "Pokémon Unbound (v2.1.1.10).srm")
    touch(tmp_path / "Apotris.srm")
    found = sorted(p.name for p in find_save_files(STEM, [SaveDir(tmp_path, True)]))
    assert found == [f"{STEM}.srm", f"{STEM}.srm.bak", f"{STEM}.state.auto"]


def test_find_nfd_on_disk(tmp_path):
    touch(tmp_path / unicodedata.normalize("NFD", f"{STEM}.srm"))
    assert len(find_save_files(unicodedata.normalize("NFC", STEM), [SaveDir(tmp_path, True)])) == 1


def test_find_missing_dir_is_empty(tmp_path):
    assert find_save_files(STEM, [SaveDir(tmp_path / "nope", True)]) == []


def test_recently_played(tmp_path):
    now = time.time()
    fresh = touch(tmp_path / "a.srm", age=60)
    old = touch(tmp_path / "b.srm", age=3600)
    assert recently_played([fresh], 15, now)
    assert not recently_played([old], 15, now)


def test_backup_copies(tmp_path):
    src = tmp_path / "saves"
    src.mkdir()
    save = touch(src / f"{STEM}.srm")
    copies = backup_saves([save], tmp_path / "backup")
    assert [c.name for c in copies] == [save.name]
    assert save.exists()


def test_rename_skips_non_rename_dirs(tmp_path):
    keep = tmp_path / "azahar"
    keep.mkdir()
    save = touch(keep / f"{STEM}.sav")
    dirs = [SaveDir(keep, False)]
    assert plan_renames([save], STEM, "New", dirs) == []


def test_rename_and_undo(tmp_path):
    files = [touch(tmp_path / f"{STEM}.srm"), touch(tmp_path / f"{STEM}.state.auto")]
    pairs = plan_renames(files, STEM, "Pokémon Unbound (v2.2)", [SaveDir(tmp_path, True)])
    apply_renames(pairs)
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "Pokémon Unbound (v2.2).srm",
        "Pokémon Unbound (v2.2).state.auto",
    ]
    undo_renames(pairs)
    assert sorted(p.name for p in tmp_path.iterdir()) == [f"{STEM}.srm", f"{STEM}.state.auto"]


def test_rename_target_exists_raises(tmp_path):
    save = touch(tmp_path / f"{STEM}.srm")
    touch(tmp_path / "New.srm")
    with pytest.raises(FileExistsError):
        plan_renames([save], STEM, "New", [SaveDir(tmp_path, True)])


def test_find_recent_files_only_from_non_rename_dirs(tmp_path):
    from hackwatch.saves import find_recent_files

    title = tmp_path / "title" / "data"
    title.mkdir(parents=True)
    save = touch(title / "main", age=30)
    other = tmp_path / "mgba"
    other.mkdir()
    touch(other / "x.srm")
    files = find_recent_files([SaveDir(tmp_path / "title", False), SaveDir(other, True)])
    assert files == [save]
