"""Doctor checks are read-only and catch the obvious gaps."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from control_center.config import Config, PolicyConfig, RulesetConfig
from control_center.doctor import (
    Report,
    _check_entries,
    _check_labels,
    _check_policy,
    _check_ruleset,
    _check_workflows,
    _policy_allows,
    _ruleset_ok,
)
from control_center.gh import Gh


class Runner:
    def __init__(
        self, secrets=None, variables=None, labels_ok=True, rulesets=None, secret_fail=False, labels=None
    ):
        self.secrets = secrets or []
        self.variables = variables or {}
        self.labels_ok = labels_ok
        self.rulesets = rulesets or []
        self.secret_fail = secret_fail
        self.labels = labels or []

    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
        if "secret" in args and "list" in args:
            if self.secret_fail:
                return subprocess.CompletedProcess(args, 1, stdout="", stderr="forbidden")
            return subprocess.CompletedProcess(
                args, 0, stdout=json.dumps([{"name": n, "updatedAt": ""} for n in self.secrets]), stderr=""
            )
        if "variable" in args and "list" in args:
            return subprocess.CompletedProcess(
                args,
                0,
                stdout=json.dumps(
                    [{"name": n, "value": v, "updatedAt": ""} for n, v in self.variables.items()]
                ),
                stderr="",
            )
        if "label" in args and "list" in args:
            if not self.labels_ok:
                return subprocess.CompletedProcess(args, 1, stdout="", stderr="forbidden")
            return subprocess.CompletedProcess(args, 0, stdout=json.dumps(self.labels), stderr="")
        if "api" in args and any("actions/policies" in str(a) for a in args):
            return subprocess.CompletedProcess(
                args, 0, stdout=json.dumps({"policies": []}), stderr=""
            )
        if "api" in args and any(str(a).endswith("/rulesets") for a in args):
            return subprocess.CompletedProcess(args, 0, stdout=json.dumps(self.rulesets), stderr="")
        return subprocess.CompletedProcess(args, 0, stdout="[]", stderr="")


def test_policy_requires_both_workflows_and_the_event() -> None:
    cfg = Config(repo_root=Path("."), repo="o/r", policy=PolicyConfig())
    payload = {
        "name": cfg.policy.name,
        "enforcement": "active",
        "conditions": {
            "workflow_path": {"include": list(cfg.policy.workflows), "exclude": []}
        },
        "rules": [
            {
                "type": "restrict_action_events",
                "parameters": {"allowed_events": ["pull_request_target"]},
            }
        ],
    }
    assert _policy_allows(payload, cfg)[0] is True
    payload["conditions"]["workflow_path"]["include"] = [".github/workflows/other.yml"]
    assert _policy_allows(payload, cfg)[0] is False
    payload["conditions"]["workflow_path"]["include"] = list(cfg.policy.workflows)
    payload["rules"][0]["parameters"]["allowed_events"] = ["push"]
    assert _policy_allows(payload, cfg)[0] is False
    push_cfg = Config(
        repo_root=Path("."),
        repo="o/r",
        policy=PolicyConfig(allowed_events=["push"]),
    )
    assert _policy_allows(payload, push_cfg)[0] is True
    payload["rules"][0]["parameters"]["allowed_events"] = ["pull_request_target"]
    assert _policy_allows(payload, push_cfg)[0] is False


def _ruleset(cfg: Config) -> dict:
    return {
        "enforcement": "active",
        "conditions": {"ref_name": {"include": list(cfg.ruleset.branches), "exclude": []}},
        "rules": [
            {"type": "pull_request", "parameters": {}},
            {
                "type": "required_status_checks",
                "parameters": {
                    "required_status_checks": [{"context": "compliance-check"}]
                },
            },
        ],
    }


def test_ruleset_requires_compliance_check() -> None:
    cfg = Config(repo_root=Path("."), repo="o/r", ruleset=RulesetConfig())
    ruleset = _ruleset(cfg)
    assert _ruleset_ok(ruleset, cfg)[0] is True
    ruleset["rules"][1]["parameters"]["required_status_checks"] = []
    assert _ruleset_ok(ruleset, cfg)[0] is False


def test_ruleset_requires_the_pull_request_rule_and_branches() -> None:
    cfg = Config(repo_root=Path("."), repo="o/r", ruleset=RulesetConfig())
    ruleset = _ruleset(cfg)
    ruleset["rules"] = [rule for rule in ruleset["rules"] if rule["type"] != "pull_request"]
    assert _ruleset_ok(ruleset, cfg)[0] is False
    ruleset = _ruleset(cfg)
    ruleset["conditions"]["ref_name"]["include"] = ["~DEFAULT_BRANCH"]
    assert _ruleset_ok(ruleset, cfg)[0] is False


def test_doctor_does_not_claim_an_unrelated_ruleset(tmp_path: Path) -> None:
    cfg = Config(repo_root=tmp_path, repo="o/r")
    gh = Gh(repo="o/r", dry_run=True, runner=Runner(rulesets=[{"name": "Other", "id": 1}]))
    report = Report()
    _check_ruleset(report, cfg, gh)
    check = next(c for c in report.checks if c.name == "Ruleset")
    assert check.status == "warn"
    assert "Base branch protection" in check.detail
    assert "Other" in check.detail


def test_label_list_failure_is_reported_not_raised(tmp_path: Path) -> None:
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "labels.txt").write_text(
        "bug|d73a4a|type|agent|Something is wrong\n", encoding="utf-8"
    )
    cfg = Config(repo_root=tmp_path, repo="o/r")
    gh = Gh(repo="o/r", dry_run=True, runner=Runner(labels_ok=False))
    report = Report()
    _check_labels(report, cfg, gh)
    check = next(c for c in report.checks if c.name == "Label palette")
    assert check.status == "warn"
    assert "cannot list labels" in check.detail


def test_workflows_check_has_one_row(tmp_path: Path) -> None:
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    cfg = Config(repo_root=tmp_path, repo="o/r")
    report = Report()
    _check_workflows(report, cfg)
    assert [c for c in report.checks if c.name == "Workflows"] == [report.checks[0]]
    assert report.checks[0].status == "warn"


def test_identity_pair_is_required(tmp_path: Path) -> None:
    cfg = Config(repo_root=tmp_path, repo="o/r")
    gh = Gh(repo="o/r", dry_run=True, runner=Runner())
    report = Report()
    _check_entries(report, cfg, gh)
    check = next(c for c in report.checks if c.name == "Identity pair")
    assert check.status == "fail"


def test_invalid_live_variable_fails(tmp_path: Path) -> None:
    cfg = Config(repo_root=tmp_path, repo="o/r")
    gh = Gh(repo="o/r", dry_run=True, runner=Runner(variables={"OPENSHARE_PASSIVE": "yes"}))
    report = Report()
    _check_entries(report, cfg, gh)
    check = next(c for c in report.checks if c.name == "OPENSHARE_PASSIVE")
    assert check.status == "fail"


def test_identity_check_is_skipped_when_secret_list_fails(tmp_path: Path) -> None:
    cfg = Config(repo_root=tmp_path, repo="o/r")
    gh = Gh(repo="o/r", dry_run=True, runner=Runner(secret_fail=True))
    report = Report()
    _check_entries(report, cfg, gh)
    assert not [c for c in report.checks if c.name == "Identity pair"]
    assert any(c.name == "Secrets" and c.status == "warn" for c in report.checks)


def test_invalid_local_source_is_reported(tmp_path: Path) -> None:
    (tmp_path / "custom_providers.json").write_text("{bad", encoding="utf-8")
    cfg = Config(repo_root=tmp_path, repo="o/r")
    gh = Gh(repo="o/r", dry_run=True, runner=Runner(secrets=["OPENCODE_CONFIG_JSON"]))
    report = Report()
    _check_entries(report, cfg, gh)
    check = next(c for c in report.checks if c.name == "OPENCODE_CONFIG_JSON")
    assert check.status == "warn"
    assert "invalid" in check.detail


def test_both_identities_are_ok_for_the_compliance_split(tmp_path: Path) -> None:
    cfg = Config(repo_root=tmp_path, repo="o/r")
    gh = Gh(
        repo="o/r",
        dry_run=True,
        runner=Runner(secrets=["ACCOUNT_GH_TOKEN", "BOT_APP_ID", "BOT_PRIVATE_KEY"]),
    )
    report = Report()
    _check_entries(report, cfg, gh)
    check = next(c for c in report.checks if c.name == "Identity pair")
    assert check.status == "ok"
    assert "compliance split" in check.detail


def test_doctor_checks_carry_fix_actions(tmp_path: Path) -> None:
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "labels.txt").write_text(
        "bug|d73a4a|type|agent|Something is wrong\n", encoding="utf-8"
    )
    cfg = Config(repo_root=tmp_path, repo="o/r")
    gh = Gh(
        repo="o/r",
        dry_run=True,
        runner=Runner(labels=[{"name": "bug", "color": "000000", "description": "old"}]),
    )
    report = Report()
    _check_labels(report, cfg, gh)
    assert next(c for c in report.checks if c.name == "Label palette").action == "labels"
    report = Report()
    _check_policy(report, cfg, gh)
    assert next(c for c in report.checks if c.name == "Actions policy").action == "policy"
    report = Report()
    _check_ruleset(report, cfg, gh)
    assert next(c for c in report.checks if c.name == "Ruleset").action == "ruleset"


def test_ruleset_integration_id_is_checked() -> None:
    cfg = Config(
        repo_root=Path("."),
        repo="o/r",
        ruleset=RulesetConfig(required_status_integration_id=42),
    )
    ruleset = _ruleset(cfg)
    ruleset["rules"][1]["parameters"]["required_status_checks"][0]["integration_id"] = 42
    assert _ruleset_ok(ruleset, cfg)[0] is True
    ruleset["rules"][1]["parameters"]["required_status_checks"][0]["integration_id"] = 7
    assert _ruleset_ok(ruleset, cfg)[0] is False
