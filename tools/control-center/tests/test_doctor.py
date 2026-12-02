"""Doctor checks are read-only and catch the obvious gaps."""

from __future__ import annotations

from pathlib import Path

from control_center import catalog
from control_center.config import Config, PolicyConfig, RulesetConfig
from control_center.doctor import _policy_allows, _ruleset_ok
from control_center.gh import Gh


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


def test_ruleset_requires_compliance_check() -> None:
    cfg = Config(repo_root=Path("."), repo="o/r", ruleset=RulesetConfig())
    ruleset = {
        "enforcement": "active",
        "rules": [
            {
                "type": "required_status_checks",
                "parameters": {
                    "required_status_checks": [{"context": "compliance-check"}]
                },
            }
        ],
    }
    assert _ruleset_ok(ruleset, cfg)[0] is True
    ruleset["rules"][0]["parameters"]["required_status_checks"] = []
    assert _ruleset_ok(ruleset, cfg)[0] is False
