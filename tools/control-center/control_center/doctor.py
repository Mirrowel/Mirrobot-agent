"""Read-only setup doctor.

Each check reports ok, warn or fail, names the screen that owns the fix and,
where the fix is mechanical, the action the Status screen can apply. Nothing
here writes to GitHub.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Literal

from . import catalog, files, opencode, openshare
from .config import Config
from .gh import Gh, GhError
from .sources import SourceError, resolve, validate

Status = Literal["ok", "warn", "fail"]

SCREENS = {
    "general": "settings",
    "repository": "repo",
    "secrets": "secrets",
    "identity": "secrets",
    "variables": "variables",
    "auth": "settings",
    "openshare": "openshare",
    "opencode": "opencode",
}


@dataclass
class Check:
    """One doctor result."""

    name: str
    status: Status
    detail: str
    fix: str = field(default="", kw_only=True)
    group: str = field(default="general", kw_only=True)
    action: str = field(default="", kw_only=True)

    @property
    def screen(self) -> str:
        return SCREENS.get(self.group, "settings")

    @property
    def rank(self) -> int:
        return {"fail": 0, "warn": 1, "ok": 2}[self.status]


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

    def find(self, name: str) -> Check | None:
        return next((c for c in self.checks if c.name == name), None)

    def ordered(self) -> list[Check]:
        return sorted(self.checks, key=lambda c: (c.rank, c.group, c.name))


def _cannot_read(report: Report, name: str, exc: Exception, group: str) -> None:
    report.add(Check(name, "warn", f"cannot read: {exc}", fix="Check gh auth and retry", group=group))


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
        _cannot_read(report, "Actions policy", exc, "repository")
        return
    policies = (data or {}).get("policies") if isinstance(data, dict) else None
    if policies is None:
        report.add(Check("Actions policy", "warn", "unexpected response", fix="Check the Actions policies", group="repository"))
        return
    match = next((p for p in policies if p.get("name") == config.policy.name), None)
    if match is None:
        report.add(
            Check(
                "Actions policy",
                "warn",
                "no matching policy; GitHub blocks pull_request_target on public repos by default",
                fix="Apply it from the Repo screen",
                group="repository",
                action="policy",
            )
        )
        return
    if match.get("id"):
        try:
            match = gh.api_read(f"repos/{config.repo}/actions/policies/{match['id']}") or match
        except GhError:
            pass
    ok, detail = _policy_allows(match, config)
    report.add(
        Check(
            "Actions policy",
            "ok" if ok else "warn",
            detail,
            fix="" if ok else "Update it from the Repo screen",
            group="repository",
            action="" if ok else "policy",
        )
    )


def _ruleset_ok(ruleset: dict, config: Config) -> tuple[bool, str]:
    if not isinstance(ruleset, dict):
        return False, "the ruleset detail is empty"
    rules = ruleset.get("rules") or []
    types = {rule.get("type") for rule in rules}
    checks: list[dict] = []
    pull_request: dict = {}
    for rule in rules:
        if rule.get("type") == "required_status_checks":
            checks = list(((rule.get("parameters") or {}).get("required_status_checks")) or [])
        elif rule.get("type") == "pull_request":
            pull_request = rule.get("parameters") or {}
    contexts = {c.get("context", "") for c in checks}
    missing = [c for c in config.ruleset.required_status_checks if c not in contexts]
    if missing:
        return False, f"required status is missing {', '.join(missing)}"
    expected = config.ruleset.required_status_integration_id
    pinned = [
        (c.get("context"), c.get("integration_id"))
        for c in checks
        if c.get("context") in config.ruleset.required_status_checks
    ]
    if expected and any(value != expected for _, value in pinned):
        return False, f"the required status is not pinned to App {expected}"
    if "pull_request" not in types:
        return False, "the pull_request rule is missing"
    approvals = pull_request.get("required_approving_review_count", 0)
    if approvals != config.ruleset.required_approvals:
        return False, f"requires {approvals} approving review(s), configured {config.ruleset.required_approvals}"
    if pull_request.get("require_last_push_approval"):
        return False, "requires approval of the last push; the bot can never merge its own fix"
    if not {"deletion", "non_fast_forward"} <= types:
        return False, "deletion or force-push protection is missing"
    roles = {
        b.get("actor_id")
        for b in ruleset.get("bypass_actors") or []
        if b.get("actor_type") == "RepositoryRole"
    }
    if config.ruleset.bypass_role not in roles:
        return False, f"role {config.ruleset.bypass_role} cannot bypass; bot merges stay blocked"
    include = (((ruleset.get("conditions") or {}).get("ref_name")) or {}).get("include") or []
    missing_branches = [b for b in config.ruleset.branches if b not in include]
    if missing_branches:
        return False, f"branches are missing {', '.join(missing_branches)}"
    if ruleset.get("enforcement") != "active":
        return False, f"enforcement is {ruleset.get('enforcement') or 'absent'}"
    return True, "required status, pull request, protections and branches are active"


def _check_ruleset(report: Report, config: Config, gh: Gh) -> None:
    try:
        data = gh.api_read(f"repos/{config.repo}/rulesets")
    except GhError as exc:
        _cannot_read(report, "Ruleset", exc, "repository")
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
                fix="Apply it from the Repo screen, or rename it in Settings",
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
            _cannot_read(report, "Ruleset", exc, "repository")
            return
    ok, detail = _ruleset_ok(detail_dict, config)
    report.add(
        Check(
            "Ruleset",
            "ok" if ok else "warn",
            f"{match.get('name')}: {detail}",
            fix="" if ok else "Update it from the Repo screen",
            group="repository",
            action="" if ok else "ruleset",
        )
    )


def _check_compliance(report: Report, config: Config) -> None:
    path = config.repo_root / files.COMPLIANCE_PATH
    if not path.exists():
        report.add(
            Check(
                "Compliance rules",
                "warn",
                "no .github/compliance.toml; the compliance check fails closed",
                fix="Add the rule index on the Repo screen",
                group="repository",
            )
        )
        return
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        report.add(Check("Compliance rules", "fail", f"cannot read: {exc}", fix="Fix the file", group="repository"))
        return
    try:
        files.validate_compliance(text, config.repo_root)
    except files.FileError as exc:
        report.add(Check("Compliance rules", "fail", str(exc), fix="Edit the index on the Repo screen", group="repository"))
        return
    report.add(Check("Compliance rules", "ok", "rule index validates", group="repository"))


def _check_labels(report: Report, config: Config, gh: Gh) -> None:
    palette = config.repo_root / files.LABELS_PATH
    if not palette.exists():
        report.add(
            Check(
                "Label palette",
                "warn",
                "no .github/labels.txt; labeling is off",
                fix="Add the palette on the Repo screen",
                group="repository",
            )
        )
        return
    try:
        text = palette.read_text(encoding="utf-8")
        wanted = files.parse_labels(text)
    except (OSError, UnicodeError) as exc:
        report.add(Check("Label palette", "fail", f"cannot read: {exc}", fix="Fix the file", group="repository"))
        return
    except files.FileError as exc:
        report.add(Check("Label palette", "fail", str(exc), fix="Edit the palette on the Repo screen", group="repository"))
        return
    try:
        live = {item.get("name"): item for item in gh.label_list()}
    except GhError as exc:
        _cannot_read(report, "Label palette", exc, "repository")
        return
    missing = [label.name for label in wanted if label.name not in live]
    drift = [
        label.name
        for label in wanted
        if label.name in live
        and (
            str(live[label.name].get("color", "")).lower() != label.color.lower()
            or live[label.name].get("description", "") != label.description
        )
    ]
    if missing or drift:
        parts = []
        if missing:
            parts.append(f"{len(missing)} missing ({', '.join(missing[:5])})")
        if drift:
            parts.append(f"{len(drift)} differ ({', '.join(drift[:5])})")
        report.add(
            Check(
                "Label palette",
                "warn",
                "; ".join(parts),
                fix="Seed and repair from the Repo screen",
                group="repository",
                action="labels",
            )
        )
        return
    report.add(Check("Label palette", "ok", f"{len(wanted)} labels match", group="repository"))


def _check_openshare(report: Report, config: Config, gh: Gh, secret_names: set[str]) -> None:
    if "OPENSHARE_CONFIG_JSON" not in secret_names:
        report.add(Check("OpenShare", "ok", "optional; live sharing is off", group="openshare"))
        return
    try:
        settings = openshare.load_settings(config)
    except openshare.OpenShareError as exc:
        report.add(
            Check("OpenShare", "warn", f"local config is invalid: {exc}", fix="Fix it on the OpenShare screen", group="openshare")
        )
        return
    if not settings.exists or not settings.configured:
        report.add(
            Check(
                "OpenShare",
                "warn",
                "the secret is set but the local config is missing or still the example",
                fix="Complete it on the OpenShare screen",
                group="openshare",
            )
        )
        return
    reachable, detail, max_ttl = openshare.worker_health(settings.worker_url)
    if not reachable:
        report.add(Check("OpenShare", "warn", f"worker not reachable: {detail}", fix="Check the worker URL", group="openshare"))
        return
    if max_ttl and settings.ttl_hours > max_ttl:
        report.add(
            Check(
                "OpenShare",
                "warn",
                f"{detail}; ttlHours {settings.ttl_hours} exceeds the worker maximum {max_ttl}",
                fix="Lower ttlHours on the OpenShare screen",
                group="openshare",
            )
        )
        return
    report.add(Check("OpenShare", "ok", detail, group="openshare"))


def _check_entries(report: Report, config: Config, gh: Gh) -> tuple[set[str], dict[str, str], bool]:
    """Check secrets and variables; return the live maps for the caller."""
    secrets_listed = True
    secret_names: set[str] = set()
    try:
        secret_names = set(gh.secret_list())
    except GhError as exc:
        report.add(Check("Secrets", "warn", f"cannot list secrets: {exc}", fix="Check gh auth", group="secrets"))
        secrets_listed = False
    variables_listed = True
    variable_values: dict[str, str] = {}
    try:
        variable_values = gh.variable_list()
    except GhError as exc:
        report.add(Check("Variables", "warn", f"cannot list variables: {exc}", fix="Check gh auth", group="variables"))
        variables_listed = False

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
                    hint = (
                        "Create it from the example on the OpenCode screen"
                        if entry.name == "OPENCODE_CONFIG_JSON"
                        else "Pick the source file in Settings or set it from the prompt"
                    )
                    report.add(Check(entry.name, "fail", str(exc), fix=hint, group="secrets"))
                else:
                    report.add(Check(entry.name, "ok", "optional and absent", group="secrets"))
            else:
                group = "opencode" if entry.name in {"OPENCODE_CONFIG_JSON", "MAGIC_CONTEXT_CONFIG_JSON"} else "secrets"
                report.add(
                    Check(
                        entry.name,
                        "fail" if entry.required and not present else "warn",
                        f"local source is invalid: {exc}",
                        fix="Fix the source file",
                        group=group,
                    )
                )
            continue
        except Exception as exc:  # noqa: BLE001 - a doctor must keep going
            report.add(Check(entry.name, "warn", f"cannot resolve: {exc}", group="secrets"))
            continue
        if entry.source in {"prompt", "generate"} and not resolved.value:
            state = "set (stored, no local value)" if present else "optional and absent"
            report.add(Check(entry.name, "ok", state, group="secrets"))
            continue
        if not present and entry.required:
            report.add(
                Check(
                    entry.name,
                    "fail",
                    "missing; a source is ready",
                    fix="Set it from the Secrets screen",
                    group="secrets",
                )
            )
            continue
        state = "ok" if present else "warn"
        detail = "set" if present else ("missing; source ready" if resolved.value else "optional, not set")
        fix = "" if present else "Set it from the Secrets screen"
        if resolved.warnings:
            detail += "; " + "; ".join(resolved.warnings)
            if state == "ok":
                state = "warn"
            fix = "Review the OpenCode screen" if entry.name == "OPENCODE_CONFIG_JSON" else "Review the source file"
        report.add(Check(entry.name, state, detail, fix=fix, group="secrets"))

    if secrets_listed:
        account = "ACCOUNT_GH_TOKEN" in secret_names
        app = {"BOT_APP_ID", "BOT_PRIVATE_KEY"} <= secret_names
        if not account and not app:
            report.add(
                Check(
                    "Identity pair",
                    "fail",
                    "neither ACCOUNT_GH_TOKEN nor BOT_APP_ID + BOT_PRIVATE_KEY is set",
                    fix="Set at least one identity pair",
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
                    fix="Add the App pair and pin the compliance status to it",
                    group="identity",
                )
            )

    if secrets_listed and "MAGIC_CONTEXT_CONFIG_JSON" not in secret_names:
        try:
            opencode_config = opencode.load(config)
            if opencode.magic_plugin_listed(opencode_config):
                report.add(
                    Check(
                        "Magic Context",
                        "warn",
                        "the OpenCode config lists the plugin but MAGIC_CONTEXT_CONFIG_JSON is absent",
                        fix="Create the config from the example on the OpenCode screen",
                        group="opencode",
                    )
                )
        except opencode.OpenCodeError:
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
                        fix="Set it on the Variables screen",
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
                    fix="Fix it on the Variables screen",
                    group="variables",
                )
            )
            continue
        detail = "set"
        extra: list[str] = list(warnings)
        if entry.name == "AGENT_MODELS_JSON":
            try:
                models = json.loads(value)
            except ValueError:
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
                fix="Edit it on the Variables screen" if extra else "",
                group="variables",
            )
        )
    return secret_names, variable_values, secrets_listed


def _check_workflows(report: Report, config: Config) -> None:
    folder = config.repo_root / ".github" / "workflows"
    names = sorted(p.name for p in folder.glob("*.yml")) + sorted(
        p.name for p in folder.glob("*.yaml")
    )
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
    missing = [f for f in required if f not in names]
    if missing:
        report.add(
            Check(
                "Workflows",
                "warn",
                f"missing {', '.join(missing)}",
                fix="Restore the workflow files from the default branch",
                group="repository",
            )
        )
    else:
        report.add(Check("Workflows", "ok", f"{len(names)} workflow files present", group="repository"))


def _check_auth(report: Report, gh: Gh) -> None:
    try:
        user = gh.user()
        report.add(Check("gh auth", "ok", f"@{user.get('login')}", group="auth"))
    except GhError as exc:
        report.add(Check("gh auth", "fail", str(exc), fix="Run gh auth login", group="auth"))


def run_doctor(config: Config, gh: Gh) -> Report:
    """Run every read-only check."""
    report = Report()
    _check_auth(report, gh)
    _check_workflows(report, config)
    _check_compliance(report, config)
    _check_policy(report, config, gh)
    _check_ruleset(report, config, gh)
    _check_labels(report, config, gh)
    secret_names, _variables, listed = _check_entries(report, config, gh)
    if listed:
        _check_openshare(report, config, gh, secret_names)
    return report
