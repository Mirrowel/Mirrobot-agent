"""Plan semantics: preservation, explicit writes, labels, policy, ruleset."""

from __future__ import annotations

import json
from pathlib import Path

from control_center.apply import (
    plan_all,
    plan_labels,
    plan_policy,
    plan_ruleset,
    plan_secret_delete,
    plan_secrets,
    plan_variable_delete,
    plan_variable_set,
    plan_variables,
)
from control_center.config import Config
from control_center.diff import ApplyResult
from control_center.gh import Gh
from conftest import FakeRunner

PALETTE = "bug|d73a4a|kind|agent|Something isn't working\n"


def _config(tmp_path: Path, **kwargs) -> Config:
    (tmp_path / "custom_providers.json").write_text(
        '{"model":"p/m","permission":{"bash":{"*":"allow"}}}', encoding="utf-8"
    )
    (tmp_path / "token.txt").write_text("ghp_" + "a" * 36, encoding="utf-8")
    (tmp_path / ".github").mkdir(exist_ok=True)
    (tmp_path / ".github" / "labels.txt").write_text(PALETTE, encoding="utf-8")
    return Config(repo_root=tmp_path, repo="o/r", dry_run=False, **kwargs)


def test_existing_secrets_are_preserved_by_default(tmp_path: Path) -> None:
    runner = FakeRunner(secrets=["OPENCODE_CONFIG_JSON"])
    plan = plan_secrets(_config(tmp_path), Gh(repo="o/r", dry_run=False, runner=runner))
    assert "OPENCODE_CONFIG_JSON" not in [c.target for c in plan.changes]
    assert any("OPENCODE_CONFIG_JSON: set; preserved" in s for s in plan.skipped)


def test_reset_re_sets_existing_secrets(tmp_path: Path) -> None:
    runner = FakeRunner(secrets=["OPENCODE_CONFIG_JSON"])
    plan = plan_secrets(_config(tmp_path), Gh(repo="o/r", dry_run=False, runner=runner), reset=True)
    assert {c.target: c.op for c in plan.changes} == {
        "OPENCODE_CONFIG_JSON": "update",
        "ACCOUNT_GH_TOKEN": "create",
        "SESSION_STATE_KEY": "create",
    }


def test_state_key_is_never_rotated_by_a_plain_apply(tmp_path: Path) -> None:
    runner = FakeRunner(secrets=["SESSION_STATE_KEY"])
    plan = plan_all(_config(tmp_path), Gh(repo="o/r", dry_run=False, runner=runner), reset_secrets=True)
    assert "SESSION_STATE_KEY" not in [c.target for c in plan.changes]
    staged = plan_secrets(
        _config(tmp_path),
        Gh(repo="o/r", dry_run=False, runner=runner),
        only={"SESSION_STATE_KEY"},
        prompt_values={"SESSION_STATE_KEY": "b" * 128},
    )
    assert [c.op for c in staged.changes] == ["update"]


def test_absent_state_key_is_generated(tmp_path: Path) -> None:
    runner = FakeRunner()
    plan = plan_secrets(_config(tmp_path), Gh(repo="o/r", dry_run=False, runner=runner))
    change = next(c for c in plan.changes if c.target == "SESSION_STATE_KEY")
    assert change.op == "create"
    assert "generated" in change.new


def test_secret_delete_is_a_plan(tmp_path: Path) -> None:
    runner = FakeRunner(secrets=["OPENSHARE_CONFIG_JSON"])
    gh = Gh(repo="o/r", dry_run=False, runner=runner)
    result = plan_secret_delete(gh, "OPENSHARE_CONFIG_JSON").execute()
    assert result.actions[0].detail == "deleted"
    assert runner.writes("secret", "OPENSHARE_CONFIG_JSON") and "delete" in runner.writes("secret", "OPENSHARE_CONFIG_JSON")[0]


def test_variables_preserved_unless_overridden(tmp_path: Path) -> None:
    runner = FakeRunner(variables={"AGENT_PAUSED": "true"})
    gh = Gh(repo="o/r", dry_run=False, runner=runner)
    plan = plan_variables(_config(tmp_path), gh)
    assert "AGENT_PAUSED" not in [c.target for c in plan.changes]
    plan = plan_variables(_config(tmp_path, variables={"AGENT_PAUSED": "false"}), gh)
    change = next(c for c in plan.changes if c.target == "AGENT_PAUSED")
    assert (change.old, change.new) == ("true", "false")
    executed = plan.execute()
    assert executed.actions and runner.writes("variable", "AGENT_PAUSED")


