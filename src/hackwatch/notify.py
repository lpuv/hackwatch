"""Pushover notifications. A failed send is logged, never fatal."""

from __future__ import annotations

import logging

import httpx

log = logging.getLogger(__name__)

PUSHOVER_URL = "https://api.pushover.net/1/messages.json"


class Notifier:
    def __init__(self, token: str, user: str, client: httpx.Client):
        self._token, self._user, self._client = token, user, client

    def send(
        self, title: str, message: str, url: str | None = None, url_title: str | None = None
    ) -> None:
        data = {"token": self._token, "user": self._user, "title": title, "message": message}
        if url:
            data["url"] = url
        if url_title:
            data["url_title"] = url_title
        try:
            response = self._client.post(PUSHOVER_URL, data=data)
            if response.status_code != 200:
                log.warning("pushover answered %s: %s", response.status_code, response.text[:200])
        except httpx.HTTPError:
            log.exception("pushover send failed")
