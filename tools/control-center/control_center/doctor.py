"""Read-only setup doctor.

Each check reports ok, warn or fail and names the place to fix it. Nothing here
writes to GitHub.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Literal

from . import catalog
from .config import Config
from .gh import Gh, GhError
from .sources import SourceError, resolve

Status = Literal["ok", "warn", "fail"]


@dataclass
class Check:
    """One doctor result."""

    name: str
    status: Status
    detail: str
    fix: str = ""
    group: str = "general"


@dataclass
class Report:
    """The full doctor report."""

    checks: list[Check] = field(default_factory=list)

    @property
    def ok(self) -> int:
        return sum(1 for c in self.checks if c.status == "ok")

    @property
    def warn(self) -> int:
        return sum(1 for c in self.checks if c.status == "warn")

    @property
    def fail(self) -> int:
        return sum(1 for c in self.checks if c.status == "fail")

    def add(self, check: Check) -> None:
        self.checks.append(check)


def _policy_allows(policy: dict, config: Config) -> tuple[bool, str]:
    include = ((policy.get("conditions") or {}).get("workflow_path") or {}).get("include") or []
    missing = [w for w in config.policy.workflows if w not in include]
    if missing:
        return False, f"workflow_path is missing {', '.join(missing)}"
    events: list[str] = []
    for rule in policy.get("rules") or []:
        if rule.get("type") == "restrict_action_events":
            events = ((rule.get("parameters") or {}).get("allowed_events") or [])
    if "pull_request_target" not in events:
        return False, "pull_request_target is not in allowed_events"
    if policy.get("enforcement") != "active":
        return False, f"enforcement is {policy.get('enforcement') or 'absent'}"
    return True, "pull_request_target is allowed for both PR-event workflows"


def _check_policy(report: Report, config: Config, gh: Gh) -> None:
    try:
        data = gh.api_read(f"repos/{config.repo}/actions/policies?has_parents=true")
    except GhError as exc:
        report.add(Check("Actions policy", "warn", f"cannot read: {exc}", "Repo settings -> Actions -> Policies"))
        return
    policies = (data or {}).get("policies") if isinstance(data, dict) else None
    if policies is None:
        report.add(Check("Actions policy", "warn", "unexpected response", "Repo settings -> Actions -> Policies"))
        return
    match = next(
        (p for p in policies if p.get("name") == config.policy.name),
        None,
    )
    if match is None:
        report.add(
            Check(
                "Actions policy",
                "warn",
                "no matching policy; GitHub blocks pull_request_target on public repos by default",
                "Apply the Actions policy from the Repo screen",
            )
        )
        return
    if match.get("id"):
        try:
            match = gh.api_read(
                f"repos/{config.repo}/actions/policies/{match['id']}"
            ) or match
        except GhError:
            pass
    ok, detail = _policy_allows(match, config)
    report.add(
        Check(
            "Actions policy",
            "ok" if ok else "warn",
            detail,
            "Update the policy from the Repo screen",
            group="repository",
        )
    )


def _ruleset_ok(ruleset: dict, config: Config) -> tuple[bool, str]:
    rules = ruleset.get("rules") or []
    checks: list[str] = []
    for rule in rules:
        if rule.get("type") == "required_status_checks":
            params = rule.get("parameters") or {}
            checks = [c.get("context", "") for c in params.get("required_status_checks") or []]
    missing = [c for c in config.ruleset.required_status_checks if c not in checks]
    if missing:
        return False, f"required status is missing {', '.join(missing)}"
    if ruleset.get("enforcement") != "active":
        return False, f"enforcement is {ruleset.get('enforcement') or 'absent'}"
    return True, "required status check is active"


def _check_ruleset(report: Report, config: Config, gh: Gh) -> None:
    try:
        data = gh.api_read(f"repos/{config.repo}/rulesets")
    except GhError as exc:
        report.add(Check("Ruleset", "warn", f"cannot read: {exc}", "Repo settings -> Rules"))
        return
    rulesets = data if isinstance(data, list) else []
    match = next((r for r in rulesets if r.get("name") == config.ruleset.name), None)
    if match is None and rulesets:
        match = rulesets[0]
    if match is None:
        report.add(
            Check(
                "Ruleset",
                "warn",
                "no ruleset found; merges are not gated by compliance-check",
                "Apply the ruleset from the Repo screen",
                group="repository",
            )
        )
        return
    detail_dict = match
    if "rules" not in detail_dict and match.get("id"):
        try:
            detail_dict = gh.api_read(f"repos/{config.repo}/rulesets/{match['id']}")
        except GhError:
            pass
    ok, detail = _ruleset_ok(detail_dict, config)
    report.add(
        Check(
            "Ruleset",
            "ok" if ok else "warn",
            f"{match.get('name')}: {detail}",
            "Update the ruleset from the Repo screen",
            group="repository",
        )
    )


def _check_labels(report: Report, config: Config, gh: Gh) -> None:
    palette = config.repo_root / ".github" / "labels.txt"
    if not palette.exists():
        report.add(Check("Label palette", "warn", "no .github/labels.txt", "Add the palette file"))
        return
    wanted: dict[str, tuple[str, str]] = {}
    for line in palette.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("|")
        if len(parts) != 5:
            report.add(Check("Label palette", "fail", f"malformed line: {line[:60]}", "Fix .github/labels.txt"))
            return
        wanted[parts[0]] = (parts[1].lstrip("#"), parts[4])
    live = {l.get("name"): l for l in gh.label_list()}
    missing = [n for n in wanted if n not in live]
    drift = [
        n
        for n, (color, desc) in wanted.items()
        if n in live
        and (
            str(live[n].get("color", "")).lower() != color.lower()
            or str(live[n].get("description", "")) != desc
        )
    ]
    if missing:
        report.add(
            Check(
                "Label palette",
                "warn",
                f"{len(missing)} missing label(s): {', '.join(missing[:6])}",
                "Run the bootstrap or seed labels from the Repo screen",
                group="repository",
            )
        )
    elif drift:
        report.add(
            Check(
                "Label palette",
                "warn",
                f"{len(drift)} label(s) differ in color or description: {', '.join(drift[:6])}",
                "Recreate them or edit the live labels",
                group="repository",
            )
        )
    else:
        report.add(Check("Label palette", "ok", f"{len(wanted)} labels match", group="repository"))


def _check_entries(report: Report, config: Config, gh: Gh) -> None:
    try:
        secret_names = set(gh.secret_list())
    except GhError as exc:
        report.add(Check("Secrets", "warn", f"cannot list secrets: {exc}", "Check gh auth"))
        secret_names = set()
    try:
        variable_values = gh.variable_list()
    except GhError as exc:
        report.add(Check("Variables", "warn", f"cannot list variables: {exc}", "Check gh auth"))
        variable_values = {}

    for entry in catalog.SECRETS:
        present = entry.name in secret_names
        try:
            resolved = resolve(entry, config, gh=gh)
        except SourceError as exc:
            if present:
                report.add(
                    Check(
                        entry.name,
                        "ok",
                        "set (no local source configured)",
                        group="secrets",
                    )
                )
            elif entry.required:
                report.add(Check(entry.name, "warn", str(exc), "Pick the source file", group="secrets"))
            else:
                report.add(Check(entry.name, "ok", "optional and absent", group="secrets"))
            continue
        except Exception as exc:  # noqa: BLE001 - a doctor must keep going
            report.add(Check(entry.name, "warn", f"cannot resolve: {exc}", group="secrets"))
            continue
        if entry.source == "prompt" and not resolved.value:
            if present:
                report.add(Check(entry.name, "ok", "set (prompt source)", group="secrets"))
            else:
                report.add(Check(entry.name, "ok", "optional and absent", group="secrets"))
            continue
        state = "ok" if present else ("warn" if entry.required else "ok")
        detail = "set" if present else ("missing" if entry.required else "optional, not set")
        if resolved.warnings:
            detail += "; " + "; ".join(resolved.warnings)
            state = "warn" if state == "ok" else state
        report.add(
            Check(
                entry.name,
                state,
                detail,
                "Set from the Secrets screen",
                group="secrets",
            )
        )

    for entry in catalog.VARIABLES:
        present = entry.name in variable_values
        value = variable_values.get(entry.name, "")
        try:
            resolved = resolve(entry, config, gh=gh)
        except Exception as exc:  # noqa: BLE001
            if present:
                report.add(Check(entry.name, "ok", "set (prompt source)", group="variables"))
            else:
                report.add(Check(entry.name, "ok", "absent; default applies", group="variables"))
            continue
        if not present:
            report.add(Check(entry.name, "ok", f"absent; default applies", group="variables"))
            continue
        if resolved.entry.validator and value:
            try:
                json.loads(value) if resolved.entry.validator.startswith("json") else None
            except json.JSONDecodeError:
                report.add(Check(entry.name, "fail", "set but not valid JSON", group="variables"))
                continue
        report.add(Check(entry.name, "ok", "set", group="variables"))


def _check_workflows(report: Report, config: Config) -> None:
    folder = config.repo_root / ".github" / "workflows"
    files = sorted(p.name for p in folder.glob("*.yml"))
    report.add(Check("Workflows", "ok", f"{len(files)} workflow(s) present"))
    required = [
        "agent-router.yml",
        "thread-turn.yml",
        "compliance-check.yml",
        "bot-reply-guest.yml",
        "agent-bootstrap.yml",
        "pr-review-trigger.yml",
        "compliance-gate.yml",
    ]
    missing = [f for f in required if f not in files]
    if missing:
        report.add(Check("Workflows", "warn", f"missing {', '.join(missing)}", group="repository"))


def _check_auth(report: Report, gh: Gh) -> None:
    try:
        user = gh.user()
        report.add(Check("gh auth", "ok", f"@{user.get('login')}", group="auth"))
    except GhError as exc:
        report.add(Check("gh auth", "fail", str(exc), "Run gh auth login", group="auth"))


def run_doctor(config: Config, gh: Gh) -> Report:
    """Run every read-only check."""
    report = Report()
    _check_auth(report, gh)
    _check_workflows(report, config)
    _check_policy(report, config, gh)
    _check_ruleset(report, config, gh)
    _check_labels(report, config, gh)
    _check_entries(report, config, gh)
    return report
