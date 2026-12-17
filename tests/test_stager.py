import random

from conftest import bps_step, make_hack, publish, write_base
from hackwatch.stager import check_hack
from patchgen import make_bps


def rom(seed: int, size: int = 65536) -> bytes:
    rng = random.Random(seed)
    return bytes(rng.randrange(256) for _ in range(size))


def edit(data: bytes, seed: int) -> bytes:
    out = bytearray(data)
    rng = random.Random(seed)
    for _ in range(5):
        at = rng.randrange(len(out) - 64)
        out[at : at + 64] = bytes(rng.randrange(256) for _ in range(64))
    return bytes(out)


def two_step(settings, web):
    base, mid = rom(1), None
    mid = edit(base, 2)
    final = edit(mid, 3)
    write_base(settings, "base.nds", base)
    first, second = bps_step("base", base="base.nds"), bps_step("definitive")
    publish(web, first, "1.1.0", make_bps(base, mid), base, mid)
    publish(web, second, "1.1.0.5", make_bps(mid, final), mid, final)
    return make_hack(settings, [first, second], id="bb2"), (base, mid, final)


def test_stage_two_step_chain(settings, store, web):
    hack, (_, _, final) = two_step(settings, web)
    outcome = check_hack(hack, settings, store, web.client())
    assert outcome.kind == "new", outcome.message
    assert outcome.created
    assert outcome.pending.versions == {"base": "1.1.0", "definitive": "1.1.0.5"}
    with open(outcome.pending.staged_path, "rb") as f:
        assert f.read() == final


def test_stage_blocked_when_second_step_source_crc_mismatches(settings, store, web):
    hack, (base, mid, final) = two_step(settings, web)
    # the base project moved to 1.2.0, definitive still targets the 1.1.0 output
    newer_mid = edit(base, 9)
    publish(web, hack.chain[0], "1.2.0", make_bps(base, newer_mid), base, newer_mid)
    publish(web, hack.chain[1], "1.1.0.5", make_bps(mid, final), mid, final)
    outcome = check_hack(hack, settings, store, web.client())
    assert outcome.kind == "blocked"
    assert "waiting for definitive" in outcome.message


def test_stage_source_failure_reports_failed_not_none(settings, store, web):
    hack, _ = two_step(settings, web)
    web.page("https://hack.test/definitive/page", status=503)
    outcome = check_hack(hack, settings, store, web.client())
    assert outcome.kind == "failed"
    assert outcome.created
    assert check_hack(hack, settings, store, web.client()).created is False


def test_same_version_twice_single_pending(settings, store, web):
    hack, _ = two_step(settings, web)
    first = check_hack(hack, settings, store, web.client())
    second = check_hack(hack, settings, store, web.client())
    assert first.created and not second.created
    assert second.pending.token == first.pending.token


def test_up_to_date_is_none(settings, store, web):
    hack, _ = two_step(settings, web)
    store.seed("bb2", {"base": "1.1.0", "definitive": "1.1.0.5"}, "BB2 (v1.1.0.5).nds")
    assert check_hack(hack, settings, store, web.client()).kind == "none"


def test_skipped_is_none(settings, store, web):
    hack, _ = two_step(settings, web)
    store.skip("bb2", {"base": "1.1.0", "definitive": "1.1.0.5"})
    assert check_hack(hack, settings, store, web.client()).kind == "none"


def test_notify_mode_stages_nothing(settings, store, web):
    from hackwatch.config import SourceSpec, Step

    step = Step(
        "odyssey",
        None,
        SourceSpec("web_regex", {"url": "https://t/p", "version": r"V([\d.]+)"}),
        "notify",
    )
    web.page("https://t/p", "Odyssey V4.1.2")
    hack = make_hack(settings, [step], id="odyssey", mode="notify")
    store.seed("odyssey", {"odyssey": "4.1.1"}, None)
    outcome = check_hack(hack, settings, store, web.client())
    assert outcome.kind == "notify"
    assert outcome.pending.page_url == "https://t/p"
    assert outcome.pending.staged_path is None


def test_non_json_release_page_is_a_recorded_failure(settings, store, web):
    from hackwatch.config import SourceSpec, Step

    step = Step("xy", "x.zcci", SourceSpec("github_release", {"repo": "o/r"}), "legacy_patcher")
    web.page("https://api.github.com/repos/o/r/releases/latest", "<html>captive portal</html>")
    hack = make_hack(settings, [step], id="xy")
    outcome = check_hack(hack, settings, store, web.client())
    assert outcome.kind == "failed" and outcome.created
    assert [f["hack_id"] for f in store.failures()] == ["xy"]


def test_unexpected_staging_error_is_a_recorded_failure(settings, store, web, monkeypatch):
    hack, _ = two_step(settings, web)

    def boom(*args):
        raise ValueError("weird")

    monkeypatch.setattr("hackwatch.stager.apply_patch", boom)
    outcome = check_hack(hack, settings, store, web.client())
    assert outcome.kind == "failed" and "weird" in outcome.message


def test_existing_pending_picks_up_new_notes(settings, store, web):
    hack, _ = two_step(settings, web)
    first = check_hack(hack, settings, store, web.client())
    assert first.pending.notes == ""
    hack.chain[1].source.params["notes"] = r"(version [\d.]+)"
    again = check_hack(hack, settings, store, web.client())
    assert not again.created
    assert store.get_pending(first.pending.token).notes == "version 1.1.0.5"
