"""Config render, save and load round-trip."""

from __future__ import annotations

from pathlib import Path

import pytest

from control_center.config import (
    Config,
    ConfigError,
    Paths,
    load_config,
    render_config,
    save_config,
)


def test_render_roundtrip(tmp_path: Path) -> None:
    cfg = Config(
        repo_root=tmp_path,
        repo="owner/repo",
        dry_run=True,
        paths=Paths(
            custom_providers="custom.json",
            bot_private_key="keys/app.pem",
            artifact_pubkey="keys/public.pem",
        ),
        variables={"CONTENT_PACKS": "owner/pack@main"},
    )
    text = render_config(cfg)
    assert 'name = "owner/repo"' in text
    assert 'bot_private_key = "keys/app.pem"' in text
    target = save_config(cfg, tmp_path / "control-center.toml")
    loaded = load_config(tmp_path, target)
    assert loaded.repo == "owner/repo"
    assert loaded.dry_run is True
    assert loaded.paths.bot_private_key == "keys/app.pem"
    assert loaded.variables["CONTENT_PACKS"] == "owner/pack@main"


def test_secret_values_are_not_written(tmp_path: Path) -> None:
    cfg = Config(
        repo_root=tmp_path,
        repo="owner/repo",
        values={"BOT_APP_ID": "123"},
        variables={"CONTENT_PACKS": "owner/pack@main"},
    )
    text = render_config(cfg)
    assert "123" not in text
    assert "[values]" not in text


def test_save_preserves_unknown_keys_and_comments(tmp_path: Path) -> None:
    target = tmp_path / "control-center.toml"
    target.write_text(
        "# keep me\n"
        "[repo]\n"
        'name = "owner/repo"\n'
        'custom_key = "keep"\n'
        "[unknown]\n"
        'foo = "bar"\n'
        "[flags]\n"
        "dry_run = true\n",
        encoding="utf-8",
    )
    cfg = load_config(tmp_path, target)
    cfg.dry_run = False
    cfg.variables = {"CONTENT_PACKS": "owner/pack@main"}
    save_config(cfg, target)
    text = target.read_text(encoding="utf-8")
    assert "# keep me" in text
    assert 'custom_key = "keep"' in text
    assert "[unknown]" in text
    assert 'foo = "bar"' in text
    assert "dry_run = false" in text


def test_toml_booleans_are_normalized(tmp_path: Path) -> None:
    target = tmp_path / "control-center.toml"
    target.write_text(
        "[repo]\n"
        'name = "o/r"\n'
        "[variables]\n"
        "FOREIGN_MENTIONS_ENABLED = false\n"
        'CONTENT_PACKS = "owner/pack@main"\n',
        encoding="utf-8",
    )
    cfg = load_config(tmp_path, target)
    assert cfg.variables["FOREIGN_MENTIONS_ENABLED"] == "false"
    assert cfg.variables["CONTENT_PACKS"] == "owner/pack@main"


def test_unknown_variable_key_survives_save(tmp_path: Path) -> None:
    target = tmp_path / "control-center.toml"
    target.write_text(
        "[repo]\n"
        'name = "o/r"\n'
        "[variables]\n"
        "# keep this comment\n"
        'UNKNOWN_KEY = "x"\n',
        encoding="utf-8",
    )
    cfg = load_config(tmp_path, target)
    cfg.variables["CONTENT_PACKS"] = "owner/pack@main"
    save_config(cfg, target)
    text = target.read_text(encoding="utf-8")
    assert 'UNKNOWN_KEY = "x"' in text
    assert "# keep this comment" in text
    assert 'CONTENT_PACKS = "owner/pack@main"' in text


def test_malformed_config_is_a_config_error(tmp_path: Path) -> None:
    target = tmp_path / "control-center.toml"
    target.write_text(
        "[repo]\n"
        'name = "o/r"\n'
        "[ruleset]\n"
        'required_approvals = "x"\n',
        encoding="utf-8",
    )
    with pytest.raises(ConfigError):
        load_config(tmp_path, target)
