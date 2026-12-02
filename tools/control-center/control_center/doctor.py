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
from .sources import SourceError, resolve, validate

Status = Literal["ok", "warn", "fail"]


@dataclass
class Check:
    """One doctor result."""

    name: str
    status: Status
    detail: str
    fix: str = ""
    group: str = "general"
    action: str = ""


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
    missing_events = [e for e in config.policy.allowed_events if e not in events]
    if missing_events:
        return False, f"allowed_events is missing {', '.join(missing_events)}"
    if policy.get("enforcement") != "active":
        return False, f"enforcement is {policy.get('enforcement') or 'absent'}"
    return True, ", ".join(config.policy.allowed_events) + " allowed for both PR-event workflows"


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
                action="policy",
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
            action="" if ok else "policy",
        )
    )


def _ruleset_ok(ruleset: dict, config: Config) -> tuple[bool, str]:
    if not isinstance(ruleset, dict):
        return False, "the ruleset detail is empty"
    rules = ruleset.get("rules") or []
    checks: list[str] = []
    has_pull_request = False
    for rule in rules:
        if rule.get("type") == "required_status_checks":
            params = rule.get("parameters") or {}
            checks = [c.get("context", "") for c in params.get("required_status_checks") or []]
        elif rule.get("type") == "pull_request":
            has_pull_request = True
    missing = [c for c in config.ruleset.required_status_checks if c not in checks]
    if missing:
        return False, f"required status is missing {', '.join(missing)}"
    if config.ruleset.required_status_integration_id:
        expected = config.ruleset.required_status_integration_id
        actual = [
            item.get("integration_id")
            for rule in rules
            if rule.get("type") == "required_status_checks"
            for item in (rule.get("parameters") or {}).get("required_status_checks") or []
            if item.get("context") in config.ruleset.required_status_checks
        ]
        if any(value != expected for value in actual):
            return False, f"the required status is not pinned to App {expected}"
    if not has_pull_request:
        return False, "the pull_request rule is missing"
    include = (((ruleset.get("conditions") or {}).get("ref_name")) or {}).get("include") or []
    missing_branches = [b for b in config.ruleset.branches if b not in include]
    if missing_branches:
        return False, f"branches are missing {', '.join(missing_branches)}"
    if ruleset.get("enforcement") != "active":
        return False, f"enforcement is {ruleset.get('enforcement') or 'absent'}"
    return True, "required status, pull request and branches are active"


def _check_ruleset(report: Report, config: Config, gh: Gh) -> None:
    try:
        data = gh.api_read(f"repos/{config.repo}/rulesets")
    except GhError as exc:
        report.add(Check("Ruleset", "warn", f"cannot read: {exc}", "Repo settings -> Rules"))
        return
    rulesets = data if isinstance(data, list) else []
    match = next((r for r in rulesets if r.get("name") == config.ruleset.name), None)
    if match is None:
        names = ", ".join(r.get("name", "?") for r in rulesets[:4]) or "none"
        report.add(
            Check(
                "Ruleset",
                "warn",
                f"no ruleset named {config.ruleset.name!r}; found: {names}",
                "Apply the ruleset from the Repo screen or rename it here",
                group="repository",
                action="ruleset",
            )
        )
        return
    detail_dict = match
    if "rules" not in detail_dict and match.get("id"):
        try:
            detail_dict = gh.api_read(f"repos/{config.repo}/rulesets/{match['id']}") or match
        except GhError as exc:
            report.add(
                Check("Ruleset", "warn", f"cannot read the ruleset: {exc}", group="repository")
            )
            return
    ok, detail = _ruleset_ok(detail_dict, config)
    report.add(
        Check(
            "Ruleset",
            "ok" if ok else "warn",
            f"{match.get('name')}: {detail}",
            "Update the ruleset from the Repo screen",
            group="repository",
            action="" if ok else "ruleset",
        )
    )


