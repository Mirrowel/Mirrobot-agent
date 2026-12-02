"""OpenShare config loading, validation and the bundle target."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from control_center.config import Config
from control_center.gh import Gh
from control_center.openshare import (
    BUNDLE_DEV,
    OpenShareError,
    OpenShareSettings,
    bundle_target,
    load_settings,
    save_settings,
    describe_bundle,
)

EXAMPLE = {
    "servers": {"https://your-openshare-worker.example.com": {"token": "osk_scoped_token_here"}},
    "authLogin": "mirrobot",
    "authPassword": "choose-a-viewer-password",
    "ttlHours": 2160,
    "shareMode": "all",
    "urlFileFormat": "json",
    "modelLabel": "$Provider/$Model",
    "announceStderr": False,
    "meta": {"repo": "${GITHUB_REPOSITORY}"},
}


def _write_example(tmp_path: Path) -> None:
    path = tmp_path / ".github" / "plugins" / "openshare.ci.EXAMPLE.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(EXAMPLE), encoding="utf-8")


class Runner:
    def __init__(self, variables: dict[str, str] | None = None) -> None:
        self.variables = variables or {}

    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
        out = "[]"
        if "variable" in args and "list" in args:
            out = json.dumps(
                [{"name": n, "value": v, "updatedAt": ""} for n, v in self.variables.items()]
            )
        return subprocess.CompletedProcess(args, 0, stdout=out, stderr="")


def test_starter_example_is_not_configured(tmp_path: Path) -> None:
    _write_example(tmp_path)
    cfg = Config(repo_root=tmp_path, repo="o/r")
    settings = load_settings(cfg)
    assert settings.exists is False
    assert settings.configured is False
    assert settings.worker_url == "https://your-openshare-worker.example.com"


def test_validation_requires_real_values(tmp_path: Path) -> None:
    _write_example(tmp_path)
    cfg = Config(repo_root=tmp_path, repo="o/r")
    settings = load_settings(cfg)
    with pytest.raises(OpenShareError):
        save_settings(cfg, settings)


def test_save_preserves_unknown_keys(tmp_path: Path) -> None:
    _write_example(tmp_path)
    cfg = Config(repo_root=tmp_path, repo="o/r")
    settings = load_settings(cfg)
    settings.raw["custom"] = "keep"
    settings.worker_url = "https://share.example.com"
    settings.token = "osk_scoped_real_token"
    settings.auth_password = "viewer-password"
    settings.meta = {"repo": "${GITHUB_REPOSITORY}", "lane": "${GITHUB_WORKFLOW}"}
    path, minified = save_settings(cfg, settings)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["custom"] == "keep"
    assert data["servers"] == {"https://share.example.com": {"token": "osk_scoped_real_token"}}
    assert "urlFile" not in data
    assert json.loads(minified)["authPassword"] == "viewer-password"


def test_bundle_target_master_deletes_and_dev_sets(tmp_path: Path) -> None:
    cfg = Config(repo_root=tmp_path, repo="o/r")
    gh = Gh(repo="o/r", dry_run=True, runner=Runner({"OPENSHARE_BUNDLE_URL": BUNDLE_DEV}))
    action = bundle_target(gh, "master")
    assert action is not None
    assert action.detail == "would delete"
    gh = Gh(repo="o/r", dry_run=True, runner=Runner())
    action = bundle_target(gh, "dev")
    assert action is not None
    assert action.target == "OPENSHARE_BUNDLE_URL"
    assert describe_bundle(BUNDLE_DEV) == "official dev branch"
    assert describe_bundle("") == "released master (default)"


def test_bundle_target_rejects_bad_custom_url(tmp_path: Path) -> None:
    cfg = Config(repo_root=tmp_path, repo="o/r")
    gh = Gh(repo="o/r", dry_run=True, runner=Runner())
    with pytest.raises(OpenShareError):
        bundle_target(gh, "custom", "not-a-url")
