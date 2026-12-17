import httpx
from fastapi.testclient import TestClient

from conftest import bps_step, make_hack
from hackwatch.config import Config
from hackwatch.installer import PLAYING, InstallResult
from hackwatch.notify import Notifier
from hackwatch.syncthing import Syncthing
from hackwatch.web import create_app


class FakeNotifier:
    def __init__(self):
        self.sent = []

    def send(self, title, message, url=None, url_title=None):
        self.sent.append((title, message, url))


def app_for(settings, store, install, notes="", status="ready"):
    hack = make_hack(settings, [bps_step("monomyth")])
    pending, _ = store.upsert_pending(
        hack.id, {"monomyth": "1.1"}, status=status, staged_path="/x", notes=notes
    )
    after = []
    app = create_app(
        Config(settings, [hack]),
        store,
        notifier=FakeNotifier(),
        install=install,
        after_install=lambda *args: after.append(args),
    )
    return TestClient(app), pending, after


def ok_install(pending, hack, settings, store, now):
    return InstallResult(True, "installed", "Pokémon Monomyth (v1.1).gba")


def test_apply_twice_second_is_409(settings, store):
    client, pending, after = app_for(settings, store, ok_install)
    first = client.post(f"/u/{pending.token}/apply")
    assert first.status_code == 200
    assert "installed" in first.text
    assert client.post(f"/u/{pending.token}/apply").status_code == 409
    assert store.get_pending(pending.token).status == "done"
    assert len(after) == 1


def test_refusal_returns_to_ready(settings, store):
    client, pending, after = app_for(settings, store, lambda *a, **k: InstallResult(False, PLAYING))
    response = client.post(f"/u/{pending.token}/apply")
    assert (
        "Looks like you&#39;re playing" in response.text
        or "Looks like you're playing" in response.text
    )
    assert store.get_pending(pending.token).status == "ready"
    assert after == []


def test_save_warning_highlighted(settings, store):
    client, pending, _ = app_for(
        settings, store, ok_install, notes="New maps\nOld saves are incompatible"
    )
    page = client.get(f"/u/{pending.token}").text
    assert "<mark>Old saves are incompatible</mark>" in page
    assert "<mark>New maps</mark>" not in page


def test_later_and_skip(settings, store):
    client, pending, _ = app_for(settings, store, ok_install)
    client.post(f"/u/{pending.token}/later")
    assert store.get_pending(pending.token).notified_at is not None
    client.post(f"/u/{pending.token}/skip")
    assert store.is_skipped("monomyth", {"monomyth": "1.1"})
    assert store.get_pending(pending.token).status == "skipped"


def test_notify_mark_installed(settings, store):
    client, pending, _ = app_for(settings, store, ok_install, status="notify")
    assert "Mark as installed" in client.get(f"/u/{pending.token}").text
    client.post(f"/u/{pending.token}/installed")
    assert store.installed_versions("monomyth") == {"monomyth": "1.1"}


def test_index_lists_pending(settings, store):
    client, pending, _ = app_for(settings, store, ok_install)
    assert f"/u/{pending.token}" in client.get("/").text


def test_unknown_token_404(settings, store):
    client, _, _ = app_for(settings, store, ok_install)
    assert client.get("/u/nope").status_code == 404


def test_syncthing_reads_apikey(tmp_path):
    config = tmp_path / "config.xml"
    config.write_text("<configuration><gui><apikey>abc</apikey></gui></configuration>")

    def handler(request):
        assert request.headers["X-API-Key"] == "abc"
        assert request.url.params["folder"] == "roms"
        return httpx.Response(200, json={"completion": 99.5})

    syncthing = Syncthing("http://st", config, httpx.Client(transport=httpx.MockTransport(handler)))
    assert syncthing.api_key == "abc"
    assert syncthing.completion("roms", "DEV") == 99.5


def test_pushover_payload():
    seen = {}

    def handler(request):
        seen.update(dict(httpx.QueryParams(request.content.decode())))
        return httpx.Response(200, json={"status": 1})

    notifier = Notifier("tok", "usr", httpx.Client(transport=httpx.MockTransport(handler)))
    notifier.send("Title", "Body", url="http://x/u/1", url_title="Review update")
    assert seen == {
        "token": "tok",
        "user": "usr",
        "title": "Title",
        "message": "Body",
        "url": "http://x/u/1",
        "url_title": "Review update",
    }


def test_pushover_failure_does_not_raise():
    notifier = Notifier(
        "t", "u", httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    )
    notifier.send("Title", "Body")


def test_install_exception_returns_to_ready(settings, store):
    def explode(*args, **kwargs):
        raise OSError("permission denied")

    client, pending, _ = app_for(settings, store, explode)
    response = client.post(f"/u/{pending.token}/apply")
    assert response.status_code == 200
    assert "permission denied" in response.text
    assert store.get_pending(pending.token).status == "ready"


def test_startup_reconcile_resets_applying(settings, store):
    from hackwatch.installer import reconcile

    _, pending, _ = app_for(settings, store, ok_install)
    store.claim_for_apply(pending.token)
    tmp = settings.roms_dir / "gba" / ".syncthing.hackwatch-dead.tmp"
    tmp.parent.mkdir(parents=True)
    tmp.write_bytes(b"partial")
    reconcile(store, settings)
    assert store.get_pending(pending.token).status == "ready"
    assert not tmp.exists()


def test_unknown_installed_version_is_not_not_installed(settings, store):
    hack = make_hack(settings, [bps_step("monomyth")], installed_file="Pokémon Monomyth.gba")
    store.seed(hack.id, {}, "Pokémon Monomyth.gba")
    store.upsert_pending(hack.id, {"monomyth": "1.2"}, status="ready", staged_path="/x")
    client = TestClient(create_app(Config(settings, [hack]), store, notifier=FakeNotifier()))
    page = client.get("/").text
    assert "not installed" not in page
    assert "current copy" in page


def test_nothing_installed_says_so(settings, store):
    hack = make_hack(settings, [bps_step("monomyth")])
    pending, _ = store.upsert_pending(
        hack.id, {"monomyth": "1.2"}, status="ready", staged_path="/x"
    )
    client = TestClient(create_app(Config(settings, [hack]), store, notifier=FakeNotifier()))
    assert "not installed" in client.get(f"/u/{pending.token}").text
