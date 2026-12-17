import io
import random
import zipfile

from fastapi.testclient import TestClient

from conftest import make_hack, write_base
from hackwatch.config import Config, SourceSpec, Step
from hackwatch.web import create_app
from patchgen import make_bps, make_ups


class FakeNotifier:
    def send(self, *args, **kwargs):
        pass


def rom(seed):
    rng = random.Random(seed)
    return bytes(rng.randrange(256) for _ in range(8192))


BASE = rom(1)
TARGET = BASE[:500] + b"odyssey!" + BASE[508:]


def setup(settings, store, status="notify"):
    write_base(settings, "firered.gba", BASE)
    step = Step(
        "odyssey", "firered.gba", SourceSpec("web_regex", {"url": "u", "version": "v"}), "notify"
    )
    hack = make_hack(settings, [step], id="odyssey", title="Pokémon Odyssey", mode="notify")
    pending, _ = store.upsert_pending(hack.id, {"odyssey": "4.1.2"}, status=status)
    client = TestClient(create_app(Config(settings, [hack]), store, notifier=FakeNotifier()))
    return client, pending


def zipped(**members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in members.items():
            z.writestr(name.replace("__", " "), data)
    return buf.getvalue()


def test_upload_ups_becomes_ready(settings, store):
    client, pending = setup(settings, store)
    response = client.post(
        f"/u/{pending.token}/upload", files={"patch": ("Odyssey.ups", make_ups(BASE, TARGET))}
    )
    assert response.status_code == 200
    updated = store.get_pending(pending.token)
    assert updated.status == "ready"
    with open(updated.staged_path, "rb") as f:
        assert f.read() == TARGET
    assert "Update" in response.text


def test_upload_zip_single_patch(settings, store):
    client, pending = setup(settings, store)
    data = zipped(**{"readme.txt": "hi", "Odyssey.bps": make_bps(BASE, TARGET)})
    client.post(f"/u/{pending.token}/upload", files={"patch": ("odyssey.zip", data)})
    assert store.get_pending(pending.token).status == "ready"


def test_upload_zip_two_patches_asks_then_uses_choice(settings, store):
    client, pending = setup(settings, store)
    other = BASE[:100] + b"bag" + BASE[103:]
    data = zipped(
        **{
            "Odyssey__normal.ups": make_ups(BASE, TARGET),
            "Odyssey__expanded__bag.ups": make_ups(BASE, other),
        }
    )
    response = client.post(f"/u/{pending.token}/upload", files={"patch": ("odyssey.zip", data)})
    assert "Odyssey expanded bag.ups" in response.text
    assert store.get_pending(pending.token).status == "notify"
    client.post(f"/u/{pending.token}/upload", data={"choice": "Odyssey expanded bag.ups"})
    updated = store.get_pending(pending.token)
    assert updated.status == "ready"
    with open(updated.staged_path, "rb") as f:
        assert f.read() == other


def test_upload_wrong_base_shows_error(settings, store):
    client, pending = setup(settings, store)
    response = client.post(
        f"/u/{pending.token}/upload", files={"patch": ("x.ups", make_ups(rom(9), TARGET))}
    )
    assert "wrong base ROM" in response.text
    assert store.get_pending(pending.token).status == "notify"


def test_upload_only_for_notify(settings, store):
    client, pending = setup(settings, store, status="ready")
    response = client.post(f"/u/{pending.token}/upload", files={"patch": ("x.ups", b"UPS1")})
    assert response.status_code == 409