def test_variable_delete_and_set(tmp_path: Path) -> None:
    runner = FakeRunner()
    gh = Gh(repo="o/r", dry_run=False, runner=runner)
    plan_variable_delete(gh, "CONTENT_PACKS", "x").execute()
    assert "delete" in runner.writes("variable", "CONTENT_PACKS")[0]
    plan_variable_set(gh, "OPEN_TRIGGERING", "false", None).execute()
    assert runner.writes("variable", "OPEN_TRIGGERING")


def test_labels_create_and_repair(tmp_path: Path) -> None:
    runner = FakeRunner(labels=[{"name": "bug", "color": "000000", "description": "old"}])
    plan = plan_labels(_config(tmp_path), Gh(repo="o/r", dry_run=False, runner=runner))
    assert [(c.op, c.target) for c in plan.changes] == [("update", "bug")]
    assert plan.changes[0].old == "000000  old"
    runner = FakeRunner()
    plan = plan_labels(_config(tmp_path), Gh(repo="o/r", dry_run=False, runner=runner))
    assert [c.op for c in plan.changes] == ["create"]


def test_invalid_palette_stops_the_plan(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    (tmp_path / ".github" / "labels.txt").write_text("bug|zz|kind|agent|x\n", encoding="utf-8")
    plan = plan_all(cfg, Gh(repo="o/r", dry_run=False, runner=FakeRunner()))
    assert plan.errors and not plan.changes


def test_policy_plan_creates_then_skips_when_unchanged(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    live = {
        "id": 7,
        "name": cfg.policy.name,
        "enforcement": "active",
        "conditions": {"workflow_path": {"include": list(cfg.policy.workflows), "exclude": []}},
        "rules": [{"type": "restrict_action_events", "parameters": {"allowed_events": ["pull_request_target"]}}],
    }
    runner = FakeRunner(policies=[live])
    gh = Gh(repo="o/r", dry_run=False, runner=runner)
    assert any("unchanged" in s for s in plan_policy(cfg, gh).skipped)
    live["enforcement"] = "disabled"
    runner = FakeRunner(policies=[live])
    plan = plan_policy(cfg, Gh(repo="o/r", dry_run=False, runner=runner))
    assert plan.changes[0].op == "update"
    assert '-  "enforcement": "disabled",' in "\n".join(plan.changes[0].lines())
    runner = FakeRunner()
    plan = plan_policy(cfg, Gh(repo="o/r", dry_run=False, runner=runner))
    assert plan.changes[0].op == "create"
    plan.execute()
    assert any("-X" in call["args"] for call in runner.calls)


def test_ruleset_plan_preserves_other_rules_and_replaces_managed(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    live = {
        "id": 3,
        "node_id": "RRS",
        "name": cfg.ruleset.name,
        "target": "branch",
        "enforcement": "active",
        "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
        "bypass_actors": [{"actor_id": 2, "actor_type": "RepositoryRole", "bypass_mode": "always"}],
        "rules": [{"type": "copilot_code_review"}],
    }
    runner = FakeRunner(rulesets=[live])
    plan = plan_ruleset(cfg, Gh(repo="o/r", dry_run=False, runner=runner))
    new = json.loads(plan.changes[0].new)
    assert "copilot_code_review" in {r["type"] for r in new["rules"]}
    assert new["conditions"]["ref_name"]["include"] == list(cfg.ruleset.branches)
    assert [b["actor_id"] for b in new["bypass_actors"]] == [2, 5]
    assert [b["bypass_mode"] for b in new["bypass_actors"]] == ["always", "exempt"]
    assert "node_id" not in new and "id" not in new


def test_unchanged_ruleset_produces_no_diff(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    runner = FakeRunner()
    payload = plan_ruleset(cfg, Gh(repo="o/r", dry_run=True, runner=runner)).changes[0].new
    live = json.loads(payload)
    live["id"] = 3
    live["conditions"]["ref_name"]["include"] = list(reversed(live["conditions"]["ref_name"]["include"]))
    plan = plan_ruleset(cfg, Gh(repo="o/r", dry_run=True, runner=FakeRunner(rulesets=[live])))
    assert not plan.changes and any("unchanged" in s for s in plan.skipped)


def test_plan_all_writes_nothing_on_errors(tmp_path: Path) -> None:
    cfg = _config(tmp_path, variables={"AGENT_PAUSED_PARTS_JSON": "{bad"})
    runner = FakeRunner()
    result = plan_all(cfg, Gh(repo="o/r", dry_run=False, runner=runner)).execute()
    assert result.errors
    assert [c for c in runner.calls if "set" in c["args"] or "create" in c["args"]] == []


def test_apply_result_counts_ok_actions() -> None:
    from control_center.gh import Action

    assert ApplyResult(actions=[Action("x", "y"), Action("x", "z", ok=False)]).ok == 1
