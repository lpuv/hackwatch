"""Apply a patch file of a given kind to a source ROM."""

from __future__ import annotations

import struct
import subprocess
import sys
from pathlib import Path

from hackwatch.patching.errors import PatchError

__all__ = ["PatchError", "apply_patch"]


def apply_patch(kind: str, source: Path, patch: Path, out: Path) -> None:
    """Write the patched ROM to out. On failure nothing is left at out."""
    try:
        match kind:
            case "bps":
                from hackwatch.patching.bps import apply_bps

                apply_bps(source, patch, out)
            case "ups":
                from hackwatch.patching.ups import apply_ups

                apply_ups(source, patch, out)
            case "ips":
                from hackwatch.patching.ips import apply_ips

                apply_ips(source, patch, out)
            case "xdelta":
                _run(["xdelta3", "-d", "-f", "-s", str(source), str(patch), str(out)])
            case "legacy_patcher":
                # own process: its patch step spawns workers and wants a real __main__
                _run(
                    [
                        sys.executable,
                        "-m",
                        "hackwatch.legacy_driver",
                        str(patch),
                        str(source),
                        str(out),
                        str(out.parent / ".legacy-work"),
                    ]
                )
            case _:
                raise PatchError(f"unknown patch kind {kind!r}")
    except (IndexError, struct.error, ValueError) as exc:
        out.unlink(missing_ok=True)
        raise PatchError(f"the {kind} patch is damaged or truncated") from exc
    except BaseException:
        out.unlink(missing_ok=True)
        raise


def _run(cmd: list[str]) -> None:
    result = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if result.returncode != 0:
        tail = (result.stderr or result.stdout).strip().splitlines()[-5:]
        raise PatchError(f"{cmd[0]} failed: " + " | ".join(tail))
