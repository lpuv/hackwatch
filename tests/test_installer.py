import os
import time

from conftest import bps_step, make_hack
from hackwatch.installer import install


def setup_install(settings, store, *, save_age=3600, old="Pokémon Monomyth.gba"):
    hack = make_hack(settings, [bps_step("monomyth")], installed_file=old)
    gba = settings.roms_dir / "gba"
    gba.mkdir(parents=True)
    (gba / old).write_bytes(b"old rom")
    mgba = hack.saves[0].path
    save = mgba / (old.rsplit(".", 1)[0] + ".srm")
    save.write_bytes(b"my save")
    then = time.time() - save_age
    os.utime(save, (then, then))
    staged = settings.data_dir / "staging" / hack.id / "abc" / "staged.gba"
    staged.parent.mkdir(parents=True)
    staged.write_bytes(b"new rom")
    pending, _ = store.upsert_pending(hack.id, {"monomyth": "1.1"}, staged_path=str(staged))
    store.claim_for_apply(pending.token)
    return hack, pending, gba, mgba


def test_install_renames_saves_and_archives(settings, store):
    hack, pending, gba, mgba = setup_install(settings, store)
    result = install(pending, hack, settings, store, now=time.time())
    assert result.ok, result.message
    assert sorted(p.name for p in gba.iterdir()) == ["Pokémon Monomyth (v1.1).gba"]
    assert (gba / "Pokémon Monomyth (v1.1).gba").read_bytes() == b"new rom"
    assert (mgba / "Pokémon Monomyth (v1.1).srm").read_bytes() == b"my save"
    assert (settings.data_dir / "archive" / "monomyth" / "Pokémon Monomyth.gba").exists()
    backups = list((settings.data_dir / "save-backups" / "monomyth").rglob("*.srm"))
    assert [b.name for b in backups] == ["Pokémon Monomyth.srm"]
    assert store.installed_file("monomyth") == "Pokémon Monomyth (v1.1).gba"
    assert store.installed_versions("monomyth") == {"monomyth": "1.1"}


def test_install_refuses_when_recently_played(settings, store):
    hack, pending, gba, mgba = setup_install(settings, store, save_age=60)
    result = install(pending, hack, settings, store, now=time.time())
    assert not result.ok
    assert "Looks like you're playing" in result.message
    assert sorted(p.name for p in gba.iterdir()) == ["Pokémon Monomyth.gba"]
    assert sorted(p.name for p in mgba.iterdir()) == ["Pokémon Monomyth.srm"]


def test_install_rolls_back_on_failure(settings, store, monkeypatch):
    hack, pending, gba, mgba = setup_install(settings, store)

    def boom(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr("hackwatch.installer.os.replace", boom)
    result = install(pending, hack, settings, store, now=time.time())
    assert not result.ok
    assert "disk full" in result.message
    assert sorted(p.name for p in gba.iterdir()) == ["Pokémon Monomyth.gba"]
    assert (gba / "Pokémon Monomyth.gba").read_bytes() == b"old rom"
    assert sorted(p.name for p in mgba.iterdir()) == ["Pokémon Monomyth.srm"]


def test_install_with_nothing_installed_yet(settings, store):
    hack, pending, gba, _ = setup_install(settings, store)
    (gba / "Pokémon Monomyth.gba").unlink()
    hack.installed_file = None
    result = install(pending, hack, settings, store, now=time.time())
    assert result.ok, result.message
    assert sorted(p.name for p in gba.iterdir()) == ["Pokémon Monomyth (v1.1).gba"]


def test_install_missing_staged_file_fails_cleanly(settings, store):
    hack, pending, gba, _ = setup_install(settings, store)
    os.unlink(pending.staged_path)
    result = install(pending, hack, settings, store, now=time.time())
    assert not result.ok
    assert (gba / "Pokémon Monomyth.gba").exists()


def test_install_when_save_folder_is_the_rom_folder(settings, store):
    from hackwatch.config import SaveDir

    hack, pending, gba, _ = setup_install(settings, store)
    hack.saves.append(SaveDir(gba, True))
    (gba / "Pokémon Monomyth.sav").write_bytes(b"save beside rom")
    then = time.time() - 3600
    os.utime(gba / "Pokémon Monomyth.sav", (then, then))
    result = install(pending, hack, settings, store, now=time.time())
    assert result.ok, result.message
    assert sorted(p.name for p in gba.iterdir()) == [
        "Pokémon Monomyth (v1.1).gba",
        "Pokémon Monomyth (v1.1).sav",
    ]
    backups = sorted(p.name for p in (settings.data_dir / "save-backups").rglob("*") if p.is_file())
    assert "Pokémon Monomyth.gba" not in backups


def test_install_same_name_keeps_saves(settings, store):
    hack, pending, gba, mgba = setup_install(settings, store, old="Pokémon Monomyth (v1.1).gba")
    result = install(pending, hack, settings, store, now=time.time())
    assert result.ok, result.message
    assert (gba / "Pokémon Monomyth (v1.1).gba").read_bytes() == b"new rom"
    assert (mgba / "Pokémon Monomyth (v1.1).srm").read_bytes() == b"my save"
    archived = settings.data_dir / "archive" / "monomyth" / "Pokémon Monomyth (v1.1).gba"
    assert archived.read_bytes() == b"old rom"
