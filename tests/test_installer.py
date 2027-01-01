import os
import time
import unicodedata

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


def test_install_keeps_names_and_archives(settings, store):
    hack, pending, gba, mgba = setup_install(settings, store)
    result = install(pending, hack, settings, store, now=time.time())
    assert result.ok, result.message
    assert sorted(p.name for p in gba.iterdir()) == ["Pokémon Monomyth.gba"]
    assert (gba / "Pokémon Monomyth.gba").read_bytes() == b"new rom"
    assert (mgba / "Pokémon Monomyth.srm").read_bytes() == b"my save"
    archived = list((settings.data_dir / "archive" / "monomyth").rglob("*.gba"))
    assert [(a.name, a.read_bytes()) for a in archived] == [("Pokémon Monomyth.gba", b"old rom")]
    backups = list((settings.data_dir / "save-backups" / "monomyth").rglob("*.srm"))
    assert [b.name for b in backups] == ["Pokémon Monomyth.srm"]
    assert store.installed_file("monomyth") == "Pokémon Monomyth.gba"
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
    assert sorted(p.name for p in gba.iterdir()) == ["Pokémon Monomyth.gba"]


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
        "Pokémon Monomyth.gba",
        "Pokémon Monomyth.sav",
    ]
    backups = sorted(p.name for p in (settings.data_dir / "save-backups").rglob("*") if p.is_file())
    assert "Pokémon Monomyth.gba" not in backups


def test_old_version_in_the_name_stays(settings, store):
    hack, pending, gba, mgba = setup_install(settings, store, old="Pokémon Monomyth (v1.0).gba")
    result = install(pending, hack, settings, store, now=time.time())
    assert result.ok, result.message
    assert [p.name for p in gba.iterdir()] == ["Pokémon Monomyth (v1.0).gba"]
    assert (gba / "Pokémon Monomyth (v1.0).gba").read_bytes() == b"new rom"
    assert [p.name for p in mgba.iterdir()] == ["Pokémon Monomyth (v1.0).srm"]


def test_second_update_keeps_both_archives(settings, store):
    hack, pending, gba, _ = setup_install(settings, store)
    assert install(pending, hack, settings, store, now=time.time()).ok
    staged = settings.data_dir / "staging" / hack.id / "def" / "staged.gba"
    staged.parent.mkdir(parents=True)
    staged.write_bytes(b"newer rom")
    pending, _ = store.upsert_pending(hack.id, {"monomyth": "1.2"}, staged_path=str(staged))
    assert install(pending, hack, settings, store, now=time.time() + 60).ok
    assert [p.read_bytes() for p in gba.iterdir()] == [b"newer rom"]
    archived = (settings.data_dir / "archive" / "monomyth").rglob("*.gba")
    assert sorted(a.read_bytes() for a in archived) == [b"new rom", b"old rom"]


def test_changed_extension_replaces_the_old_file(settings, store):
    hack, pending, gba, _ = setup_install(settings, store)
    hack.ext = "zip"
    assert install(pending, hack, settings, store, now=time.time()).ok
    assert [p.name for p in gba.iterdir()] == ["Pokémon Monomyth.zip"]


def test_nfd_name_on_disk_is_not_duplicated(settings, store):
    nfd = unicodedata.normalize("NFD", "Pokémon Monomyth.gba")
    hack, pending, gba, _ = setup_install(settings, store, old=nfd)
    hack.installed_file = unicodedata.normalize("NFC", nfd)
    assert install(pending, hack, settings, store, now=time.time()).ok
    assert [(p.name, p.read_bytes()) for p in gba.iterdir()] == [(nfd, b"new rom")]
