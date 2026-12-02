"""Apply the repository setup.

Every function respects Gh.dry_run. The default is dry-run; the user must turn
it off explicitly before any write reaches GitHub.
"""

from __future__ import annotations

import json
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
) -> ApplyResult:
    """Resolve and set every secret that has a usable source."""
    result = ApplyResult()
    prompt_values = prompt_values or {}
    existing = set()
    try:
        existing = set(gh.secret_list())
    except GhError:
        pass
    for entry in catalog.SECRETS:
        if only is not None and entry.name not in only:
            continue
        try:
            resolved = resolve(
                entry,
                config,
                prompt_value=prompt_values.get(entry.name),
                gh=gh,
            )
        except SourceError as exc:
            if entry.required or entry.name in existing:
                result.errors.append(f"{entry.name}: {exc}")
            else:
                result.skipped.append(f"{entry.name}: optional and no source")
            continue
        if entry.source == "prompt" and not resolved.value:
            if entry.name in existing:
                result.skipped.append(f"{entry.name}: set, no new prompt value")
            else:
                result.skipped.append(f"{entry.name}: optional")
            continue
        action = gh.secret_set(entry.name, resolved.value)
        action.detail = resolved.source
        result.actions.append(action)
    return result


def apply_variables(
    config: Config,
    gh: Gh,
    *,
    only: set[str] | None = None,
) -> ApplyResult:
    """Set the variables that have a value or a seeded default."""
    result = ApplyResult()
    for entry in catalog.VARIABLES:
        if only is not None and entry.name not in only:
            continue
        try:
            resolved = resolve(entry, config, gh=gh)
        except SourceError as exc:
            result.errors.append(f"{entry.name}: {exc}")
            continue
        if not resolved.value and not entry.seeded:
            result.skipped.append(f"{entry.name}: absent by default")
            continue
        action = gh.variable_set(entry.name, resolved.value)
        action.detail = resolved.source
        result.actions.append(action)
    return result


def _parse_palette(path: Path) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("|")
        if len(parts) != 5:
            raise SourceError(f"malformed labels line: {line[:60]}")
        rows.append((parts[0], parts[1].lstrip("#"), parts[4]))
    return rows


def apply_labels(config: Config, gh: Gh) -> ApplyResult:
    """Create the missing labels from .github/labels.txt."""
    result = ApplyResult()
    palette = config.repo_root / ".github" / "labels.txt"
    if not palette.exists():
        result.errors.append("no .github/labels.txt")
        return result
    try:
        wanted = _parse_palette(palette)
    except (OSError, SourceError) as exc:
        result.errors.append(str(exc))
        return result
    live = {l.get("name") for l in gh.label_list()}
    for name, color, description in wanted:
        if name in live:
            result.skipped.append(f"{name}: exists")
            continue
        result.actions.append(gh.label_create(name, color, description))
    return result


def apply_policy(config: Config, gh: Gh) -> ApplyResult:
    """Create or update the Actions event policy."""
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
    if current and current.get("id"):
        action = gh.api_write(
            "PUT", f"repos/{config.repo}/actions/policies/{current['id']}", payload
        )
    else:
        action = gh.api_write("POST", f"repos/{config.repo}/actions/policies", payload)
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
                        {"context": c} for c in config.ruleset.required_status_checks
                    ],
                },
            },
        ],
    }


def apply_ruleset(config: Config, gh: Gh) -> ApplyResult:
    """Create or update the branch ruleset."""
    result = ApplyResult()
    payload = _ruleset_payload(config)
    try:
        data = gh.api_read(f"repos/{config.repo}/rulesets")
        rulesets = data if isinstance(data, list) else []
        current = next((r for r in rulesets if r.get("name") == config.ruleset.name), None)
    except GhError as exc:
        result.errors.append(f"cannot read rulesets: {exc}")
        return result
    if current and current.get("id"):
        action = gh.api_write("PUT", f"repos/{config.repo}/rulesets/{current['id']}", payload)
    else:
        action = gh.api_write("POST", f"repos/{config.repo}/rulesets", payload)
    result.actions.append(action)
    return result


def apply_bootstrap(config: Config, gh: Gh) -> ApplyResult:
    """Dispatch Agent Bootstrap and return the created run URL when known."""
    result = ApplyResult()
    try:
        url = gh.workflow_run("agent-bootstrap.yml")
        action = Action(kind="workflow", target="agent-bootstrap.yml", detail=url, ok=True)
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
    """Run the whole setup in one pass."""
    result = ApplyResult()
    for part in (
        apply_secrets(config, gh, prompt_values=prompt_values),
        apply_variables(config, gh),
    ):
        result.extend(part.actions)
        result.skipped.extend(part.skipped)
        result.errors.extend(part.errors)
    if include_labels:
        part = apply_labels(config, gh)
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
