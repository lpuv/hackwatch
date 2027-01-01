"""Periodic checks, notifications, and what happens after an install."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

import httpx

from hackwatch.config import Config, Hack, Settings
from hackwatch.stager import check_hack
from hackwatch.store import Store

log = logging.getLogger(__name__)

NOTES_IN_NOTIFICATION = 400


def _body(lead: str, notes: str) -> str:
    notes = notes.strip()
    if len(notes) > NOTES_IN_NOTIFICATION:
        notes = notes[:NOTES_IN_NOTIFICATION].rsplit(" ", 1)[0] + "…"
    return f"{notes}\n\n{lead}" if notes else lead


def _versions(hack: Hack, versions: dict[str, str]) -> str | None:
    return versions.get(hack.chain[-1].id)


def run_checks(
    config: Config, store: Store, client: httpx.Client, notifier, now: float | None = None
) -> None:
    now = time.time() if now is None else now
    base_url = config.settings.base_url
    for hack in config.hacks:
        try:
            installed = _versions(hack, store.installed_versions(hack.id))
            outcome = check_hack(hack, config.settings, store, client)
            pending = outcome.pending
            if outcome.kind == "failed" and outcome.created:
                notifier.send(f"hackwatch couldn't check {hack.title}", outcome.message)
            elif pending is not None and outcome.created:
                new = _versions(hack, pending.versions)
                arrow = f"v{installed} → v{new}" if installed else f"v{new}"
                if outcome.kind == "new":
                    notifier.send(
                        f"{hack.title} {arrow} is ready",
                        _body("Tap to review and install.", pending.notes),
                        url=f"{base_url}/u/{pending.token}",
                        url_title="Review update",
                    )
                elif outcome.kind == "notify":
                    notifier.send(
                        f"{hack.title} v{new} is out",
                        _body(
                            "Download the patch and upload it on the update page.", pending.notes
                        ),
                        url=f"{base_url}/u/{pending.token}",
                        url_title="Open update page",
                    )
                elif outcome.kind == "blocked":
                    notifier.send(f"{hack.title}: {outcome.message}", "Nothing to do yet.")
                store.mark_notified(pending.token, now)
        except Exception:
            log.exception("checking %s failed", hack.id)
    try:
        _renotify(config, store, notifier, now)
    except Exception:
        log.exception("re-notify failed")


def _renotify(config: Config, store: Store, notifier, now: float) -> None:
    hacks = {hack.id: hack for hack in config.hacks}
    interval = config.settings.renotify_hours * 3600
    for pending in store.open_pendings():
        hack = hacks.get(pending.hack_id)
        if hack is None or pending.status != "ready" or pending.notified_at is None:
            continue
        if now - pending.notified_at >= interval:
            notifier.send(
                f"{hack.title} v{_versions(hack, pending.versions)} is still waiting",
                "Tap to review and install.",
                url=f"{config.settings.base_url}/u/{pending.token}",
                url_title="Review update",
            )
            store.mark_notified(pending.token, now)


def start_background(target: Callable[[], None], name: str) -> threading.Thread:
    thread = threading.Thread(target=target, name=name, daemon=True)
    thread.start()
    return thread


def check_forever(config: Config, store: Store, client: httpx.Client, notifier) -> None:
    while True:
        try:
            run_checks(config, store, client, notifier)
        except Exception:
            log.exception("check run failed")
        time.sleep(config.settings.check_interval_hours * 3600)


def finish_install(
    settings: Settings,
    notifier,
    romm,
    hack: Hack,
    pending,
    result,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """After an approved install: wait for RomM (if configured) to have it, then say so."""
    label = f"{hack.title} v{pending.versions[hack.chain[-1].id]}"
    if romm is None or not result.new_file:
        notifier.send(f"{label} is installed", "It's in your library.")
        return
    from hackwatch.checksums import file_digests

    path = settings.roms_dir / hack.platform / result.new_file
    version = pending.versions[hack.chain[-1].id]
    if romm.record_install(
        hack.platform, file_digests(path).sha1, hack.title, version, pending.notes, sleep=sleep
    ):
        notifier.send(
            f"{label} is ready to download",
            "On your handheld, archive the game, then launch it to download the new version.",
        )
    else:
        notifier.send(
            f"{label} is installed, but RomM doesn't show it yet",
            "Run a quick scan in RomM before downloading it on your handheld.",
        )
