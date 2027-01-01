import json

import httpx

from hackwatch.romm import RomM


def romm_with(handler):
    return RomM("http://romm.test", "tok", httpx.Client(transport=httpx.MockTransport(handler)))


def test_scan_posts_platform_slug():
    seen = []

    def handler(request):
        seen.append(
            (request.url.path, json.loads(request.content), request.headers["Authorization"])
        )
        return httpx.Response(200, json={"task_id": "t1"})

    assert romm_with(handler).scan("gba")
    assert seen == [
        ("/api/tasks/scan", {"type": "quick", "platform_fs_slugs": ["gba"]}, "Bearer tok")
    ]


def test_record_install_waits_for_rom_then_notes():
    lookups = iter([httpx.Response(404), httpx.Response(404), httpx.Response(200, json={"id": 7})])
    notes = []

    def handler(request):
        if request.url.path == "/api/tasks/scan":
            return httpx.Response(200, json={})
        if request.url.path == "/api/roms/by-hash":
            assert request.url.params["sha1_hash"] == "abc"
            return next(lookups)
        notes.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"id": 1})

    assert romm_with(handler).record_install(
        "gba", "abc", "Monomyth", "1.1", "Fixed a crash", sleep=lambda s: None
    )
    assert len(notes) == 1
    path, body = notes[0]
    assert path == "/api/roms/7/notes"
    assert body["title"] == "Updated to v1.1"
    assert "Fixed a crash" in body["content"]
    assert body["is_public"] is False and body["tags"] == ["hackwatch"]


def test_record_install_swallows_errors():
    assert not romm_with(lambda r: httpx.Response(500)).record_install(
        "gba", "abc", "Monomyth", "1.1", "", sleep=lambda s: None
    )


def test_record_install_gives_up_when_rom_never_appears():
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return (
            httpx.Response(404) if "by-hash" in request.url.path else httpx.Response(200, json={})
        )

    romm = romm_with(handler)
    assert not romm.record_install("gba", "abc", "M", "1.1", "", sleep=lambda s: None)
    assert calls.count("/api/tasks/scan") == 1
    assert not any(c.endswith("/notes") for c in calls)


def test_record_install_asks_again_while_another_scan_runs():
    scans = iter([httpx.Response(409), httpx.Response(202, json={})])
    done = []

    def handler(request):
        if request.url.path == "/api/tasks/scan":
            response = next(scans)
            done.append(response.status_code)
            return response
        if request.url.path == "/api/roms/by-hash":
            return httpx.Response(200, json={"id": 7}) if 202 in done else httpx.Response(404)
        return httpx.Response(500)  # a failed note doesn't undo that

    assert romm_with(handler).record_install("gba", "abc", "M", "1.1", "", sleep=lambda s: None)
    assert done == [409, 202]
