from hackwatch.store import Store


def test_upsert_pending_idempotent(tmp_path):
    store = Store(tmp_path / "db.sqlite")
    first, created = store.upsert_pending("bb2", {"definitive": "1.1.0.5"}, status="ready")
    again, created_again = store.upsert_pending("bb2", {"definitive": "1.1.0.5"}, status="ready")
    assert created and not created_again
    assert first.token == again.token
    assert len(store.open_pendings()) == 1


def test_new_version_supersedes_old_pending(tmp_path):
    store = Store(tmp_path / "db.sqlite")
    old, _ = store.upsert_pending("bb2", {"definitive": "1.1.0.5"}, status="ready")
    new, created = store.upsert_pending("bb2", {"definitive": "1.1.0.6"}, status="ready")
    assert created
    assert [p.token for p in store.open_pendings()] == [new.token]
    assert store.get_pending(old.token).status == "superseded"


def test_claim_once(tmp_path):
    store = Store(tmp_path / "db.sqlite")
    pending, _ = store.upsert_pending("bb2", {"definitive": "1.1.0.5"}, status="ready")
    assert store.claim_for_apply(pending.token)
    assert not store.claim_for_apply(pending.token)


def test_failure_streak_notifies_once(tmp_path):
    store = Store(tmp_path / "db.sqlite")
    results = [store.record_failure("odyssey", "odyssey", "HTTP 503") for _ in range(3)]
    assert results == [True, False, False]
    store.clear_failure("odyssey", "odyssey")
    assert store.record_failure("odyssey", "odyssey", "HTTP 503")


def test_skip(tmp_path):
    store = Store(tmp_path / "db.sqlite")
    store.skip("unbound", {"unbound": "2.2"})
    assert store.is_skipped("unbound", {"unbound": "2.2"})
    assert not store.is_skipped("unbound", {"unbound": "2.3"})


def test_seed_only_once(tmp_path):
    store = Store(tmp_path / "db.sqlite")
    store.seed("unbound", {"unbound": "2.1.1.1"}, "Unbound (v2.1.1.1).gba")
    store.set_installed("unbound", {"unbound": "2.2"}, "Unbound (v2.2).gba")
    store.seed("unbound", {"unbound": "2.1.1.1"}, "Unbound (v2.1.1.1).gba")
    assert store.installed_versions("unbound") == {"unbound": "2.2"}
    assert store.installed_file("unbound") == "Unbound (v2.2).gba"
