"""Config render, save and load round-trip."""

from __future__ import annotations

from pathlib import Path

from control_center.config import load_config, render_config, save_config


def test_render_roundtrip(tmp_path: Path) -> None:
    from control_center.config import Config, Paths

    cfg = Config(
        repo_root=tmp_path,
        repo="owner/repo",
        dry_run=True,
        paths=Paths(
            custom_providers="custom.json",
            bot_private_key="keys/app.pem",
            artifact_pubkey="keys/public.pem",
        ),
        values={"BOT_APP_ID": "123"},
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
    assert loaded.values["BOT_APP_ID"] == "123"
    assert loaded.variables["CONTENT_PACKS"] == "owner/pack@main"
