"""Load hacks.yaml plus secrets from the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml

StepKind = Literal["bps", "ups", "ips", "xdelta", "legacy_patcher", "notify"]
SourceType = Literal["github_release", "web_regex"]


class ConfigError(ValueError):
    pass


@dataclass(slots=True)
class Settings:
    data_dir: Path
    roms_dir: Path
    base_url: str
    port: int
    check_interval_hours: float
    guard_minutes: int
    renotify_hours: float
    syncthing_url: str
    syncthing_config: Path
    syncthing_folder: str
    handheld_device_id: str
    pushover_token: str
    pushover_user: str
    romm_url: str | None = None
    romm_token: str | None = None


@dataclass(slots=True)
class SourceSpec:
    type: SourceType
    params: dict[str, str]


@dataclass(slots=True)
class Step:
    id: str
    base: str | None
    source: SourceSpec
    kind: StepKind


@dataclass(slots=True)
class SaveDir:
    path: Path
    rename: bool


@dataclass(slots=True)
class Hack:
    id: str
    title: str
    platform: str
    ext: str
    mode: Literal["auto", "notify"]
    chain: list[Step]
    saves: list[SaveDir] = field(default_factory=list)
    installed_file: str | None = None
    installed_versions: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class Config:
    settings: Settings
    hacks: list[Hack]


def _env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ConfigError(f"{name} is not set")
    return value


def _settings(raw: dict[str, Any]) -> Settings:
    sync = raw.get("syncthing", {})
    return Settings(
        data_dir=Path(raw["data_dir"]),
        roms_dir=Path(raw["roms_dir"]),
        base_url=str(raw["base_url"]).rstrip("/"),
        port=int(raw.get("port", 8895)),
        check_interval_hours=float(raw.get("check_interval_hours", 6)),
        guard_minutes=int(raw.get("guard_minutes", 15)),
        renotify_hours=float(raw.get("renotify_hours", 24)),
        syncthing_url=str(sync.get("url", "http://127.0.0.1:8384")).rstrip("/"),
        syncthing_config=Path(sync.get("config", "/syncthing/config.xml")),
        syncthing_folder=str(sync.get("folder", "")),
        handheld_device_id=str(sync.get("device", "")),
        pushover_token=_env("PUSHOVER_TOKEN"),
        pushover_user=_env("PUSHOVER_USER"),
        romm_url=os.environ.get("ROMM_URL") or None,
        romm_token=os.environ.get("ROMM_TOKEN") or None,
    )


def _hack(raw: dict[str, Any]) -> Hack:
    chain = []
    for i, step in enumerate(raw["chain"]):
        source = dict(step["source"])
        chain.append(
            Step(
                id=str(step["id"]),
                base=step.get("base") if i == 0 else None,
                source=SourceSpec(
                    type=source.pop("type"), params={k: str(v) for k, v in source.items()}
                ),
                kind=step.get("kind", "notify"),
            )
        )
    if not chain:
        raise ConfigError(f"hack {raw.get('id')} has an empty chain")
    return Hack(
        id=str(raw["id"]),
        title=str(raw["title"]),
        platform=str(raw["platform"]),
        ext=str(raw["ext"]).lstrip("."),
        mode=raw.get("mode", "auto"),
        chain=chain,
        saves=[SaveDir(Path(s["path"]), bool(s.get("rename", True))) for s in raw.get("saves", [])],
        installed_file=raw.get("installed_file"),
        installed_versions={
            str(k): str(v) for k, v in (raw.get("installed_versions") or {}).items()
        },
    )


def load_config(path: Path) -> Config:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return Config(settings=_settings(raw["settings"]), hacks=[_hack(h) for h in raw["hacks"]])
