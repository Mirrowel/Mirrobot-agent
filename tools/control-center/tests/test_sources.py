"""Resolving a catalog entry to the value that reaches GitHub."""

from __future__ import annotations

from pathlib import Path

import pytest

from control_center import catalog
from control_center.config import Config
from control_center.sources import SourceError, minify_json, resolve, strip_jsonc, validate


def test_minify_rejects_non_json() -> None:
    assert minify_json('{"a": 1, "b": [1, 2]}') == '{"a":1,"b":[1,2]}'
    with pytest.raises(SourceError):
        minify_json("{bad")


def test_strip_jsonc_keeps_commas_inside_strings() -> None:
    assert strip_jsonc('{ "a": "x,]y", // c\n "b": 2, } /* d */') == '{ "a": "x,]y", \n "b": 2 } '


def test_file_json_strips_and_minifies(tmp_path: Path) -> None:
    (tmp_path / "custom_providers.json").write_text('{ "model": "p/m" }\n', encoding="utf-8")
    cfg = Config(repo_root=tmp_path, repo="o/r")
    assert resolve(catalog.BY_NAME["OPENCODE_CONFIG_JSON"], cfg).value == '{"model":"p/m"}'


def test_missing_file_is_a_missing_error(tmp_path: Path) -> None:
    cfg = Config(repo_root=tmp_path, repo="o/r")
    with pytest.raises(SourceError) as exc:
        resolve(catalog.BY_NAME["ACCOUNT_GH_TOKEN"], cfg)
    assert exc.value.missing


def test_prompt_variable_reads_config_variables(tmp_path: Path) -> None:
    cfg = Config(repo_root=tmp_path, repo="o/r", variables={"CONTENT_PACKS": "Owner/pack@main"})
    assert resolve(catalog.BY_NAME["CONTENT_PACKS"], cfg).value == "Owner/pack@main"


def test_generate_can_be_disabled(tmp_path: Path) -> None:
    cfg = Config(repo_root=tmp_path, repo="o/r")
    assert resolve(catalog.BY_NAME["SESSION_STATE_KEY"], cfg, allow_generate=False).value == ""


def test_state_key_file_and_staged_value(tmp_path: Path) -> None:
    (tmp_path / "state.key").write_text("a" * 128, encoding="utf-8")
    cfg = Config(repo_root=tmp_path, repo="o/r")
    cfg.paths.state_key = "state.key"
    assert resolve(catalog.BY_NAME["SESSION_STATE_KEY"], cfg).value == "a" * 128
    assert resolve(catalog.BY_NAME["SESSION_STATE_KEY"], cfg, prompt_value="b" * 128).value == "b" * 128


def test_nan_json_is_rejected() -> None:
    with pytest.raises(SourceError):
        validate(catalog.BY_NAME["AGENT_MODELS_JSON"], '{"a": NaN}')


def test_non_utf8_source_is_a_source_error(tmp_path: Path) -> None:
    (tmp_path / "token.txt").write_bytes("token".encode("utf-16"))
    with pytest.raises(SourceError):
        resolve(catalog.BY_NAME["ACCOUNT_GH_TOKEN"], Config(repo_root=tmp_path, repo="o/r"))


def test_pat_must_be_classic() -> None:
    entry = catalog.BY_NAME["ACCOUNT_GH_TOKEN"]
    assert validate(entry, "ghp_" + "a" * 36) == []
    assert validate(entry, "f" * 40) == []
    with pytest.raises(SourceError, match="classic"):
        validate(entry, "github_pat_" + "A" * 40)
    with pytest.raises(SourceError):
        validate(entry, "not-a-token")


def test_pem_type_is_checked() -> None:
    with pytest.raises(SourceError):
        validate(catalog.BY_NAME["SESSION_ARTIFACT_PUBKEY"], "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----")
    with pytest.raises(SourceError):
        validate(catalog.BY_NAME["BOT_PRIVATE_KEY"], "-----BEGIN PUBLIC KEY-----\nabc\n-----END PUBLIC KEY-----")


def test_private_packs_accept_repo_specs_and_urls() -> None:
    entry = catalog.BY_NAME["CONTENT_PACKS_PRIVATE"]
    assert validate(entry, "https://h/x.zip, Owner/pack@main") == []
    with pytest.raises(SourceError):
        validate(entry, "not a spec")


def test_permission_drift_is_described(tmp_path: Path) -> None:
    script = tmp_path / ".github" / "actions" / "bot-setup" / "permission-drift.py"
    script.parent.mkdir(parents=True)
    script.write_text(
        "def section_rules(v):\n    return [('*', v)] if isinstance(v, str) else ([(str(k), str(x)) for k, x in v.items()] if isinstance(v, dict) else [])\n"
        "def verdict(rules, probe):\n    v='allow'\n    for p,x in rules:\n        if p == '*' or p == probe: v=x\n    return v\n",
        encoding="utf-8",
    )
    script.with_name("permissions.example.json").write_text(
        '{"permission": {"bash": {"*": "allow", "sudo*": "deny"}}}', encoding="utf-8"
    )
    entry = catalog.BY_NAME["OPENCODE_CONFIG_JSON"]
    warnings = validate(entry, '{"model": "p/m", "permission": {"bash": {"*": "allow"}}}', repo_root=tmp_path)
    assert any("sudo*" in warning for warning in warnings)
    assert validate(entry, '{"model": "p/m", "permission": {"bash": {"*": "allow", "sudo*": "deny"}}}', repo_root=tmp_path) == []
