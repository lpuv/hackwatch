"""Ask the local Syncthing how far a device is with a folder."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import httpx


class Syncthing:
    def __init__(self, url: str, config_path: Path, client: httpx.Client):
        self._url, self._config, self._client = url.rstrip("/"), config_path, client

    @property
    def api_key(self) -> str:
        # read each time so a regenerated key is picked up without a restart
        key = ET.parse(self._config).getroot().findtext("gui/apikey")
        if not key:
            raise RuntimeError(f"no gui apikey in {self._config}")
        return key

    def completion(self, folder: str, device: str) -> float:
        response = self._client.get(
            f"{self._url}/rest/db/completion",
            params={"folder": folder, "device": device},
            headers={"X-API-Key": self.api_key},
        )
        response.raise_for_status()
        return float(response.json()["completion"])
