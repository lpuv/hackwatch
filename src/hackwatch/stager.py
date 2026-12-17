"""Check a hack's sources and, for a new version, build the patched ROM ahead of approval."""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import httpx

from hackwatch.checksums import file_crc32
from hackwatch.config import Hack, Settings
from hackwatch.patching import PatchError, apply_patch
from hackwatch.patching.z3ds import compress_z3ds, is_z3ds
from hackwatch.sources import SourceError, SourceResult, check_source, download
from hackwatch.store import Pending, Store
from hackwatch.versions import compare_versions

log = logging.getLogger(__name__)

OutcomeKind = Literal["none", "new", "blocked", "notify", "failed"]
STAGE_STEP = "stage"


@dataclass(slots=True)
class CheckOutcome:
    kind: OutcomeKind
    pending: Pending | None = None
    created: bool = False
    message: str = ""


class _Blocked(Exception):
    pass


def _is_newer(found: dict[str, str], installed: dict[str, str]) -> bool:
    return any(
        step not in installed or compare_versions(version, installed[step]) > 0
        for step, version in found.items()
    )


def _notes(hack: Hack, results: list[SourceResult]) -> str:
    return "\n\n".join(r.notes.strip() for r in results if r.notes.strip())


def check_hack(hack: Hack, settings: Settings, store: Store, client: httpx.Client) -> CheckOutcome:
    results = []
    for step in hack.chain:
        try:
            results.append(check_source(step.source, client))
        except Exception as exc:  # noqa: BLE001 - any surprise is a failed check, never "no update"
            message = str(exc) if isinstance(exc, SourceError) else f"unexpected error: {exc!r}"
            first = store.record_failure(hack.id, step.id, message)
            return CheckOutcome("failed", created=first, message=message)
        store.clear_failure(hack.id, step.id)

    versions = {step.id: r.version for step, r in zip(hack.chain, results)}
    if not _is_newer(versions, store.installed_versions(hack.id)) or store.is_skipped(
        hack.id, versions
    ):
        return CheckOutcome("none")

    notes, page_url = _notes(hack, results), results[-1].page_url
    existing = store.find_open(hack.id, versions)
    if existing and (existing.status != "ready" or Path(existing.staged_path or "").is_file()):
        if notes and notes != existing.notes:
            store.set_notes(existing.token, notes)
        return CheckOutcome(_kind(existing.status), existing, False, existing.message)

    if hack.mode == "notify":
        pending, created = store.upsert_pending(
            hack.id, versions, status="notify", notes=notes, page_url=page_url
        )
        return CheckOutcome("notify", pending, created)

    try:
        staged = _stage(hack, settings, client, results, versions)
    except _Blocked as exc:
        pending, created = store.upsert_pending(
            hack.id, versions, status="blocked", message=str(exc), page_url=page_url
        )
        return CheckOutcome("blocked", pending, created, str(exc))
    except Exception as exc:
        log.exception("staging %s failed", hack.id)
        first = store.record_failure(hack.id, STAGE_STEP, f"couldn't build the update: {exc}")
        return CheckOutcome("failed", created=first, message=f"couldn't build the update: {exc}")
    store.clear_failure(hack.id, STAGE_STEP)
    pending, created = store.upsert_pending(
        hack.id, versions, status="ready", staged_path=str(staged), notes=notes, page_url=page_url
    )
    return CheckOutcome("new", pending, created)


def _kind(status: str) -> OutcomeKind:
    return {"ready": "new", "applying": "new", "blocked": "blocked", "notify": "notify"}.get(
        status, "failed"
    )


def _stage(
    hack: Hack,
    settings: Settings,
    client: httpx.Client,
    results: list[SourceResult],
    versions: dict[str, str],
) -> Path:
    digest = hashlib.sha256(json.dumps(versions, sort_keys=True).encode()).hexdigest()[:12]
    work = settings.data_dir / "staging" / hack.id / digest
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    cache = settings.data_dir / "cache" / hack.id
    cache.mkdir(parents=True, exist_ok=True)

    base_name = hack.chain[0].base
    current = settings.data_dir / "bases" / (base_name or "")
    if not base_name or not current.is_file():
        raise PatchError(f"base ROM {base_name!r} is missing from {current.parent}")

    try:
        last = len(hack.chain) - 1
        for i, (step, result) in enumerate(zip(hack.chain, results)):
            cached = cache / f"{step.id}-{result.version}.bin"
            if i < last and cached.is_file():
                current = cached
                continue
            if result.source_crc32 and file_crc32(current) != result.source_crc32:
                if i == 0:
                    raise PatchError(
                        f"base ROM {base_name} doesn't match what {step.id} "
                        f"v{result.version} expects (CRC32 {result.source_crc32})"
                    )
                prev = hack.chain[i - 1]
                raise _Blocked(
                    f"waiting for {step.id} to support {prev.id} v{results[i - 1].version}"
                )
            if not result.patch_url:
                raise PatchError(f"{step.id} has no patch to download")
            patch = download(
                result.patch_url, work / f"{step.id}.patch", client, expect_sha256=result.sha256
            )
            out = work / f"{step.id}.out"
            apply_patch(step.kind, current, patch, out)
            patch.unlink()
            if result.target_crc32 and file_crc32(out) != result.target_crc32:
                raise PatchError(f"{step.id} output doesn't match its published CRC32")
            if i < last:
                # keep intermediate builds so a new final patch doesn't redo the whole chain
                for old in cache.glob(f"{step.id}-*.bin"):
                    old.unlink()
                shutil.move(out, cached)
                out = cached
            current = out

        staged = work / f"staged.{hack.ext}"
        if hack.ext.lower() == "zcci" and not is_z3ds(current):
            compress_z3ds(current, staged)
            current.unlink()
        else:
            shutil.move(current, staged)
        return staged
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
