from pathlib import Path

import pytest

from hackwatch.config import ConfigError, load_config

EXAMPLE = Path(__file__).parent.parent / "hacks.example.yaml"


@pytest.fixture
def pushover_env(monkeypatch):
    monkeypatch.setenv("PUSHOVER_TOKEN", "app-token")
    monkeypatch.setenv("PUSHOVER_USER", "user-key")


def test_load_example_config(pushover_env):
    config = load_config(EXAMPLE)
    hacks = {hack.id: hack for hack in config.hacks}
    assert len(hacks) == 5
    bb2 = hacks["bb2-definitive"]
    assert len(bb2.chain) == 2
    assert bb2.chain[0].base == "Pokemon - Black Version 2 (USA, Europe) (NDSi Enhanced).nds"
    assert hacks["unbound"].mode == "notify"
    assert config.settings.port == 8895
    assert config.settings.pushover_user == "user-key"


def test_missing_pushover_env_raises(monkeypatch):
    monkeypatch.delenv("PUSHOVER_TOKEN", raising=False)
    monkeypatch.delenv("PUSHOVER_USER", raising=False)
    with pytest.raises(ConfigError, match="PUSHOVER_TOKEN"):
        load_config(EXAMPLE)
