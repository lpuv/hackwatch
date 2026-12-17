"""The approval page: one screen per pending update, big buttons, no javascript."""

from __future__ import annotations

import logging
import re
import shutil
import time
from collections.abc import Callable
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from hackwatch.config import Config, Hack
from hackwatch.installer import InstallResult
from hackwatch.installer import install as default_install
from hackwatch.patching import PatchError
from hackwatch.store import Pending, Store
from hackwatch.upload import MAX_UPLOAD, stage_upload, upload_dir

log = logging.getLogger(__name__)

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


def _version_text(versions: dict[str, str], hack: Hack, installed_file: str | None = None) -> str:
    last = versions.get(hack.chain[-1].id)
    if last:
        return f"v{last}"
    return "your current copy" if installed_file else "not installed"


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

    def page(
        request: Request,
        pending: Pending,
        hack: Hack,
        message: str = "",
        status: int = 200,
        choices: list[str] | None = None,
    ):
        notes = [
            {"text": line, "warn": bool(SAVE_WARNING.search(line))}
            for line in pending.notes.splitlines()
        ]
        context = {
            "pending": pending,
            "title": hack.title,
            "old": _version_text(
                store.installed_versions(hack.id),
                hack,
                store.installed_file(hack.id) or hack.installed_file,
            ),
            "new": _version_text(pending.versions, hack),
            "notes": notes,
            "message": message or pending.message,
            "choices": choices or [],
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
                    "old": _version_text(
                        store.installed_versions(hack.id),
                        hack,
                        store.installed_file(hack.id) or hack.installed_file,
                    ),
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
        try:
            result = install(pending, hack, config.settings, store, clock())
        except Exception as exc:
            log.exception("install of %s crashed", hack.id)
            result = InstallResult(False, f"Update failed: {exc}")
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

    @app.post("/u/{token}/upload", response_class=HTMLResponse)
    def upload(
        request: Request,
        token: str,
        patch: UploadFile | None = None,
        choice: str | None = Form(None),
    ):
        pending, hack = lookup(token)
        if pending.status != "notify":
            return page(
                request, pending, hack, "Uploads are only for hacks you download yourself.", 409
            )
        work = upload_dir(config.settings, hack, token)
        saved = work / "upload.bin"
        name_file = work / "upload.name"
        if patch is not None and patch.filename:
            shutil.rmtree(work, ignore_errors=True)
            work.mkdir(parents=True)
            size = 0
            with open(saved, "wb") as f:
                while chunk := patch.file.read(1 << 20):
                    size += len(chunk)
                    if size > MAX_UPLOAD:
                        shutil.rmtree(work, ignore_errors=True)
                        return page(
                            request, pending, hack, "That file is too big for a patch.", 413
                        )
                    f.write(chunk)
            name_file.write_text(patch.filename, encoding="utf-8")
        elif not saved.is_file():
            return page(request, pending, hack, "Pick a patch file first.", 400)
        try:
            result = stage_upload(
                hack, config.settings, work, saved, name_file.read_text(encoding="utf-8"), choice
            )
        except PatchError as exc:
            return page(request, pending, hack, f"That patch didn't work: {exc}")
        if isinstance(result, list):
            return page(
                request, pending, hack, "This zip has several patches. Which one?", choices=result
            )
        saved.unlink(missing_ok=True)
        store.set_staged(token, str(result))
        return page(
            request,
            store.get_pending(token),
            hack,
            "Patched and ready. Tap Update when you're not playing.",
        )

    return app