def _check_labels(report: Report, config: Config, gh: Gh) -> None:
    palette = config.repo_root / ".github" / "labels.txt"
    if not palette.exists():
        report.add(Check("Label palette", "warn", "no .github/labels.txt", "Add the palette file"))
        return
    wanted: dict[str, tuple[str, str]] = {}
    try:
        text = palette.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        report.add(
            Check("Label palette", "warn", f"cannot read the palette: {exc}", "Fix .github/labels.txt")
        )
        return
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("|")
        if len(parts) != 5:
            report.add(Check("Label palette", "fail", f"malformed line: {line[:60]}", "Fix .github/labels.txt"))
            return
        wanted[parts[0]] = (parts[1].lstrip("#"), parts[4])
    try:
        live = {item.get("name"): item for item in gh.label_list()}
    except GhError as exc:
        report.add(
            Check(
                "Label palette",
                "warn",
                f"cannot list labels: {exc}",
                "Check gh auth and retry",
                group="repository",
            )
        )
        return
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
                action="labels",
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
                action="labels",
            )
        )
    else:
        report.add(Check("Label palette", "ok", f"{len(wanted)} labels match", group="repository"))


def _check_entries(report: Report, config: Config, gh: Gh) -> None:
    secrets_listed = True
    try:
        secret_names = set(gh.secret_list())
    except GhError as exc:
        report.add(Check("Secrets", "warn", f"cannot list secrets: {exc}", "Check gh auth"))
        secrets_listed = False
        secret_names = set()
    variables_listed = True
    try:
        variable_values = gh.variable_list()
    except GhError as exc:
        report.add(Check("Variables", "warn", f"cannot list variables: {exc}", "Check gh auth"))
        variables_listed = False
        variable_values = {}

    for entry in catalog.SECRETS:
        if not secrets_listed:
            break
        present = entry.name in secret_names
        try:
            resolved = resolve(entry, config, gh=gh, allow_generate=False)
        except SourceError as exc:
            if exc.missing:
                if present:
                    report.add(Check(entry.name, "ok", "set (no local source configured)", group="secrets"))
                elif entry.required:
                    report.add(
                        Check(entry.name, "fail", str(exc), "Pick the source file on Settings", group="secrets")
                    )
                else:
                    report.add(Check(entry.name, "ok", "optional and absent", group="secrets"))
            else:
                report.add(
                    Check(
                        entry.name,
                        "fail" if entry.required and not present else "warn",
                        f"local source is invalid: {exc}",
                        "Fix the source file on Settings",
                        group="secrets",
                    )
                )
            continue
        except Exception as exc:  # noqa: BLE001 - a doctor must keep going
            report.add(Check(entry.name, "warn", f"cannot resolve: {exc}", group="secrets"))
            continue
        if entry.source in {"prompt", "generate"} and not resolved.value:
            if present:
                report.add(Check(entry.name, "ok", "set (stored, no local value)", group="secrets"))
            else:
                report.add(Check(entry.name, "ok", "optional and absent", group="secrets"))
            continue
        if not present and entry.required:
            report.add(
                Check(
                    entry.name,
                    "fail",
                    "missing; a source is ready",
                    "Set from the Secrets screen",
                    group="secrets",
                )
            )
            continue
        state = "ok" if present else "warn"
        detail = "set" if present else ("missing; source ready" if resolved.value else "optional, not set")
        fix = "Set from the Secrets screen"
        if resolved.warnings:
            detail += "; " + "; ".join(resolved.warnings)
            if state == "ok":
                state = "warn"
            fix = "Review the source file and permissions.example.json"
        report.add(Check(entry.name, state, detail, fix, group="secrets"))

    if secrets_listed:
        account = "ACCOUNT_GH_TOKEN" in secret_names
        app = {"BOT_APP_ID", "BOT_PRIVATE_KEY"} <= secret_names
        if not account and not app:
            report.add(
                Check(
                    "Identity pair",
                    "fail",
                    "neither ACCOUNT_GH_TOKEN nor BOT_APP_ID + BOT_PRIVATE_KEY is set",
                    "Set exactly one identity pair",
                    group="identity",
                )
            )
        elif account and app:
            report.add(
                Check(
                    "Identity pair",
                    "ok",
                    "account and App pair set; account is active, App available for the compliance split",
                    group="identity",
                )
            )
        elif app:
            report.add(Check("Identity pair", "ok", "App identity for every lane", group="identity"))
        else:
            report.add(
                Check(
                    "Identity pair",
                    "warn",
                    "account only; compliance shares the account identity",
                    "Set BOT_APP_ID + BOT_PRIVATE_KEY and pin the compliance status to the App",
                    group="identity",
                )
            )

    if secrets_listed and "MAGIC_CONTEXT_CONFIG_JSON" not in secret_names:
        try:
            opencode = resolve(
                catalog.BY_NAME["OPENCODE_CONFIG_JSON"], config, gh=gh, allow_generate=False
            )
            if "magic-context" in opencode.value:
                report.add(
                    Check(
                        "Magic Context",
                        "warn",
                        "the OpenCode config lists the plugin but MAGIC_CONTEXT_CONFIG_JSON is absent",
                        "Set the Magic Context config or remove the plugin",
                        group="secrets",
                    )
                )
        except Exception:  # noqa: BLE001 - a missing config is reported above
            pass

    for entry in catalog.VARIABLES:
        if not variables_listed:
            break
        present = entry.name in variable_values
        value = variable_values.get(entry.name, "")
        if not present:
            if entry.name == "BOT_IDENTITIES":
                report.add(
                    Check(
                        entry.name,
                        "warn",
                        "absent; set the bot logins explicitly, never the operator's",
                        "Set it on the Variables screen",
                        group="variables",
                    )
                )
            else:
                report.add(Check(entry.name, "ok", "absent; default applies", group="variables"))
            continue
        try:
            warnings = validate(entry, value, repo_root=config.repo_root)
        except SourceError as exc:
            report.add(
                Check(
                    entry.name,
                    "fail",
                    f"live value is invalid: {exc}",
                    "Fix it on the Variables screen",
                    group="variables",
                )
            )
            continue
        detail = "set"
        extra: list[str] = list(warnings)
        if entry.name == "AGENT_MODELS_JSON":
            try:
                models = json.loads(value)
            except json.JSONDecodeError:
                models = {}
            if isinstance(models, dict) and "bot-reply-guest" in models and "bot-reply" not in models:
                extra.append("the guest key is bot-reply-guest, which no lane reads; rename it to bot-reply")
        if entry.name == "CONTEXT_FILTER_PATTERNS_JSON" and "greplite" in value:
            extra.append("the Greptile pattern is misspelled as greplite-status")
        if entry.name in config.variables and value != config.variables[entry.name]:
            extra.append("differs from [variables]")
        if extra:
            detail += "; " + "; ".join(extra)
        report.add(
            Check(
                entry.name,
                "warn" if extra else "ok",
                detail,
                "Edit on the Variables screen" if extra else "",
                group="variables",
            )
        )


def _check_workflows(report: Report, config: Config) -> None:
    folder = config.repo_root / ".github" / "workflows"
    files = sorted(
        p.name for p in folder.glob("*.yml")
    ) + sorted(p.name for p in folder.glob("*.yaml"))
    required = [
        "agent-router.yml",
        "thread-turn.yml",
        "compliance-check.yml",
        "bot-reply-guest.yml",
        "agent-bootstrap.yml",
        "pr-review-trigger.yml",
        "compliance-gate.yml",
        "review-comment-trigger.yml",
        "review-comment-bridge.yml",
        "mention-poller.yml",
    ]
    missing = [f for f in required if f not in files]
    if missing:
        report.add(
            Check(
                "Workflows",
                "warn",
                f"{len(files)} present; missing {', '.join(missing)}",
                "Restore the missing workflow files from main",
                group="repository",
            )
        )
    else:
        report.add(Check("Workflows", "ok", f"{len(files)} workflow(s) present", group="repository"))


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
