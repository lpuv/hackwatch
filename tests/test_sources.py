import hashlib

import httpx
import pytest

from hackwatch.config import SourceSpec
from hackwatch.sources import SourceError, check_source, download, make_client

PATCH_WORKER = """const release = {
  sourceSize: 536870912,
  targetSize: 536870912,
  sourceCrc: 0xedd59d15,
  targetCrc: 0x7374b69c,
  patchSha: '0347045f0062189df027b7f39ac77c100cc0f408d3a2de1fc1b69d69bab0209e',
};
const url = new URL('./assets/definitive-v1.1.0.5.bps', self.location.href);
"""
MAGICKAPPY = (
    'var patchInfo = {"file": "boundless-black-2-v1.1.0.xdelta", "name": "Boundless Black 2", '
    '"outputName": "Boundless Black 2 v1.1.0", "inputCrc32": "d4427fd1"};'
)
RAW = "https://raw.example/"


def client_for(routes: dict[str, httpx.Response]) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        return routes.get(str(request.url), httpx.Response(404))

    return make_client(transport=httpx.MockTransport(handler))


def definitive_spec(url=RAW + "patch-worker.js"):
    return SourceSpec(
        "web_regex",
        {
            "url": url,
            "version": r"definitive-v([\d.]+)\.bps",
            "patch": r"assets/(definitive-v[\d.]+\.bps)",
            "patch_url": RAW + "assets/{patch}",
            "sha256": r"patchSha:\s*'([0-9a-f]{64})'",
            "source_crc32": r"sourceCrc:\s*0x([0-9a-f]{8})",
            "target_crc32": r"targetCrc:\s*0x([0-9a-f]{8})",
        },
    )


def test_web_regex_bb2_definitive():
    client = client_for({RAW + "patch-worker.js": httpx.Response(200, text=PATCH_WORKER)})
    result = check_source(definitive_spec(), client)
    assert result.version == "1.1.0.5"
    assert result.source_crc32 == "EDD59D15"
    assert result.target_crc32 == "7374B69C"
    assert result.sha256.startswith("0347045f")
    assert result.patch_url.endswith("assets/definitive-v1.1.0.5.bps")


def test_web_regex_magickappy():
    spec = SourceSpec(
        "web_regex",
        {
            "url": RAW + "index.html",
            "version": r"boundless-black-2-v([\d.]+)\.xdelta",
            "patch": r'"file":\s*"([^"]+)"',
            "patch_url": RAW + "download/{patch}",
            "source_crc32": r'"inputCrc32":\s*"([0-9a-fA-F]{8})"',
        },
    )
    client = client_for({RAW + "index.html": httpx.Response(200, text=MAGICKAPPY)})
    result = check_source(spec, client)
    assert result.version == "1.1.0"
    assert result.source_crc32 == "D4427FD1"
    assert result.patch_url == RAW + "download/boundless-black-2-v1.1.0.xdelta"


def test_github_release():
    api = "https://api.github.com/repos/owner/xy/releases/latest"
    body = {
        "tag_name": "1.2.0",
        "html_url": "https://github.com/owner/xy/releases/tag/1.2.0",
        "body": "Changelog: old saves still work",
        "assets": [
            {"name": "Y_Legacy_V1.2.0_patches.zip", "browser_download_url": "https://dl/y.zip"},
            {"name": "X_Legacy_V1.2.0_patches.zip", "browser_download_url": "https://dl/x.zip"},
        ],
    }
    spec = SourceSpec("github_release", {"repo": "owner/xy", "asset": r"X_Legacy_V.*_patches\.zip"})
    result = check_source(spec, client_for({api: httpx.Response(200, json=body)}))
    assert result.version == "1.2.0"
    assert result.patch_url == "https://dl/x.zip"
    assert "old saves" in result.notes


def test_regex_no_match_raises_source_error():
    client = client_for({RAW + "patch-worker.js": httpx.Response(200, text="page redesigned")})
    with pytest.raises(SourceError, match="version"):
        check_source(definitive_spec(), client)


