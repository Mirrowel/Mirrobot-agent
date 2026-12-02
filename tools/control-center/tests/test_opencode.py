"""OpenCode config editor and Magic Context helpers."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from control_center import opencode
from control_center.config import Config
from control_center.diff import mask

EXAMPLE = {
    "$schema": "https://opencode.ai/config.json",
    "provider": {
        "your-provider": {
            "options": {"apiKey": "sk-replace-with-your-provider-api-key"},
            "models": {"your-model": {}},
        }
    },
    "model": "your-provider/your-model",
    "plugin": [],
    "permission": {"bash": {"*": "allow", "sudo*": "deny"}, "read": {"*": "allow"}},
}


def _setup(tmp_path: Path, live: dict | None = None) -> Config:
    example = tmp_path / ".github" / "actions" / "bot-setup" / "permissions.example.json"
    example.parent.mkdir(parents=True)
    example.write_text(json.dumps(EXAMPLE), encoding="utf-8")
    (tmp_path / ".github" / "actions" / "bot-setup" / "permission-drift.py").write_text(
        "import json,sys\nfrom fnmatch import fnmatchcase\n"
        "def section_rules(v):\n    return [('*', v)] if isinstance(v, str) else ([(str(k), str(x)) for k, x in v.items()] if isinstance(v, dict) else [])\n"
        "def verdict(rules, probe):\n    v='allow'\n    for p,x in rules:\n        if fnmatchcase(probe, p): v=x\n    return v\n",
        encoding="utf-8",
    )
    (tmp_path / "magic_context.EXAMPLE.jsonc").write_text(
        '// comment\n{"compaction": {"enabled": true,}, "historian": {"opencode": {"model": {"model": "p/m"}}}}\n',
        encoding="utf-8",
    )
    if live is not None:
        (tmp_path / "custom_providers.json").write_text(json.dumps(live), encoding="utf-8")
    return Config(repo_root=tmp_path, repo="o/r")


def test_missing_config_loads_as_none_and_creates_from_example(tmp_path: Path) -> None:
    cfg = _setup(tmp_path)
    assert opencode.load(cfg) is None
    text = opencode.create_from_example(cfg)
    path = tmp_path / "custom_providers.json"
    path.write_text(text, encoding="utf-8")
    oc = opencode.load(cfg)
    assert oc is not None and oc.model == "your-provider/your-model"
    assert oc.providers[0].key_state == "placeholder"


def test_masked_never_shows_a_key(tmp_path: Path) -> None:
    cfg = _setup(tmp_path, {"provider": {"p": {"options": {"apiKey": "sk-live-secret"}, "models": {"m": {}}}}, "model": "p/m"})
    oc = opencode.load(cfg)
    assert "sk-live-secret" not in oc.masked_pretty()
    assert oc.masked()["provider"]["p"]["options"]["apiKey"] == "***"


def test_add_provider_set_key_and_save_minified(tmp_path: Path) -> None:
    cfg = _setup(tmp_path, {"model": "p/m"})
    oc = opencode.load(cfg)
    oc.set_model("my/provider-one")
    oc.set_plugins(["@cortexkit/opencode-magic-context@1.0.0"])
    oc.set_instructions(["~/_instructions.md"])
    oc.add_provider("my", "https://api.example.com", "sk-new", ["provider-one"])
    oc.set_api_key("my", "sk-rotated")
    oc.save()
    text = (tmp_path / "custom_providers.json").read_text(encoding="utf-8")
    assert "\n" not in text.strip()
    data = json.loads(text)
    assert data["provider"]["my"]["options"]["apiKey"] == "sk-rotated"
    assert data["provider"]["my"]["models"] == {"provider-one": {}}
    assert data["plugin"] == ["@cortexkit/opencode-magic-context@1.0.0"]
    with pytest.raises(opencode.OpenCodeError):
        oc.add_provider("bad/id", "", "", [])


def test_drift_missing_and_merge_follow_the_example(tmp_path: Path) -> None:
    cfg = _setup(tmp_path)
    live = {"bash": {"*": "allow"}, "read": {"*": "allow"}}
    count, described, error = opencode.drift(cfg, live)
    assert error == "" and count == 1 and "sudo*" in described[0]
    assert opencode.missing_rules(cfg, live) == [("bash", "sudo*", "deny")]
    merged = opencode.merged_permission(cfg, live)
    assert merged["bash"] == {"*": "allow", "sudo*": "deny"}
    assert opencode.drift(cfg, merged)[0] == 0


def test_permission_text_validation() -> None:
    with pytest.raises(opencode.OpenCodeError):
        opencode.permission_from_text("{bad")
    with pytest.raises(opencode.OpenCodeError):
        opencode.permission_from_text('{"bash": ["list"]}')
    assert opencode.permission_from_text('{"bash": {"*": "allow"}}') == {"bash": {"*": "allow"}}


def test_magic_context_example_and_validation(tmp_path: Path) -> None:
    cfg = _setup(tmp_path)
    text = opencode.magic_create_from_example(cfg)
    data = opencode.validate_magic(text)
    assert data["compaction"]["enabled"] is True
    assert opencode.magic_plugin_listed(None) is False
    oc = opencode.OpenCodeConfig(Path("x"), True, {"plugin": ["@cortexkit/opencode-magic-context@1"]})
    assert opencode.magic_plugin_listed(oc) is True
    opencode.save_magic(cfg, text)
    assert opencode.magic_path(cfg).exists()
    with pytest.raises(opencode.OpenCodeError):
        opencode.validate_magic("{not json")


def test_mask_leaves_non_secret_keys(tmp_path: Path) -> None:
    assert mask({"models": {"gpt": {"name": "G"}}, "$schema": "s"}) == {
        "models": {"gpt": {"name": "G"}},
        "$schema": "s",
    }
