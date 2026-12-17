"""The approval page: one screen per pending update, big buttons, no javascript."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from hackwatch.config import Config, Hack
from hackwatch.installer import InstallResult
from hackwatch.installer import install as default_install
from hackwatch.store import Pending, Store

# release-note lines worth a second look before updating
SAVE_WARNING = re.compile(r"(?i)\bsaves?\b|\.sav\b|new game|incompatib")
LABELS = {
    "ready": "ready to install",
    "notify": "download it yourself",
    "blocked": "waiting",
    "applying": "installing",
    "failed": "failed",
}

InstallFn = Callable[[Pending, Hack, object, Store, float], InstallResult]
AfterInstall = Callable[[Hack, Pending, InstallResult], None]


def _version_text(versions: dict[str, str], hack: Hack) -> str:
    last = versions.get(hack.chain[-1].id)
    return f"v{last}" if last else "not installed"


def create_app(
    config: Config,
    store: Store,
    notifier,
    install: InstallFn = default_install,
    after_install: AfterInstall | None = None,
    clock: Callable[[], float] = time.time,
) -> FastAPI:
    app = FastAPI(title="hackwatch", docs_url=None, redoc_url=None, openapi_url=None)
    templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
    hacks = {hack.id: hack for hack in config.hacks}

    def lookup(token: str) -> tuple[Pending, Hack]:
        pending = store.get_pending(token)
        if pending is None or pending.hack_id not in hacks:
            raise HTTPException(404, "No such update")
        return pending, hacks[pending.hack_id]

    def page(request: Request, pending: Pending, hack: Hack, message: str = "", status: int = 200):
        notes = [
            {"text": line, "warn": bool(SAVE_WARNING.search(line))}
            for line in pending.notes.splitlines()
        ]
        context = {
            "pending": pending,
            "title": hack.title,
            "old": _version_text(store.installed_versions(hack.id), hack),
            "new": _version_text(pending.versions, hack),
            "notes": notes,
            "message": message or pending.message,
        }
        return templates.TemplateResponse(request, "update.html", context, status_code=status)

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request):
        items = []
        for pending in store.open_pendings():
            hack = hacks.get(pending.hack_id)
            if hack is None:
                continue
            items.append(
                {
                    "pending": pending,
                    "title": hack.title,
                    "old": _version_text(store.installed_versions(hack.id), hack),
                    "new": _version_text(pending.versions, hack),
                    "label": LABELS.get(pending.status, pending.status),
                }
            )
        failures = [
            {"title": hacks[f["hack_id"]].title, "message": f["message"]}
            for f in store.failures()
            if f["hack_id"] in hacks
        ]
        return templates.TemplateResponse(
            request, "index.html", {"items": items, "failures": failures}
        )

    @app.get("/u/{token}", response_class=HTMLResponse)
    def show(request: Request, token: str):
        pending, hack = lookup(token)
        return page(request, pending, hack)

    @app.post("/u/{token}/apply", response_class=HTMLResponse)
    def apply(request: Request, token: str):
        pending, hack = lookup(token)
        if not store.claim_for_apply(token):
            return page(request, pending, hack, "Already updating or done.", status=409)
        result = install(pending, hack, config.settings, store, clock())
        if not result.ok:
            store.set_status(token, "ready", result.message)
            return page(request, store.get_pending(token), hack, result.message)
        store.set_status(token, "done", result.message)
        if after_install:
            after_install(hack, pending, result)
        message = f"{result.message} Syncing to your handheld now; you'll get a notification."
        return page(request, store.get_pending(token), hack, message)

    @app.post("/u/{token}/later", response_class=HTMLResponse)
    def later(request: Request, token: str):
        pending, hack = lookup(token)
        store.mark_notified(token, clock())
        return page(request, pending, hack, "OK, I'll remind you tomorrow.")

    @app.post("/u/{token}/skip", response_class=HTMLResponse)
    def skip(request: Request, token: str):
        pending, hack = lookup(token)
        store.skip(hack.id, pending.versions)
        store.set_status(token, "skipped")
        return page(
            request,
            store.get_pending(token),
            hack,
            "Skipped. I won't ask about this version again.",
        )

    @app.post("/u/{token}/installed", response_class=HTMLResponse)
    def installed(request: Request, token: str):
        pending, hack = lookup(token)
        if pending.status != "notify":
            raise HTTPException(409, "Only for updates you install yourself")
        store.set_installed(
            hack.id, pending.versions, store.installed_file(hack.id) or hack.installed_file
        )
        store.set_status(token, "done")
        return page(request, store.get_pending(token), hack, "Marked as installed.")

    return app
