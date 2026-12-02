"""Source resolution and validation."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from control_center import catalog
from control_center.config import Config
from control_center.sources import SourceError, minify_json, resolve, strip_jsonc, validate


def test_minify_strict() -> None:
    assert minify_json('{ "a": 1, "b": [2] }') == '{"a":1,"b":[2]}'
    with pytest.raises(SourceError):
        minify_json('{"a": NaN}')


def test_strip_jsonc_comments_and_trailing_commas() -> None:
    raw = '{\n  // line\n  "a": "http://x", /* block */\n  "b": 1,\n}'
    assert json.loads(strip_jsonc(raw)) == {"a": "http://x", "b": 1}


def test_resolve_json_file(tmp_path: Path) -> None:
    (tmp_path / "custom_providers.json").write_text(
        '{"model":"p/m","permission":{"bash":{"*":"allow"}}}', encoding="utf-8"
    )
    cfg = Config(repo_root=tmp_path, repo="o/r")
    entry = catalog.BY_NAME["OPENCODE_CONFIG_JSON"]
    resolved = resolve(entry, cfg)
    assert json.loads(resolved.value)["model"] == "p/m"
    assert resolved.source.endswith("custom_providers.json")


def test_resolve_missing_file(tmp_path: Path) -> None:
    cfg = Config(repo_root=tmp_path, repo="o/r")
    with pytest.raises(SourceError):
        resolve(catalog.BY_NAME["ACCOUNT_GH_TOKEN"], cfg)


def test_generate_state_key(tmp_path: Path) -> None:
    cfg = Config(repo_root=tmp_path, repo="o/r")
    resolved = resolve(catalog.BY_NAME["SESSION_STATE_KEY"], cfg)
    assert len(resolved.value) == 128
    int(resolved.value, 16)


def test_validate_rejects_bad_boolean(tmp_path: Path) -> None:
    with pytest.raises(SourceError):
        validate(catalog.BY_NAME["OPENSHARE_PASSIVE"], "yes")


def test_jsonc_magic_context(tmp_path: Path) -> None:
    (tmp_path / "magic_context.config.jsonc").write_text(
        '{ // config\n "enabled": true, }', encoding="utf-8"
    )
    cfg = Config(repo_root=tmp_path, repo="o/r")
    resolved = resolve(catalog.BY_NAME["MAGIC_CONTEXT_CONFIG_JSON"], cfg)
    assert json.loads(resolved.value) == {"enabled": True}


def test_strip_jsonc_does_not_rewrite_strings() -> None:
    raw = '{"a": "x,]", "b": [1, 2,],}'
    assert json.loads(strip_jsonc(raw)) == {"a": "x,]", "b": [1, 2]}


def test_malformed_json_is_a_source_error() -> None:
    with pytest.raises(SourceError):
        validate(catalog.BY_NAME["AGENT_PAUSED_PARTS_JSON"], "{bad")


def test_pat_validator() -> None:
    entry = catalog.BY_NAME["ACCOUNT_GH_TOKEN"]
    validate(entry, "ghp_" + "a" * 36)
    with pytest.raises(SourceError):
        validate(entry, "not-a-token")


def test_pem_type_is_checked() -> None:
    private = "-----BEGIN PRIVATE KEY-----\nx\n-----END PRIVATE KEY-----"
    public = "-----BEGIN PUBLIC KEY-----\nx\n-----END PUBLIC KEY-----"
    validate(catalog.BY_NAME["BOT_PRIVATE_KEY"], private)
    validate(catalog.BY_NAME["SESSION_ARTIFACT_PUBKEY"], public)
    with pytest.raises(SourceError):
        validate(catalog.BY_NAME["BOT_PRIVATE_KEY"], public)
    with pytest.raises(SourceError):
        validate(catalog.BY_NAME["SESSION_ARTIFACT_PUBKEY"], private)


def test_pack_list_accepts_repo_specs() -> None:
    entry = catalog.BY_NAME["CONTENT_PACKS_PRIVATE"]
    validate(entry, "Owner/pack@main, https://example.test/pack.zip")
    with pytest.raises(SourceError):
        validate(entry, "not a pack")


def test_prompt_variable_reads_config_variables(tmp_path: Path) -> None:
    cfg = Config(repo_root=tmp_path, repo="o/r", variables={"CONTENT_PACKS": "Owner/pack@main"})
    resolved = resolve(catalog.BY_NAME["CONTENT_PACKS"], cfg)
    assert resolved.value == "Owner/pack@main"


def test_generate_can_be_disabled(tmp_path: Path) -> None:
    cfg = Config(repo_root=tmp_path, repo="o/r")
    resolved = resolve(catalog.BY_NAME["SESSION_STATE_KEY"], cfg, allow_generate=False)
    assert resolved.value == ""


def test_state_key_file_is_read(tmp_path: Path) -> None:
    key = "a" * 128
    (tmp_path / "state.key").write_text(key, encoding="utf-8")
    cfg = Config(repo_root=tmp_path, repo="o/r")
    cfg.paths.state_key = "state.key"
    resolved = resolve(catalog.BY_NAME["SESSION_STATE_KEY"], cfg)
    assert resolved.value == key


def test_staged_state_key_wins_over_the_file(tmp_path: Path) -> None:
    (tmp_path / "state.key").write_text("a" * 128, encoding="utf-8")
    cfg = Config(repo_root=tmp_path, repo="o/r")
    cfg.paths.state_key = "state.key"
    staged = "b" * 128
    resolved = resolve(catalog.BY_NAME["SESSION_STATE_KEY"], cfg, prompt_value=staged)
    assert resolved.value == staged


def test_nan_json_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(SourceError):
        validate(catalog.BY_NAME["AGENT_MODELS_JSON"], '{"a": NaN}')


def test_non_utf8_source_is_a_source_error(tmp_path: Path) -> None:
    (tmp_path / "token.txt").write_bytes("token".encode("utf-16"))
    cfg = Config(repo_root=tmp_path, repo="o/r")
    with pytest.raises(SourceError):
        resolve(catalog.BY_NAME["ACCOUNT_GH_TOKEN"], cfg)
