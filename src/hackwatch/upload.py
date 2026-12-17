"""Build a ready-to-approve ROM from a patch the user downloaded themselves."""

from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

from hackwatch.config import Hack, Settings
from hackwatch.patching import PatchError, apply_patch
from hackwatch.patching.z3ds import compress_z3ds, is_z3ds

KINDS = {".bps": "bps", ".ups": "ups", ".ips": "ips", ".xdelta": "xdelta", ".vcdiff": "xdelta"}
MAX_UPLOAD = 256 * 1024 * 1024


def _kind(name: str) -> str | None:
    return KINDS.get(Path(name).suffix.lower())


def upload_dir(settings: Settings, hack: Hack, token: str) -> Path:
    return settings.data_dir / "staging" / hack.id / f"upload-{token[:12]}"


def stage_upload(
    hack: Hack, settings: Settings, work: Path, upload: Path, filename: str, choice: str | None
) -> Path | list[str]:
    """Patch the hack's base with the upload; returns the staged ROM, or zip members to pick from."""
    patch, kind = upload, _kind(filename)
    if zipfile.is_zipfile(upload):
        with zipfile.ZipFile(upload) as z:
            members = [n for n in z.namelist() if _kind(n) and not n.endswith("/")]
            if not members:
                raise PatchError("that zip has no .bps, .ups, .ips or .xdelta patch in it")
            if len(members) > 1 and choice not in members:
                return members
            name = choice if len(members) > 1 else members[0]
            patch, kind = work / "chosen.patch", _kind(name)
            with z.open(name) as src, open(patch, "wb") as dst:
                shutil.copyfileobj(src, dst)
    if kind is None:
        raise PatchError(f"{filename} isn't a patch I know (.bps, .ups, .ips, .xdelta or a .zip)")

    base_name = hack.chain[0].base
    base = settings.data_dir / "bases" / (base_name or "")
    if not base_name or not base.is_file():
        raise PatchError(f"base ROM {base_name!r} is missing from {base.parent}")
    out = work / "patched.bin"
    apply_patch(kind, base, patch, out)
    staged = work / f"staged.{hack.ext}"
    if hack.ext.lower() == "zcci" and not is_z3ds(out):
        compress_z3ds(out, staged)
        out.unlink()
    else:
        out.replace(staged)
    return staged
