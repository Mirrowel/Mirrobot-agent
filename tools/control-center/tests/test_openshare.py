"""OpenShare config is lossless, masked, and talks to the worker."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from control_center import openshare
from control_center.config import Config
from control_center.diff import mask
from control_center.gh import Gh
from conftest import FakeRunner

EXAMPLE = {
    "_comment": "template",
    "servers": {
        "https://your-openshare-worker.example.com": {"token": "osk_scoped_token_here"},
        "https://backup.example.com": {"token": "osk_backup"},
    },
    "authLogin": "mirrobot",
    "authPassword": "choose-a-viewer-password",
    "ttlHours": 2160,
    "shareMode": "all",
    "urlFileFormat": "json",
    "modelLabel": "$Provider/$Model",
    "announceStderr": False,
    "urlFile": "/tmp/x",
    "custom": {"keep": True},
    "meta": {"repo": "${GITHUB_REPOSITORY}", "extra": "keep"},
}


def _config(tmp_path: Path) -> Config:
    plugins = tmp_path / ".github" / "plugins"
    plugins.mkdir(parents=True)
    (plugins / openshare.EXAMPLE_PATH.split("/")[-1]).write_text(json.dumps(EXAMPLE), encoding="utf-8")
    return Config(repo_root=tmp_path, repo="o/r")


def test_payload_preserves_extra_servers_meta_and_unknown_keys(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    s = openshare.load_settings(cfg)
    assert s.servers == EXAMPLE["servers"] and s.original_url == s.worker_url
    s.worker_url, s.token = "https://new.example.com", "osk_new"
    s.meta = {**s.meta, "lane": "${GITHUB_WORKFLOW}"}
    payload = openshare.build_payload(s)
    assert payload["servers"] == {
        "https://backup.example.com": {"token": "osk_backup"},
        "https://new.example.com": {"token": "osk_new"},
    }
    assert payload["meta"] == {"repo": "${GITHUB_REPOSITORY}", "extra": "keep", "lane": "${GITHUB_WORKFLOW}"}
    assert payload["urlFile"] == "/tmp/x" and payload["custom"] == {"keep": True}
    assert "_comment" not in payload
    masked = openshare.masked(s)
    assert masked["servers"]["https://new.example.com"]["token"] == "***"
    assert masked["authPassword"] == "***" and masked["authLogin"] == "***"

def test_validation_requires_real_values(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    s = openshare.load_settings(cfg)
    with pytest.raises(openshare.OpenShareError):
        openshare.save_settings(cfg, s)
    s.worker_url, s.token, s.auth_password = "https://share.example.com", "osk_real", "viewer-password"
    path, minified = openshare.save_settings(cfg, s)
    assert json.loads(minified)["authLogin"] == "mirrobot"
    assert path.exists()


def bundle(gh, mode, custom=""):
    return openshare.bundle_target(gh, mode, custom)


def test_bundle_target(tmp_path: Path) -> None:
    gh = Gh(repo="o/r", dry_run=True, runner=FakeRunner(variables={"OPENSHARE_BUNDLE_URL": openshare.BUNDLE_DEV}))
    assert bundle(gh, "master").detail == "would delete"
    assert bundle(gh, "dev") is None
    with pytest.raises(openshare.OpenShareError):
        bundle(Gh(repo="o/r", dry_run=True, runner=FakeRunner()), "custom", "nope")


def test_worker_health_and_mint(monkeypatch) -> None:
    calls: list[tuple] = []

    def fake(url, *, method="GET", body=None, bearer=""):
        calls.append((url, method, body, bearer))
        if url.endswith("/health"):
            return 200, {"ok": True, "version": "1.2.3", "maxTtlHours": 2160}
        return 200, {"ok": True, "token": "osk_minted"}

    monkeypatch.setattr(openshare, "_request", fake)
    assert openshare.worker_health("https://w.example.com/") == (True, "reachable, OpenShare 1.2.3, max TTL 2160h", 2160)
    assert openshare.mint_scoped_token("https://w.example.com", "full-token", "cc") == "osk_minted"
    assert calls[1][2]["kind"] == "scoped" and calls[1][3] == "full-token"
    monkeypatch.setattr(openshare, "_request", lambda *a, **k: (401, {"ok": False, "error": "invalid token"}))
    assert openshare.worker_health("https://w.example.com")[0] is False
    with pytest.raises(openshare.OpenShareError):
        openshare.mint_scoped_token("https://w.example.com", "bad", "cc")


def test_mask_hides_token_in_nested_servers() -> None:
    assert mask({"servers": {"u": {"token": "t"}}})["servers"]["u"]["token"] == "***"