def test_http_500_raises_source_error():
    client = client_for({RAW + "patch-worker.js": httpx.Response(500)})
    with pytest.raises(SourceError, match="500"):
        check_source(definitive_spec(), client)


def test_notify_source_needs_no_patch():
    spec = SourceSpec("web_regex", {"url": RAW + "thread", "version": r"<title>[^<]*?[Vv]([\d.]+)"})
    page = "<title>Pokémon Odyssey [COMPLETE - V4.1.2] | PokeCommunity</title>"
    result = check_source(spec, client_for({RAW + "thread": httpx.Response(200, text=page)}))
    assert result.version == "4.1.2"
    assert result.patch_url is None


def test_download_sha_mismatch_raises(tmp_path):
    client = client_for({RAW + "p.bps": httpx.Response(200, content=b"patch bytes")})
    with pytest.raises(SourceError, match="sha256"):
        download(RAW + "p.bps", tmp_path / "p.bps", client, expect_sha256="0" * 64)
    assert not (tmp_path / "p.bps").exists()


def test_download_ok(tmp_path):
    client = client_for({RAW + "p.bps": httpx.Response(200, content=b"patch bytes")})
    sha = hashlib.sha256(b"patch bytes").hexdigest()
    path = download(RAW + "p.bps", tmp_path / "p.bps", client, expect_sha256=sha)
    assert path.read_bytes() == b"patch bytes"


FIXTURES = __import__("pathlib").Path(__file__).parent / "fixtures"


@pytest.mark.parametrize(
    ("hack_id", "fixture", "version", "patch_url"),
    [
        (
            "monomyth",
            "monomyth-download.html",
            "1.2",
            "https://cdn.monomyth.jp/patches/monomyth_v1_2.bps",
        ),
        ("odyssey", "odyssey-thread.html", "4.1.1", None),
        ("unbound", "unbound-thread.html", "2.1.1.1", None),
    ],
)
def test_example_config_regexes_match_live_pages(monkeypatch, hack_id, fixture, version, patch_url):
    from hackwatch.config import load_config

    monkeypatch.setenv("PUSHOVER_TOKEN", "t")
    monkeypatch.setenv("PUSHOVER_USER", "u")
    config = load_config(FIXTURES.parent.parent / "hacks.example.yaml")
    step = next(h for h in config.hacks if h.id == hack_id).chain[0]
    page = (FIXTURES / fixture).read_text(encoding="utf-8")
    result = check_source(
        step.source, client_for({step.source.params["url"]: httpx.Response(200, text=page)})
    )
    assert result.version == version
    assert result.patch_url == patch_url


def test_notes_from_separate_page_as_text():
    spec = SourceSpec(
        "web_regex",
        {
            "url": RAW + "patch-worker.js",
            "version": r"definitive-v([\d.]+)\.bps",
            "notes_url": RAW + "index.html",
            "notes": r"(?s)What’s new</h2>(.*?)<ul",
        },
    )
    page = (
        "<h2>What’s new</h2><p><strong>Community patch v1.1.0.5</strong> · 13 Dec</p>"
        "<p><strong>Battle freeze fixed</strong> &amp; more</p>\n  <ul><li>x</li></ul>"
    )
    client = client_for(
        {
            RAW + "patch-worker.js": httpx.Response(200, text=PATCH_WORKER),
            RAW + "index.html": httpx.Response(200, text=page),
        }
    )
    result = check_source(spec, client)
    assert result.notes == "Community patch v1.1.0.5 · 13 Dec\nBattle freeze fixed & more"


def test_unreachable_notes_page_still_gives_version():
    spec = SourceSpec(
        "web_regex",
        {
            "url": RAW + "patch-worker.js",
            "version": r"definitive-v([\d.]+)\.bps",
            "notes_url": RAW + "gone.html",
            "notes": "(.*)",
        },
    )
    client = client_for({RAW + "patch-worker.js": httpx.Response(200, text=PATCH_WORKER)})
    result = check_source(spec, client)
    assert result.version == "1.1.0.5" and result.notes == ""
