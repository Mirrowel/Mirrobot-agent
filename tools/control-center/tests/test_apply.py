"""Apply respects live state and refuses to start on a resolution error."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from control_center.apply import (
    _merge_policy,
    _merge_ruleset,
    apply_all,
    apply_labels,
    apply_secrets,
    apply_variables,
)
from control_center.config import Config, PolicyConfig, RulesetConfig
from control_center.gh import Gh


class Runner:
    def __init__(
        self,
        secrets: list[str] | None = None,
        variables: dict[str, str] | None = None,
        labels: list[dict[str, str]] | None = None,
    ):
        self.secrets = secrets or []
        self.variables = variables or {}
        self.labels = labels or []
        self.calls: list[dict[str, Any]] = []

    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
        self.calls.append({"args": args, "stdin": kwargs.get("input")})
        out = "[]"
        if "secret" in args and "list" in args:
            out = json.dumps([{"name": name, "updatedAt": "now"} for name in self.secrets])
        elif "variable" in args and "list" in args:
            out = json.dumps(
                [{"name": name, "value": value, "updatedAt": "now"} for name, value in self.variables.items()]
            )
        elif "label" in args and "list" in args:
            out = json.dumps(self.labels)
        return subprocess.CompletedProcess(args, 0, stdout=out, stderr="")

    def writes(self, kind: str, name: str) -> list[list[str]]:
        return [
            call["args"]
            for call in self.calls
            if kind in call["args"]
            and ("set" in call["args"] or "delete" in call["args"])
            and name in call["args"]
        ]


def _config(tmp_path: Path, **kwargs: Any) -> Config:
    (tmp_path / "custom_providers.json").write_text(
        '{"model":"p/m","permission":{"bash":{"*":"allow"}}}', encoding="utf-8"
    )
    return Config(repo_root=tmp_path, repo="o/r", dry_run=False, **kwargs)


def test_existing_state_key_is_not_rotated(tmp_path: Path) -> None:
    runner = Runner(secrets=["OPENCODE_CONFIG_JSON", "SESSION_STATE_KEY"])
    gh = Gh(repo="o/r", dry_run=False, runner=runner)
    cfg = _config(tmp_path)
    result = apply_secrets(cfg, gh)
    assert not result.errors
    assert runner.writes("secret", "SESSION_STATE_KEY") == []
    assert runner.writes("secret", "OPENCODE_CONFIG_JSON")


def test_existing_variable_is_preserved_unless_overridden(tmp_path: Path) -> None:
    runner = Runner(variables={"AGENT_PAUSED": "true", "CONTEXT_LIMITS_JSON": "{}"})
    gh = Gh(repo="o/r", dry_run=False, runner=runner)
    cfg = _config(tmp_path)
    apply_variables(cfg, gh)
    assert runner.writes("variable", "AGENT_PAUSED") == []

    runner = Runner(variables={"AGENT_PAUSED": "true"})
    gh = Gh(repo="o/r", dry_run=False, runner=runner)
    cfg = _config(tmp_path, variables={"AGENT_PAUSED": "false"})
    apply_variables(cfg, gh)
    assert runner.writes("variable", "AGENT_PAUSED")


def test_prompt_variable_reads_the_variables_table(tmp_path: Path) -> None:
    runner = Runner()
    gh = Gh(repo="o/r", dry_run=False, runner=runner)
    cfg = _config(tmp_path, variables={"CONTENT_PACKS": "owner/pack@main"})
    result = apply_variables(cfg, gh)
    assert not result.errors
    assert runner.writes("variable", "CONTENT_PACKS")


def test_optional_prompt_variable_is_skipped(tmp_path: Path) -> None:
    runner = Runner()
    gh = Gh(repo="o/r", dry_run=False, runner=runner)
    cfg = _config(tmp_path)
    result = apply_variables(cfg, gh)
    assert not result.errors
    assert runner.writes("variable", "CONTENT_PACKS") == []


def test_apply_all_makes_no_writes_on_a_resolution_error(tmp_path: Path) -> None:
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "labels.txt").write_text(
        "bug|d73a4a|type|agent|Something is wrong\n", encoding="utf-8"
    )
    runner = Runner()
    gh = Gh(repo="o/r", dry_run=False, runner=runner)
    cfg = _config(tmp_path, variables={"AGENT_PAUSED_PARTS_JSON": "{bad"})
    result = apply_all(cfg, gh)
    assert result.errors
    writes = [
        call["args"]
        for call in runner.calls
        if any(word in call["args"] for word in {"set", "delete", "create"})
        or ("api" in call["args"] and "-X" in call["args"])
    ]
    assert writes == []


def test_apply_all_stops_on_a_bad_palette(tmp_path: Path) -> None:
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "labels.txt").write_text("bad-line\n", encoding="utf-8")
    runner = Runner()
    gh = Gh(repo="o/r", dry_run=False, runner=runner)
    cfg = _config(tmp_path)
    result = apply_all(cfg, gh)
    assert result.errors
    assert runner.calls == []


def test_an_invalid_local_source_is_an_error(tmp_path: Path) -> None:
    (tmp_path / "custom_providers.json").write_text("{bad", encoding="utf-8")
    runner = Runner(secrets=["OPENCODE_CONFIG_JSON"])
    gh = Gh(repo="o/r", dry_run=False, runner=runner)
    cfg = Config(repo_root=tmp_path, repo="o/r", dry_run=False)
    result = apply_secrets(cfg, gh)
    assert any("OPENCODE_CONFIG_JSON" in error for error in result.errors)


def test_merge_ruleset_preserves_extra_rules_and_checks() -> None:
    cfg = Config(repo_root=Path("."), repo="o/r", ruleset=RulesetConfig())
    payload = {
        "name": "Base branch protection",
        "target": "branch",
        "enforcement": "active",
        "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
        "bypass_actors": [
            {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}
        ],
        "rules": [
            {"type": "deletion"},
            {"type": "non_fast_forward"},
            {
                "type": "pull_request",
                "parameters": {"required_approving_review_count": 0},
            },
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": True,
                    "required_status_checks": [{"context": "compliance-check"}],
                },
            },
        ],
    }
    current = {
        "id": 9,
        "node_id": "RRS_9",
        "_links": {"self": {"href": "x"}},
        "name": "Base branch protection",
        "target": "branch",
        "enforcement": "active",
        "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
        "bypass_actors": [{"actor_id": 2, "actor_type": "RepositoryRole", "bypass_mode": "always"}],
        "rules": [
            {"type": "copilot_code_review"},
            {
                "type": "required_status_checks",
                "parameters": {"required_status_checks": [{"context": "custom"}]},
            },
        ],
    }
    merged = _merge_ruleset(current, payload)
    assert set(merged) == {"name", "target", "enforcement", "conditions", "bypass_actors", "rules"}
    types = {rule["type"] for rule in merged["rules"]}
    assert "copilot_code_review" in types
    checks = next(
        rule for rule in merged["rules"] if rule["type"] == "required_status_checks"
    )["parameters"]["required_status_checks"]
    contexts = {item["context"] for item in checks}
    assert contexts == {"compliance-check"}
    assert merged["conditions"]["ref_name"]["include"] == ["~DEFAULT_BRANCH"]
    assert {b["actor_id"] for b in merged["bypass_actors"]} == {5}


def test_merge_policy_preserves_extra_rules() -> None:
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
    current = {
        "name": cfg.policy.name,
        "enforcement": "disabled",
        "conditions": {"workflow_path": {"include": [".github/workflows/custom.yml"]}},
        "rules": [{"type": "other_rule", "parameters": {}}],
    }
    current["id"] = 9
    current["created_at"] = "now"
    merged = _merge_policy(current, payload)
    assert set(merged) == {"name", "enforcement", "conditions", "rules"}
    assert "other_rule" in {rule["type"] for rule in merged["rules"]}
    assert merged["conditions"]["workflow_path"]["include"] == list(cfg.policy.workflows)


def test_unseeded_literal_is_not_written(tmp_path: Path) -> None:
    runner = Runner()
    gh = Gh(repo="o/r", dry_run=False, runner=runner)
    cfg = _config(tmp_path)
    apply_variables(cfg, gh)
    assert runner.writes("variable", "OPENSHARE_SNAPSHOT") == []
    assert runner.writes("variable", "REVIEW_DRAFT_PRS") == []


def test_label_repair_updates_drift(tmp_path: Path) -> None:
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "labels.txt").write_text(
        "bug|d73a4a|type|agent|Something is wrong\n", encoding="utf-8"
    )
    runner = Runner(labels=[{"name": "bug", "color": "000000", "description": "old"}])
    gh = Gh(repo="o/r", dry_run=False, runner=runner)
    cfg = Config(repo_root=tmp_path, repo="o/r", dry_run=False)
    result = apply_labels(cfg, gh, repair=True)
    assert not result.errors
    assert any(
        call["args"][:3] == ["gh", "label", "edit"] and "bug" in call["args"]
        for call in runner.calls
    )
