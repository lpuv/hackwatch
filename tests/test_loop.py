import random

from conftest import bps_step, make_hack, publish, write_base
from hackwatch.config import Config
from hackwatch.loop import run_checks, watch_sync
from patchgen import make_bps


class FakeNotifier:
    def __init__(self):
        self.sent = []

    def send(self, title, message, url=None, url_title=None):
        self.sent.append({"title": title, "message": message, "url": url, "url_title": url_title})


def new_release(settings, web):
    rng = random.Random(4)
    base = bytes(rng.randrange(256) for _ in range(4096))
    target = base[:100] + b"changed" + base[107:]
    write_base(settings, "emerald.gba", base)
    step = bps_step("monomyth", base="emerald.gba")
    publish(web, step, "1.1", make_bps(base, target), base, target)
    return make_hack(settings, [step])


def test_new_version_notified_once_across_runs(settings, store, web):
    config = Config(settings, [new_release(settings, web)])
    notifier = FakeNotifier()
    for _ in range(2):
        run_checks(config, store, web.client(), notifier)
    assert len(notifier.sent) == 1
    sent = notifier.sent[0]
    assert sent["title"] == "Pokémon Monomyth v1.1 is ready"
    assert sent["url"].startswith("http://hackwatch.test:8895/u/")
    assert sent["url_title"] == "Review update"


def test_failure_notified_once_across_runs(settings, store, web):
    hack = new_release(settings, web)
    web.page("https://hack.test/monomyth/page", status=500)
    notifier = FakeNotifier()
    for _ in range(3):
        run_checks(Config(settings, [hack]), store, web.client(), notifier)
    assert len(notifier.sent) == 1
    assert notifier.sent[0]["title"].startswith("hackwatch couldn't check Pokémon Monomyth")


def test_one_hack_exception_does_not_stop_others(settings, store, web, monkeypatch):
    good = new_release(settings, web)
    bad = make_hack(settings, [bps_step("broken")], id="broken", title="Broken")
    real = __import__("hackwatch.loop", fromlist=["check_hack"]).check_hack

    def flaky(hack, *args):
        if hack.id == "broken":
            raise RuntimeError("boom")
        return real(hack, *args)

    monkeypatch.setattr("hackwatch.loop.check_hack", flaky)
    notifier = FakeNotifier()
    run_checks(Config(settings, [bad, good]), store, web.client(), notifier)
    assert [s["title"] for s in notifier.sent] == ["Pokémon Monomyth v1.1 is ready"]


def test_later_renotifies_after_interval(settings, store, web):
    config = Config(settings, [new_release(settings, web)])
    notifier = FakeNotifier()
    run_checks(config, store, web.client(), notifier, now=1000.0)
    pending = store.open_pendings()[0]
    store.mark_notified(pending.token, 1000.0)
    run_checks(config, store, web.client(), notifier, now=1000.0 + 23 * 3600)
    assert len(notifier.sent) == 1
    run_checks(config, store, web.client(), notifier, now=1000.0 + 25 * 3600)
    assert len(notifier.sent) == 2


class FakeSync:
    def __init__(self, values):
        self.values = list(values)

    def completion(self, folder, device):
        value = self.values.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


def test_watch_sync_notifies_when_complete(settings):
    notifier = FakeNotifier()
    watch_sync(
        settings,
        FakeSync([40.0, OSError("blip"), 100.0]),
        notifier,
        "Monomyth v1.1",
        sleep=lambda s: None,
    )
    assert notifier.sent[0]["title"] == "Monomyth v1.1 is ready on your handheld"


def test_watch_sync_gives_up(settings):
    notifier = FakeNotifier()
    clock = iter(range(0, 10**9, 3600))
    watch_sync(
        settings,
        FakeSync([10.0] * 20),
        notifier,
        "Monomyth v1.1",
        sleep=lambda s: None,
        clock=lambda: next(clock),
    )
    assert "still syncing" in notifier.sent[0]["title"]


def _installed(settings):
    from hackwatch.installer import InstallResult
    from hackwatch.store import Pending

    gba = settings.roms_dir / "gba"
    gba.mkdir(parents=True)
    (gba / "Pokémon Monomyth (v1.1).gba").write_bytes(b"rom")
    hack = make_hack(settings, [bps_step("monomyth")])
    pending = Pending("tok", hack.id, {"monomyth": "1.1"}, None, "done", "notes", "", "", 0, None)
    return hack, pending, InstallResult(True, "ok", "Pokémon Monomyth (v1.1).gba")


class FakeRomM:
    def __init__(self):
        self.calls = []

    def record_install(self, *args, **kwargs):
        self.calls.append(args)


def test_finish_install_tells_romm_then_watches_sync(settings):
    from hackwatch.loop import finish_install

    hack, pending, result = _installed(settings)
    romm, notifier = FakeRomM(), FakeNotifier()
    finish_install(
        settings, FakeSync([100.0]), notifier, romm, hack, pending, result, sleep=lambda s: None
    )
    import hashlib

    sha1 = hashlib.sha1(b"rom").hexdigest()
    assert romm.calls == [("gba", sha1, "Pokémon Monomyth", "1.1", "notes")]
    assert notifier.sent[0]["title"] == "Pokémon Monomyth v1.1 is ready on your handheld"


def test_no_romm_config_skips(settings):
    from hackwatch.loop import finish_install

    hack, pending, result = _installed(settings)
    notifier = FakeNotifier()
    finish_install(
        settings, FakeSync([100.0]), notifier, None, hack, pending, result, sleep=lambda s: None
    )
    assert len(notifier.sent) == 1


def test_renotify_error_does_not_escape(settings, store, web):
    class Exploding(FakeNotifier):
        def send(self, *args, **kwargs):
            raise RuntimeError("pushover misconfigured")

    config = Config(settings, [new_release(settings, web)])
    run_checks(config, store, web.client(), Exploding())
    pending = store.open_pendings()[0]
    store.mark_notified(pending.token, 0.0)
    run_checks(config, store, web.client(), Exploding(), now=10**9)


def test_notification_includes_release_notes(settings, store, web):
    hack = new_release(settings, web)
    hack.chain[0].source.params["notes"] = r"notes: (.*)"
    page = "https://hack.test/monomyth/page"
    web.pages[page] = __import__("httpx").Response(
        200, text=web.pages[page].text + " notes: Fixed the ferry softlock"
    )
    notifier = FakeNotifier()
    run_checks(Config(settings, [hack]), store, web.client(), notifier)
    assert "Fixed the ferry softlock" in notifier.sent[0]["message"]
