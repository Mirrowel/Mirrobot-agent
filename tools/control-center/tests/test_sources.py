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
