"""Version string comparison for hack releases."""

from __future__ import annotations

import re

_NUMBERS = re.compile(r"[0-9]+")


def _key(version: str) -> list[int]:
    return [int(part) for part in _NUMBERS.findall(version.strip().lstrip("vV"))]


def compare_versions(a: str, b: str) -> int:
    """-1, 0 or 1. Numeric per segment; falls back to plain string order without numbers."""
    ka, kb = _key(a), _key(b)
    if not ka or not kb:
        ka, kb = a.strip().lstrip("vV"), b.strip().lstrip("vV")
    # missing trailing segments count as zero so 1.2 == 1.2.0
    if isinstance(ka, list):
        width = max(len(ka), len(kb))
        ka, kb = ka + [0] * (width - len(ka)), kb + [0] * (width - len(kb))
    return (ka > kb) - (ka < kb)
