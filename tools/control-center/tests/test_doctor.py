"""Doctor checks are read-only, report the right screen and flag real gaps."""

from __future__ import annotations

import json
from pathlib import Path

from control_center import files, openshare
from control_center.config import Config, PolicyConfig, RulesetConfig
from control_center.doctor import (
    Report,
    _check_compliance,
    _check_entries,
    _check_labels,
    _check_openshare,
    _check_policy,
    _check_ruleset,
    _check_workflows,
    _policy_allows,
    _ruleset_ok,
    run_doctor,
)
from control_center.gh import Gh
from conftest import FakeRunner

PALETTE = "bug|d73a4a|kind|agent|Something isn't working\n"


def _ruleset(cfg: Config) -> dict:
    return {
        "name": cfg.ruleset.name,
        "enforcement": "active",
        "conditions": {"ref_name": {"include": list(cfg.ruleset.branches), "exclude": []}},
        "bypass_actors": [{"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}],
        "rules": [
            {"type": "deletion"},
            {"type": "non_fast_forward"},
            {"type": "pull_request", "parameters": {"required_approving_review_count": 0}},
            {
                "type": "required_status_checks",
                "parameters": {"required_status_checks": [{"context": "compliance-check"}]},
            },
        ],
    }


def test_policy_checks_configured_events() -> None:
    cfg = Config(repo_root=Path("."), repo="o/r", policy=PolicyConfig())
    payload = {
        "enforcement": "active",
        "conditions": {"workflow_path": {"include": list(cfg.policy.workflows)}},
        "rules": [{"type": "restrict_action_events", "parameters": {"allowed_events": ["push"]}}],
    }
    assert _policy_allows(payload, cfg)[0] is False
    push_cfg = Config(repo_root=Path("."), repo="o/r", policy=PolicyConfig(allowed_events=["push"]))
    assert _policy_allows(payload, push_cfg)[0] is True


def test_ruleset_requires_every_protection() -> None:
    cfg = Config(repo_root=Path("."), repo="o/r", ruleset=RulesetConfig())
    ruleset = _ruleset(cfg)
    assert _ruleset_ok(ruleset, cfg)[0] is True
    for mutate in (
        lambda r: r["rules"].pop(0),  # no deletion rule
        lambda r: r["rules"][2]["parameters"].update(required_approving_review_count=1),
        lambda r: r["rules"][2]["parameters"].update(require_last_push_approval=True),
        lambda r: r["bypass_actors"].clear(),
        lambda r: r["conditions"]["ref_name"].update(include=["refs/heads/main"]),
        lambda r: r["rules"].pop(3),
    ):
        broken = _ruleset(cfg)
        mutate(broken)
        assert _ruleset_ok(broken, cfg)[0] is False
    pinned = Config(repo_root=Path("."), repo="o/r", ruleset=RulesetConfig(required_status_integration_id=42))
    ruleset = _ruleset(pinned)
    ruleset["rules"][3]["parameters"]["required_status_checks"][0]["integration_id"] = 42
    assert _ruleset_ok(ruleset, pinned)[0] is True
    ruleset["rules"][3]["parameters"]["required_status_checks"][0]["integration_id"] = 7
    assert _ruleset_ok(ruleset, pinned)[0] is False


def test_doctor_does_not_claim_an_unrelated_ruleset(tmp_path: Path) -> None:
    cfg = Config(repo_root=tmp_path, repo="o/r")
    gh = Gh(repo="o/r", dry_run=True, runner=FakeRunner(rulesets=[{"name": "Other", "id": 1}]))
    report = Report()
    _check_ruleset(report, cfg, gh)
    check = report.find("Ruleset")
    assert check.status == "warn" and "Other" in check.detail and check.action == "ruleset"


def test_missing_policy_offers_the_fix(tmp_path: Path) -> None:
    cfg = Config(repo_root=tmp_path, repo="o/r")
    report = Report()
    _check_policy(report, cfg, Gh(repo="o/r", dry_run=True, runner=FakeRunner()))
    assert report.find("Actions policy").action == "policy"


def test_label_palette_validation_follows_the_runtime(tmp_path: Path) -> None:
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "labels.txt").write_text("bug|d73a4a|type|agent|x\n", encoding="utf-8")
    cfg = Config(repo_root=tmp_path, repo="o/r")
    report = Report()
    _check_labels(report, cfg, Gh(repo="o/r", dry_run=True, runner=FakeRunner()))
    check = report.find("Label palette")
    assert check.status == "fail" and "unknown class" in check.detail
    (tmp_path / ".github" / "labels.txt").write_text(PALETTE, encoding="utf-8")
    report = Report()
    _check_labels(report, cfg, Gh(repo="o/r", dry_run=True, runner=FakeRunner(labels=[{"name": "bug", "color": "000000", "description": "x"}])))
    assert report.find("Label palette").action == "labels"


def test_compliance_index_is_checked(tmp_path: Path) -> None:
    (tmp_path / ".github").mkdir()
    cfg = Config(repo_root=tmp_path, repo="o/r")
    report = Report()
    _check_compliance(report, cfg)
    assert report.find("Compliance rules").status == "warn"
    (tmp_path / files.COMPLIANCE_PATH).write_text('[[document]]\nname = "R"\npath = "missing.md"\n', encoding="utf-8")
    report = Report()
    _check_compliance(report, cfg)
    assert report.find("Compliance rules").status == "fail"


def test_workflows_check_has_one_row(tmp_path: Path) -> None:
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    report = Report()
    _check_workflows(report, Config(repo_root=tmp_path, repo="o/r"))
    assert [c for c in report.checks if c.name == "Workflows"] == [report.checks[0]]


def test_identity_pair_is_required(tmp_path: Path) -> None:
    report = Report()
    _check_entries(report, Config(repo_root=tmp_path, repo="o/r"), Gh(repo="o/r", dry_run=True, runner=FakeRunner()))
    assert report.find("Identity pair").status == "fail"


def test_both_identities_are_the_compliance_split(tmp_path: Path) -> None:
    runner = FakeRunner(secrets=["ACCOUNT_GH_TOKEN", "BOT_APP_ID", "BOT_PRIVATE_KEY"])
    report = Report()
    _check_entries(report, Config(repo_root=tmp_path, repo="o/r"), Gh(repo="o/r", dry_run=True, runner=runner))
    assert report.find("Identity pair").status == "ok"
    assert report.find("Identity pair").screen == "secrets"


def test_invalid_live_variable_fails(tmp_path: Path) -> None:
    report = Report()
    _check_entries(
        report,
        Config(repo_root=tmp_path, repo="o/r"),
        Gh(repo="o/r", dry_run=True, runner=FakeRunner(variables={"OPENSHARE_PASSIVE": "yes"})),
    )
    assert report.find("OPENSHARE_PASSIVE").status == "fail"


def test_invalid_local_source_is_reported(tmp_path: Path) -> None:
    (tmp_path / "custom_providers.json").write_text("{bad", encoding="utf-8")
    report = Report()
    _check_entries(
        report,
        Config(repo_root=tmp_path, repo="o/r"),
        Gh(repo="o/r", dry_run=True, runner=FakeRunner(secrets=["OPENCODE_CONFIG_JSON"])),
    )
    assert "invalid" in report.find("OPENCODE_CONFIG_JSON").detail


def test_openshare_health_is_part_of_the_doctor(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / ".github" / "plugins").mkdir(parents=True)
    cfg = Config(repo_root=tmp_path, repo="o/r")
    report = Report()
    _check_openshare(report, cfg, Gh(repo="o/r"), set())
    assert report.find("OpenShare").status == "ok"
    (tmp_path / ".github" / "plugins" / "openshare.ci.config.json").write_text(
        json.dumps({"servers": {"https://w.example.com": {"token": "osk_real"}}, "authLogin": "a", "authPassword": "b"}),
        encoding="utf-8",
    )
    monkeypatch.setattr(openshare, "worker_health", lambda url: (False, "connection refused", 0))
    report = Report()
    _check_openshare(report, cfg, Gh(repo="o/r"), {"OPENSHARE_CONFIG_JSON"})
    assert report.find("OpenShare").status == "warn"
    monkeypatch.setattr(openshare, "worker_health", lambda url: (True, "reachable, OpenShare 1.0", 24))
    report = Report()
    _check_openshare(report, cfg, Gh(repo="o/r"), {"OPENSHARE_CONFIG_JSON"})
    assert "exceeds" in report.find("OpenShare").detail


def test_run_doctor_orders_failures_first(tmp_path: Path) -> None:
    report = run_doctor(Config(repo_root=tmp_path, repo="o/r"), Gh(repo="o/r", dry_run=True, runner=FakeRunner()))
    ranks = [c.rank for c in report.ordered()]
    assert ranks == sorted(ranks)
