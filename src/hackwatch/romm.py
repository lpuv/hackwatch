"""Tell RomM about an install: rescan the platform and leave a version note on the game."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

import httpx

log = logging.getLogger(__name__)

POLL_SECONDS = 20
POLL_ATTEMPTS = 30  # ten minutes for the scan to pick the new file up


class RomM:
    def __init__(self, url: str, token: str, client: httpx.Client):
        self._url = url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}"}
        self._client = client

    def _call(self, method: str, path: str, **kwargs) -> httpx.Response:
        return self._client.request(method, self._url + path, headers=self._headers, **kwargs)

    def scan(self, platform_fs_slug: str) -> bool:
        """Queue a quick scan. False if RomM is busy with another one."""
        response = self._call(
            "POST",
            "/api/tasks/scan",
            json={"type": "quick", "platform_fs_slugs": [platform_fs_slug]},
        )
        if response.status_code == 409:
            return False
        response.raise_for_status()
        return True

    def find_rom_id(self, sha1: str) -> int | None:
        response = self._call("GET", "/api/roms/by-hash", params={"sha1_hash": sha1})
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return int(response.json()["id"])

    def add_note(self, rom_id: int, title: str, content: str) -> None:
        response = self._call(
            "POST",
            f"/api/roms/{rom_id}/notes",
            json={"title": title, "content": content, "is_public": False, "tags": ["hackwatch"]},
        )
        response.raise_for_status()

    def record_install(
        self,
        platform: str,
        sha1: str,
        title: str,
        version: str,
        notes: str,
        sleep: Callable[[float], None] = time.sleep,
    ) -> bool:
        """True once RomM has the new file. RomM being down or slow never affects the install."""
        rom_id = None
        queued = False
        try:
            for _ in range(POLL_ATTEMPTS):
                # a scan that was already running may have passed this rom, so ask again
                queued = queued or self.scan(platform)
                rom_id = self.find_rom_id(sha1)
                if rom_id is not None:
                    content = f"{title} updated to v{version} on {time.strftime('%Y-%m-%d')}."
                    if notes.strip():
                        content += "\n\n" + notes.strip()
                    self.add_note(rom_id, f"Updated to v{version}", content)
                    return True
                sleep(POLL_SECONDS)
            log.warning("romm never showed %s v%s after scanning", title, version)
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            log.warning("romm update for %s failed: %s", title, exc)
        # a failed note doesn't matter, the rom is there
        return rom_id is not None
