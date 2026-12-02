"""The control-center config: validation, round trip, profiles."""

from __future__ import annotations

from pathlib import Path

import pytest

from control_center.config import (
    Config,
    ConfigError,
    Paths,
    load_config,
    render_profile,
    render_saved,
    save_config,
)


def test_round_trip_keeps_known_values(tmp_path: Path) -> None:
    target = tmp_path / "control-center.toml"
    target.write_text(
        '[repo]\nname = "o/r"\n[flags]\ndry_run = false\nreset_secrets = true\n[paths]\ncustom_providers = "c.json"\n',
        encoding="utf-8",
    )
    cfg = load_config(tmp_path, target)
    assert cfg.dry_run is False and cfg.reset_secrets is True and cfg.paths.custom_providers == "c.json"
    _, text = render_saved(cfg, target)
    assert "reset_secrets = true" in text and 'custom_providers = "c.json"' in text


def test_save_preserves_unknown_keys_and_comments(tmp_path: Path) -> None:
    target = tmp_path / "control-center.toml"
    target.write_text(
        "# keep me\n[repo]\nname = \"o/r\"\ncustom_key = \"keep\"\n[flags]\ndry_run = true\n[unknown]\nfoo = \"bar\"\n",
        encoding="utf-8",
    )
    cfg = load_config(tmp_path, target)
    cfg.dry_run = False
    save_config(cfg, target)
    text = target.read_text(encoding="utf-8")
    assert "# keep me" in text and 'custom_key = "keep"' in text and "[unknown]" in text
    assert "dry_run = false" in text and "required_status_integration_id" in text


def test_unknown_variable_key_survives_save(tmp_path: Path) -> None:
    target = tmp_path / "control-center.toml"
    target.write_text('[repo]\nname = "o/r"\n[variables]\n# keep\nUNKNOWN_KEY = "x"\n', encoding="utf-8")
    cfg = load_config(tmp_path, target)
    cfg.variables["CONTENT_PACKS"] = "owner/pack@main"
    save_config(cfg, target)
    text = target.read_text(encoding="utf-8")
    assert 'UNKNOWN_KEY = "x"' in text and "# keep" in text and 'CONTENT_PACKS = "owner/pack@main"' in text


def test_malformed_config_is_a_config_error(tmp_path: Path) -> None:
    target = tmp_path / "control-center.toml"
    target.write_text('[repo]\nname = "o/r"\n[ruleset]\nrequired_approvals = "x"\n', encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(tmp_path, target)
    target.write_text("[repo]\nname = ", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(tmp_path, target)


def test_another_repository_needs_a_profile(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "control-center.toml"
    target.write_text('[repo]\nname = "o/r"\n', encoding="utf-8")
    monkeypatch.setattr("control_center.config.detect_repo", lambda root: "o/r")
    with pytest.raises(ConfigError, match="profiles"):
        load_config(tmp_path, target, repo="other/proxy")
    target.write_text(
        '[repo]\nname = "o/r"\n[profiles."other/proxy".paths]\ncustom_providers = "proxy.json"\n[profiles."other/proxy"]\n',
        encoding="utf-8",
    )
    cfg = load_config(tmp_path, target, repo="other/proxy")
    assert cfg.repo == "other/proxy" and cfg.paths.custom_providers == "proxy.json" and cfg.profile == "other/proxy"
    assert load_config(tmp_path, target).paths.custom_providers == "custom_providers.json"


def test_save_profile_writes_a_profile_table(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("control_center.config.detect_repo", lambda root: "o/r")
    target = tmp_path / "control-center.toml"
    target.write_text('[repo]\nname = "o/r"\n', encoding="utf-8")
    cfg = load_config(tmp_path, target)
    cfg.repo = "other/proxy"
    cfg.paths.custom_providers = "proxy.json"
    _, text = render_profile(cfg)
    assert '[profiles."other/proxy"' in text and 'custom_providers = "proxy.json"' in text
    target.write_text(text, encoding="utf-8")
    loaded = load_config(tmp_path, target, repo="other/proxy")
    assert loaded.paths.custom_providers == "proxy.json"


def test_copy_is_independent() -> None:
    cfg = Config(repo_root=Path("."), repo="o/r", variables={"A": "1"})
    clone = cfg.copy()
    clone.variables["A"] = "2"
    clone.paths.bot_token = "x"
    assert cfg.variables["A"] == "1" and cfg.paths.bot_token == "token.txt"
    assert isinstance(clone.paths, Paths)
