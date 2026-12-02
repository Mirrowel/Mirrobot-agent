"""The gh gateway keeps values off the command line and honors dry run."""

from __future__ import annotations

import json
import subprocess
from typing import Any

from control_center.gh import Gh


class FakeRunner:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
        self.calls.append({"args": args, "stdin": kwargs.get("input")})
        out = "[]"
        if "secret" in args and "list" in args:
            out = json.dumps([{"name": "A", "updatedAt": "now"}])
        elif "variable" in args and "list" in args:
            out = json.dumps([{"name": "A", "value": "1", "updatedAt": "now"}])
        elif "label" in args and "list" in args:
            out = json.dumps([])
        return subprocess.CompletedProcess(args, 0, stdout=out, stderr="")


def test_secret_set_uses_stdin_and_no_value_in_argv() -> None:
    runner = FakeRunner()
    gh = Gh(repo="o/r", dry_run=False, runner=runner)
    gh.secret_set("OPENCODE_CONFIG_JSON", "super-secret-value")
    assert runner.calls, "gh was not called"
    args = runner.calls[-1]["args"]
    assert "super-secret-value" not in " ".join(args)
    assert runner.calls[-1]["stdin"] == "super-secret-value"


def test_variable_set_uses_stdin() -> None:
    runner = FakeRunner()
    gh = Gh(repo="o/r", dry_run=False, runner=runner)
    gh.variable_set("CONTENT_PACKS", "owner/pack@main")
    assert runner.calls[-1]["stdin"] == "owner/pack@main"
    assert "owner/pack@main" not in " ".join(runner.calls[-1]["args"])


def test_dry_run_records_without_calling() -> None:
    runner = FakeRunner()
    gh = Gh(repo="o/r", dry_run=True, runner=runner)
    action = gh.secret_set("A", "value")
    assert action.ok is True
    assert runner.calls == []
    assert gh.actions[-1].target == "A"


def test_secret_list_parses() -> None:
    gh = Gh(repo="o/r", dry_run=True, runner=FakeRunner())
    assert gh.secret_list() == {"A": "now"}


def test_api_write_dry_run() -> None:
    runner = FakeRunner()
    gh = Gh(repo="o/r", dry_run=True, runner=runner)
    action = gh.api_write("POST", "repos/o/r/actions/policies", {"name": "x"})
    assert action.ok is True
    assert runner.calls == []
