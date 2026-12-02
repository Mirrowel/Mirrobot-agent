"""Apply the repository setup.

Every function respects Gh.dry_run. The default is dry-run; the user must turn
it off explicitly before any write reaches GitHub.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import catalog
from .config import Config
from .gh import Action, Gh, GhError
from .sources import SourceError, resolve


@dataclass
class ApplyResult:
    """Collected actions from one apply pass."""

    actions: list[Action] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> int:
        return sum(1 for a in self.actions if a.ok is not False)

    def extend(self, actions: list[Action]) -> None:
        self.actions.extend(actions)


def apply_secrets(
    config: Config,
    gh: Gh,
    *,
    only: set[str] | None = None,
    prompt_values: dict[str, str] | None = None,
    write: bool = True,
) -> ApplyResult:
    """Resolve and set every secret that has a usable source."""
    result = ApplyResult()
    prompt_values = prompt_values or {}
    try:
        existing = set(gh.secret_list())
    except GhError as exc:
        result.errors.append(f"cannot list secrets: {exc}")
        return result
    for entry in catalog.SECRETS:
        name = entry.name
        if only is not None and name not in only:
            continue
        try:
            resolved = resolve(
                entry,
                config,
                prompt_value=prompt_values.get(name),
                gh=gh,
                allow_generate=name not in existing,
            )
        except SourceError as exc:
            if exc.missing:
                if name in existing:
                    result.skipped.append(f"{name}: set; no local source")
                elif entry.required:
                    result.errors.append(f"{name}: {exc}")
                else:
                    result.skipped.append(f"{name}: optional and no source")
            elif (
                entry.source.startswith("file-")
                or (entry.source == "generate" and config.paths.state_key)
                or prompt_values.get(name) is not None
            ):
                result.errors.append(f"{name}: {exc}")
            elif name in existing:
                result.skipped.append(f"{name}: set; no new value")
            elif entry.required:
                result.errors.append(f"{name}: {exc}")
            else:
                result.skipped.append(f"{name}: optional and no source")
            continue
        if not resolved.value:
            if name in existing:
                result.skipped.append(f"{name}: set; no new value")
            elif entry.required:
                result.errors.append(f"{name}: no value")
            else:
                result.skipped.append(f"{name}: optional")
            continue
        if not write:
            action = Action(
                kind="secret", target=name, detail=f"would set from {resolved.source}", ok=True
            )
        else:
            try:
                action = gh.secret_set(name, resolved.value)
            except GhError as exc:
                result.errors.append(f"{name}: {exc}")
                continue
            action.detail = resolved.source
        result.actions.append(action)
    return result


def apply_variables(
    config: Config,
    gh: Gh,
    *,
    only: set[str] | None = None,
    write: bool = True,
) -> ApplyResult:
    """Set the variables that have a value or a seeded default.

    An existing live value is preserved unless the name is explicitly listed
    under [variables]. This matches the bootstrap's never-overwrite contract.
    """
    result = ApplyResult()
    try:
        live = gh.variable_list()
    except GhError as exc:
        result.errors.append(f"cannot list variables: {exc}")
        return result
    for entry in catalog.VARIABLES:
        name = entry.name
        if only is not None and name not in only:
            continue
        try:
            resolved = resolve(entry, config, gh=gh)
        except SourceError as exc:
            if name in config.variables:
                result.errors.append(f"{name}: {exc}")
            elif name in live:
                result.skipped.append(f"{name}: set; no local value")
            else:
                result.skipped.append(f"{name}: optional and no source")
            continue
        value = resolved.value
        if not value:
            if name in live:
                result.skipped.append(f"{name}: set; preserved")
            else:
                result.skipped.append(f"{name}: absent")
            continue
        if name in live and name not in config.variables:
            result.skipped.append(f"{name}: set; preserved (override in [variables] to change)")
            continue
        if name not in live and not entry.seeded and name not in config.variables:
            result.skipped.append(f"{name}: absent by default (not seeded)")
            continue
        if not write:
            action = Action(
                kind="variable", target=name, detail=f"would set from {resolved.source}", ok=True
            )
        else:
            try:
                action = gh.variable_set(name, value)
            except GhError as exc:
                result.errors.append(f"{name}: {exc}")
                continue
            action.detail = resolved.source
        result.actions.append(action)
    return result


def _parse_palette(path: Path) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise SourceError(f"cannot read {path}: {exc}") from exc
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("|")
        if len(parts) != 5:
            raise SourceError(f"malformed labels line: {line[:60]}")
        name, color, description = parts[0].strip(), parts[1].lstrip("#"), parts[4]
        if not name:
            raise SourceError(f"labels line has no name: {line[:60]}")
        if not re.fullmatch(r"[0-9a-fA-F]{6}", color):
            raise SourceError(f"{name}: color must be six hex characters")
        if len(description) > 100:
            raise SourceError(f"{name}: description is over GitHub's 100-character limit")
        rows.append((name, color, description))
    return rows


def apply_labels(config: Config, gh: Gh, *, repair: bool = True) -> ApplyResult:
    """Create missing labels and repair drift from .github/labels.txt."""
    result = ApplyResult()
    palette = config.repo_root / ".github" / "labels.txt"
    if not palette.exists():
        result.errors.append("no .github/labels.txt")
        return result
    try:
        wanted = _parse_palette(palette)
    except SourceError as exc:
        result.errors.append(str(exc))
        return result
    try:
        live = {item.get("name"): item for item in gh.label_list()}
    except GhError as exc:
        result.errors.append(f"cannot list labels: {exc}")
        return result
    for name, color, description in wanted:
        if name not in live:
            try:
                result.actions.append(gh.label_create(name, color, description))
            except GhError as exc:
                result.errors.append(f"{name}: {exc}")
            continue
        current = live[name]
        drift = (
            str(current.get("color", "")).lower() != color.lower()
            or str(current.get("description", "")) != description
        )
        if not drift:
            result.skipped.append(f"{name}: exists")
            continue
        if not repair:
            result.skipped.append(f"{name}: drift")
            continue
        try:
            result.actions.append(gh.label_edit(name, color, description))
        except GhError as exc:
            result.errors.append(f"{name}: {exc}")
    return result


def _merge_policy(current: dict, payload: dict) -> dict:
    """Write only writable fields; managed workflow paths replace old ones."""
    workflow = dict((((current.get("conditions") or {}).get("workflow_path")) or {}))
    merged = {
        "name": payload["name"],
        "enforcement": payload["enforcement"],
        "conditions": {
            "workflow_path": {
                "include": list(payload["conditions"]["workflow_path"]["include"]),
                "exclude": list(workflow.get("exclude") or []),
            }
        },
        "rules": [r for r in current.get("rules") or [] if r.get("type") != "restrict_action_events"]
        + list(payload["rules"]),
    }
    return merged


def apply_policy(config: Config, gh: Gh) -> ApplyResult:
    """Create or update the Actions event policy, preserving extra fields."""
    result = ApplyResult()
    payload = {
        "name": config.policy.name,
        "enforcement": config.policy.enforcement,
        "conditions": {
            "workflow_path": {
                "include": list(config.policy.workflows),
                "exclude": [],
            }
        },
        "rules": [
            {
                "type": "restrict_action_events",
                "parameters": {"allowed_events": list(config.policy.allowed_events)},
            }
        ],
    }
    try:
        data = gh.api_read(f"repos/{config.repo}/actions/policies?has_parents=true")
        policies = (data or {}).get("policies") or []
        current = next((p for p in policies if p.get("name") == config.policy.name), None)
    except GhError as exc:
        result.errors.append(f"cannot read policies: {exc}")
        return result
    target = payload
    if current and current.get("id"):
        detail = current
        try:
            detail = gh.api_read(f"repos/{config.repo}/actions/policies/{current['id']}") or current
        except GhError as exc:
            result.errors.append(f"cannot read the existing policy: {exc}")
            return result
        target = _merge_policy(detail, payload)
        try:
            action = gh.api_write(
                "PUT", f"repos/{config.repo}/actions/policies/{current['id']}", target
            )
        except GhError as exc:
            result.errors.append(f"cannot update the policy: {exc}")
            return result
    else:
        try:
            action = gh.api_write("POST", f"repos/{config.repo}/actions/policies", target)
        except GhError as exc:
            result.errors.append(f"cannot create the policy: {exc}")
            return result
    result.actions.append(action)
    return result


def _ruleset_payload(config: Config) -> dict:
    return {
        "name": config.ruleset.name,
        "target": "branch",
        "enforcement": config.ruleset.enforcement,
        "conditions": {
            "ref_name": {"include": list(config.ruleset.branches), "exclude": []}
        },
        "bypass_actors": [
            {
                "actor_id": config.ruleset.bypass_role,
                "actor_type": "RepositoryRole",
                "bypass_mode": "always",
            }
        ],
        "rules": [
            {"type": "deletion"},
            {"type": "non_fast_forward"},
            {
                "type": "pull_request",
                "parameters": {
                    "required_approving_review_count": config.ruleset.required_approvals,
                    "dismiss_stale_reviews_on_push": True,
                    "require_code_owner_review": False,
                    "require_last_push_approval": False,
                    "required_review_thread_resolution": False,
                },
            },
            {
                "type": "required_status_checks",
                "parameters": {
                    "strict_required_status_checks_policy": True,
                    "do_not_enforce_on_create": False,
                    "required_status_checks": [
                        (
                            {"context": c, "integration_id": config.ruleset.required_status_integration_id}
                            if config.ruleset.required_status_integration_id
                            else {"context": c}
                        )
                        for c in config.ruleset.required_status_checks
                    ],
                },
            },
        ],
    }


def _merge_ruleset(current: dict, payload: dict) -> dict:
    """Write only writable fields; managed branches, checks and role replace old ones."""
    ref_name = dict((((current.get("conditions") or {}).get("ref_name")) or {}))
    bypass = [
        b for b in current.get("bypass_actors") or [] if b.get("actor_type") != "RepositoryRole"
    ] + list(payload["bypass_actors"])
    rules: dict[str, dict] = {
        rule.get("type", ""): dict(rule) for rule in current.get("rules") or []
    }
    for rule in payload["rules"]:
        rule_type = rule["type"]
        base = rules.pop(rule_type, {})
        base_params = dict(base.get("parameters") or {})
        params = {**base_params, **(rule.get("parameters") or {})}
        if rule_type == "required_status_checks":
            params["required_status_checks"] = list(
                rule["parameters"]["required_status_checks"]
            )
        merged_rule = {**base, **rule}
        if params:
            merged_rule["parameters"] = params
        rules[rule_type] = merged_rule
    return {
        "name": payload["name"],
        "target": payload["target"],
        "enforcement": payload["enforcement"],
        "conditions": {
            "ref_name": {
                "include": list(payload["conditions"]["ref_name"]["include"]),
                "exclude": list(ref_name.get("exclude") or []),
            }
        },
        "bypass_actors": bypass,
        "rules": list(rules.values()),
    }


def apply_ruleset(config: Config, gh: Gh) -> ApplyResult:
    """Create or update the branch ruleset, preserving extra rules."""
    result = ApplyResult()
    payload = _ruleset_payload(config)
    try:
        data = gh.api_read(f"repos/{config.repo}/rulesets")
        rulesets = data if isinstance(data, list) else []
        current = next((r for r in rulesets if r.get("name") == config.ruleset.name), None)
    except GhError as exc:
        result.errors.append(f"cannot read rulesets: {exc}")
        return result
    target = payload
    if current and current.get("id"):
        detail = current
        try:
            detail = gh.api_read(f"repos/{config.repo}/rulesets/{current['id']}") or current
        except GhError as exc:
            result.errors.append(f"cannot read the existing ruleset: {exc}")
            return result
        target = _merge_ruleset(detail, payload)
        try:
            action = gh.api_write(
                "PUT", f"repos/{config.repo}/rulesets/{current['id']}", target
            )
        except GhError as exc:
            result.errors.append(f"cannot update the ruleset: {exc}")
            return result
    else:
        try:
            action = gh.api_write("POST", f"repos/{config.repo}/rulesets", target)
        except GhError as exc:
            result.errors.append(f"cannot create the ruleset: {exc}")
            return result
    result.actions.append(action)
    return result


def apply_bootstrap(config: Config, gh: Gh) -> ApplyResult:
    """Dispatch Agent Bootstrap and return the created run URL when known."""
    result = ApplyResult()
    if gh.dry_run:
        result.actions.append(
            Action(kind="workflow", target="agent-bootstrap.yml", detail="would dispatch", ok=True)
        )
        return result
    try:
        url = gh.workflow_run("agent-bootstrap.yml")
        detail = url or "dispatched"
        action = Action(kind="workflow", target="agent-bootstrap.yml", detail=detail, ok=True)
    except GhError as exc:
        action = Action(kind="workflow", target="agent-bootstrap.yml", ok=False, error=str(exc))
        result.errors.append(str(exc))
    result.actions.append(action)
    return result


def apply_all(
    config: Config,
    gh: Gh,
    *,
    prompt_values: dict[str, str] | None = None,
    include_labels: bool = True,
    include_policy: bool = True,
    include_ruleset: bool = True,
) -> ApplyResult:
    """Run the whole setup in one pass, refusing to start on a resolution error."""
    result = ApplyResult()
    if include_labels:
        palette = config.repo_root / ".github" / "labels.txt"
        if not palette.exists():
            result.errors.append("no .github/labels.txt")
            return result
        try:
            _parse_palette(palette)
        except SourceError as exc:
            result.errors.append(str(exc))
            return result
    secrets_plan = apply_secrets(config, gh, prompt_values=prompt_values, write=False)
    variables_plan = apply_variables(config, gh, write=False)
    result.errors.extend(secrets_plan.errors)
    result.errors.extend(variables_plan.errors)
    if result.errors:
        return result
    for part in (
        apply_secrets(config, gh, prompt_values=prompt_values),
        apply_variables(config, gh),
    ):
        result.extend(part.actions)
        result.skipped.extend(part.skipped)
        result.errors.extend(part.errors)
    if include_labels:
        part = apply_labels(config, gh, repair=True)
        result.extend(part.actions)
        result.skipped.extend(part.skipped)
        result.errors.extend(part.errors)
    if include_policy:
        part = apply_policy(config, gh)
        result.extend(part.actions)
        result.errors.extend(part.errors)
    if include_ruleset:
        part = apply_ruleset(config, gh)
        result.extend(part.actions)
        result.errors.extend(part.errors)
    return result


def summarize(result: ApplyResult, dry_run: bool) -> str:
    """Render a short plain-language summary."""
    verb = "would" if dry_run else "did"
    lines = [f"{verb} {len(result.actions)} write(s)"]
    if result.skipped:
        lines.append(f"skipped {len(result.skipped)}")
    if result.errors:
        lines.append(f"{len(result.errors)} error(s)")
    return "; ".join(lines)
