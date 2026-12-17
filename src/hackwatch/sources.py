"""Find the latest version of a hack, and where its patch lives."""

from __future__ import annotations

import hashlib
import html
import re
from dataclasses import dataclass
from pathlib import Path

import httpx

from hackwatch.config import SourceSpec

USER_AGENT = "hackwatch/0.1"


class SourceError(Exception):
    pass


@dataclass(slots=True)
class SourceResult:
    version: str
    patch_url: str | None
    sha256: str | None
    source_crc32: str | None
    target_crc32: str | None
    page_url: str
    notes: str


def make_client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=30,
        follow_redirects=True,
        transport=transport,
    )


def _get(client: httpx.Client, url: str) -> httpx.Response:
    try:
        response = client.get(url)
    except httpx.HTTPError as exc:
        raise SourceError(f"couldn't reach {url}: {exc}") from exc
    if response.status_code != 200:
        raise SourceError(f"{url} answered HTTP {response.status_code}")
    return response


def _match(pattern: str | None, text: str) -> str | None:
    if not pattern:
        return None
    found = re.search(pattern, text)
    return found.group(1) if found else None


def html_to_text(fragment: str) -> str:
    """Rough plain text from an html snippet: one line per paragraph or list item."""
    text = re.sub(r"(?i)<br\s*/?>|</(p|li|h[1-6]|div|tr)>", "\n", fragment)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    lines = (re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines())
    return "\n".join(line for line in lines if line)


def _notes(params: dict[str, str], text: str, client: httpx.Client) -> str:
    pattern = params.get("notes")
    if not pattern:
        return ""
    if params.get("notes_url"):
        try:
            text = _get(client, params["notes_url"]).text
        except SourceError:
            return ""  # notes are a nice-to-have; the version check still counts
    found = _match(pattern, text) or ""
    return html_to_text(found) if "<" in found or "&" in found else found.strip()


def _crc(value: str | None) -> str | None:
    return value.upper() if value else None


def _web_regex(params: dict[str, str], client: httpx.Client) -> SourceResult:
    url = params["url"]
    text = _get(client, url).text
    version = _match(params["version"], text)
    if not version:
        raise SourceError(f"no version found on {url}; the page may have changed")
    patch_url = None
    if params.get("patch"):
        patch = _match(params["patch"], text)
        if not patch:
            raise SourceError(f"no patch link found on {url}; the page may have changed")
        patch_url = params.get("patch_url", "{patch}").format(patch=patch)
    return SourceResult(
        version=version,
        patch_url=patch_url,
        sha256=_match(params.get("sha256"), text),
        source_crc32=_crc(_match(params.get("source_crc32"), text)),
        target_crc32=_crc(_match(params.get("target_crc32"), text)),
        page_url=params.get("page", url),
        notes=_notes(params, text, client),
    )


def _github_release(params: dict[str, str], client: httpx.Client) -> SourceResult:
    repo = params["repo"]
    release = _get(client, f"https://api.github.com/repos/{repo}/releases/latest").json()
    version = str(release.get("tag_name", "")).strip()
    if not version:
        raise SourceError(f"latest release of {repo} has no tag")
    pattern = params.get("asset")
    patch_url = None
    if pattern:
        pattern = pattern.replace("{version}", re.escape(version))
        for asset in release.get("assets", []):
            if re.fullmatch(pattern, asset["name"]):
                patch_url = asset["browser_download_url"]
                break
        if patch_url is None:
            raise SourceError(f"release {version} of {repo} has no asset matching {pattern}")
    return SourceResult(
        version=version,
        patch_url=patch_url,
        sha256=None,
        source_crc32=None,
        target_crc32=None,
        page_url=release.get("html_url", f"https://github.com/{repo}/releases"),
        notes=release.get("body") or "",
    )


def check_source(spec: SourceSpec, client: httpx.Client) -> SourceResult:
    match spec.type:
        case "web_regex":
            return _web_regex(spec.params, client)
        case "github_release":
            return _github_release(spec.params, client)
    raise SourceError(f"unknown source type {spec.type!r}")


def download(url: str, dest: Path, client: httpx.Client, expect_sha256: str | None) -> Path:
    sha = hashlib.sha256()
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with client.stream("GET", url) as response:
            if response.status_code != 200:
                raise SourceError(f"{url} answered HTTP {response.status_code}")
            with open(dest, "wb") as f:
                for chunk in response.iter_bytes(1 << 20):
                    sha.update(chunk)
                    f.write(chunk)
    except httpx.HTTPError as exc:
        dest.unlink(missing_ok=True)
        raise SourceError(f"download of {url} failed: {exc}") from exc
    except SourceError:
        dest.unlink(missing_ok=True)
        raise
    if expect_sha256 and sha.hexdigest() != expect_sha256.lower():
        dest.unlink(missing_ok=True)
        raise SourceError(f"sha256 mismatch for {url}")
    return dest
