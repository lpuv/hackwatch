import zlib
from pathlib import Path

import httpx
import pytest

from hackwatch.config import Hack, SaveDir, Settings, SourceSpec, Step
from hackwatch.sources import make_client
from hackwatch.store import Store


def crc(data: bytes) -> str:
    return f"{zlib.crc32(data):08X}"


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        roms_dir=tmp_path / "roms",
        base_url="http://hackwatch.test:8895",
        port=8895,
        check_interval_hours=6,
        guard_minutes=15,
        renotify_hours=24,
        syncthing_url="http://syncthing.test",
        syncthing_config=tmp_path / "config.xml",
        syncthing_folder="roms",
        handheld_device_id="DEVICE",
        pushover_token="t",
        pushover_user="u",
    )


@pytest.fixture
def store(settings) -> Store:
    return Store(settings.data_dir / "state" / "hackwatch.sqlite")


class Web:
    """A fake internet: url -> (status, bytes or text)."""

    def __init__(self):
        self.pages: dict[str, httpx.Response] = {}

    def page(self, url: str, text: str = "", content: bytes | None = None, status: int = 200):
        if content is not None:
            self.pages[url] = httpx.Response(status, content=content)
        else:
            self.pages[url] = httpx.Response(status, text=text)

    def client(self) -> httpx.Client:
        return make_client(
            transport=httpx.MockTransport(
                lambda request: self.pages.get(str(request.url), httpx.Response(404))
            )
        )


@pytest.fixture
def web() -> Web:
    return Web()


def bps_step(step_id: str, base: str | None = None) -> Step:
    root = f"https://hack.test/{step_id}/"
    return Step(
        id=step_id,
        base=base,
        kind="bps",
        source=SourceSpec(
            "web_regex",
            {
                "url": root + "page",
                "version": r"version ([\d.]+)",
                "patch": r"patch (\S+)",
                "patch_url": root + "{patch}",
                "source_crc32": r"source ([0-9A-F]{8})",
                "target_crc32": r"target ([0-9A-F]{8})",
            },
        ),
    )


def publish(web: Web, step: Step, version: str, patch: bytes, source: bytes, target: bytes):
    root = step.source.params["patch_url"].replace("{patch}", "")
    name = f"{step.id}-{version}.bps"
    web.page(
        root + "page",
        f"version {version} patch {name} source {crc(source)} target {crc(target)}",
    )
    web.page(root + name, content=patch)


def make_hack(settings: Settings, chain: list[Step], **kw) -> Hack:
    mgba = settings.data_dir.parent / "saves" / "mGBA"
    mgba.mkdir(parents=True, exist_ok=True)
    return Hack(
        id=kw.pop("id", "monomyth"),
        title=kw.pop("title", "Pokémon Monomyth"),
        platform="gba",
        ext=kw.pop("ext", "gba"),
        mode=kw.pop("mode", "auto"),
        chain=chain,
        saves=[SaveDir(mgba, True)],
        **kw,
    )


def write_base(settings: Settings, name: str, data: bytes) -> Path:
    path = settings.data_dir / "bases" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path
