"""Entry point: python -m hackwatch --config hacks.yaml"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

import uvicorn

from hackwatch.config import load_config
from hackwatch.installer import reconcile
from hackwatch.loop import check_forever, finish_install, start_background
from hackwatch.notify import Notifier
from hackwatch.romm import RomM
from hackwatch.sources import make_client
from hackwatch.store import Store
from hackwatch.syncthing import Syncthing
from hackwatch.web import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="hackwatch")
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )

    config = load_config(args.config)
    settings = config.settings
    store = Store(settings.data_dir / "state" / "hackwatch.sqlite")
    reconcile(store, settings)
    for hack in config.hacks:
        store.seed(hack.id, hack.installed_versions, hack.installed_file)

    client = make_client()
    notifier = Notifier(settings.pushover_token, settings.pushover_user, client)
    syncthing = Syncthing(settings.syncthing_url, settings.syncthing_config, client)

    romm = (
        RomM(settings.romm_url, settings.romm_token, client)
        if settings.romm_url and settings.romm_token
        else None
    )

    def after_install(hack, pending, result):
        start_background(
            lambda: finish_install(settings, syncthing, notifier, romm, hack, pending, result),
            f"finish-{hack.id}",
        )

    start_background(lambda: check_forever(config, store, client, notifier), "checks")
    app = create_app(config, store, notifier, after_install=after_install)
    uvicorn.run(app, host="0.0.0.0", port=settings.port, log_level="info")


if __name__ == "__main__":
    main()
