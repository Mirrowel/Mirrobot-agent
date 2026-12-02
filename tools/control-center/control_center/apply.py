"""Plan and apply the repository setup.

Everything builds a Plan first: the user reviews the diff, then the plan
executes. Existing secrets are preserved unless a reset is asked for, existing
variables are preserved unless listed under [variables], and a plan that has
errors writes nothing.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import catalog
from .config import Config
from .diff import ApplyResult, Change, Plan, pretty
from .files import FileError, parse_labels
from .gh import Action, Gh, GhError
from .sources import SourceError, resolve


def _note(entry: catalog.Entry) -> str:
    return entry.description.split(".")[0]


def single(change: Change, title: str) -> Plan:
    """Wrap one change in a plan so it goes through the same diff view."""
    return Plan(title=title, changes=[change])


# --- Secrets ----------------------------------------------------------------
def plan_secrets(
    config: Config,
    gh: Gh,
    *,
    only: set[str] | None = None,
    prompt_values: dict[str, str] | None = None,
    reset: bool = False,
) -> Plan:
    """Set secrets that are absent, explicitly selected, staged, or reset."""
    plan = Plan(title="Secrets")
    prompt_values = prompt_values or {}
    try:
        existing = set(gh.secret_list())
    except GhError as exc:
        plan.errors.append(f"cannot list secrets: {exc}")
        return plan
    for entry in catalog.SECRETS:
        name = entry.name
        explicit = only is not None and name in only
        if only is not None and not explicit:
            continue
        staged = prompt_values.get(name) is not None
        if name in existing and not (reset or staged or explicit):
            plan.skipped.append(f"{name}: set; preserved")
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
                    plan.skipped.append(f"{name}: set; no local source")
                elif entry.required:
                    plan.errors.append(f"{name}: {exc}")
                else:
                    plan.skipped.append(f"{name}: optional and no source")
            else:
                plan.errors.append(f"{name}: {exc}")
            continue
        if not resolved.value:
            if name in existing:
                plan.skipped.append(f"{name}: set; no new value")
            elif entry.required:
                plan.errors.append(f"{name}: no value")
            else:
                plan.skipped.append(f"{name}: optional")
            continue
        size = len(resolved.value.encode("utf-8"))
        plan.changes.append(
            Change(
                "secret",
                "update" if name in existing else "create",
                name,
                old="set (the value cannot be read back)" if name in existing else None,
                new=f"set from {resolved.source} ({size} bytes)",
                detail=_note(entry),
                run=lambda n=name, v=resolved.value: gh.secret_set(n, v),
            )
        )
    return plan


def plan_secret_delete(gh: Gh, name: str) -> Plan:
    """Delete one secret. This is the only way to retire a value."""
    return single(
        Change("secret", "delete", name, old="set", run=lambda: gh.secret_delete(name)),
        f"Delete {name}",
    )


# --- Variables --------------------------------------------------------------
def plan_variables(config: Config, gh: Gh, *, only: set[str] | None = None) -> Plan:
    """Set variables that are absent or overridden under [variables]."""
    plan = Plan(title="Variables")
    try:
        live = gh.variable_list()
    except GhError as exc:
        plan.errors.append(f"cannot list variables: {exc}")
        return plan
    for entry in catalog.VARIABLES:
        name = entry.name
        if only is not None and name not in only:
            continue
        try:
            resolved = resolve(entry, config, gh=gh)
        except SourceError as exc:
            if name in config.variables:
                plan.errors.append(f"{name}: {exc}")
            elif name in live:
                plan.skipped.append(f"{name}: set; no local value")
            else:
                plan.skipped.append(f"{name}: optional and no source")
            continue
        value = resolved.value
        if not value:
            plan.skipped.append(f"{name}: {'set; preserved' if name in live else 'absent'}")
            continue
        if name in live and name not in config.variables:
            plan.skipped.append(f"{name}: set; preserved (list it under [variables] to change)")
            continue
        if name not in live and not entry.seeded and name not in config.variables:
            plan.skipped.append(f"{name}: absent by default (not seeded)")
            continue
        if live.get(name) == value:
            plan.skipped.append(f"{name}: unchanged")
            continue
        plan.changes.append(
            Change(
                "variable",
                "update" if name in live else "create",
                name,
                old=live.get(name),
                new=value,
                detail=_note(entry),
                run=lambda n=name, v=value: gh.variable_set(n, v),
            )
        )
    return plan


def plan_variable_set(gh: Gh, name: str, value: str, old: str | None) -> Plan:
    return single(
        Change(
            "variable",
            "update" if old is not None else "create",
            name,
            old=old,
            new=value,
            run=lambda: gh.variable_set(name, value),
        ),
        f"Set {name}",
    )


def plan_variable_delete(gh: Gh, name: str, old: str | None) -> Plan:
    return single(
        Change("variable", "delete", name, old=old, run=lambda: gh.variable_delete(name)),
        f"Delete {name}",
    )


# --- Labels -----------------------------------------------------------------
def _palette(config: Config) -> list:
    path = config.repo_root / ".github" / "labels.txt"
    if not path.exists():
        raise FileError("no .github/labels.txt")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise FileError(f"cannot read labels.txt: {exc}") from exc
    return parse_labels(text)


def plan_labels(config: Config, gh: Gh, *, repair: bool = True) -> Plan:
    """Create missing labels and repair color or description drift."""
    plan = Plan(title="Labels")
    try:
        wanted = _palette(config)
    except FileError as exc:
        plan.errors.append(str(exc))
        return plan
    try:
        live = {item.get("name"): item for item in gh.label_list()}
    except GhError as exc:
        plan.errors.append(f"cannot list labels: {exc}")
        return plan
    for label in wanted:
        target = f"{label.color}  {label.description}"
        if label.name not in live:
            plan.changes.append(
                Change(
                    "label",
                    "create",
                    label.name,
                    new=target,
                    run=lambda l=label: gh.label_create(l.name, l.color, l.description),
                )
            )
            continue
        current = live[label.name]
        before = f"{str(current.get('color', '')).lower()}  {current.get('description', '')}"
        same = (
            str(current.get("color", "")).lower() == label.color.lower()
            and current.get("description", "") == label.description
        )
        if same:
            plan.skipped.append(f"{label.name}: matches")
            continue
        if not repair:
            plan.skipped.append(f"{label.name}: drift (repair off)")
            continue
        plan.changes.append(
            Change(
                "label",
                "update",
                label.name,
                old=before,
                new=target,
                run=lambda l=label: gh.label_edit(l.name, l.color, l.description),
            )
        )
    return plan


# --- Actions event policy ---------------------------------------------------
def _policy_payload(config: Config) -> dict:
    return {
        "name": config.policy.name,
        "enforcement": config.policy.enforcement,
        "conditions": {
            "workflow_path": {"include": list(config.policy.workflows), "exclude": []}
        },
        "rules": [
            {
                "type": "restrict_action_events",
                "parameters": {"allowed_events": list(config.policy.allowed_events)},
            }
        ],
    }


def _merge_policy(current: dict, payload: dict) -> dict:
    """Write only writable fields; managed workflow paths replace old ones."""
    workflow = dict((((current.get("conditions") or {}).get("workflow_path")) or {}))
    return {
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


def plan_policy(config: Config, gh: Gh) -> Plan:
    """Create or update the Actions event policy, preserving other rules."""
    plan = Plan(title="Actions policy")
    payload = _policy_payload(config)
    try:
        data = gh.api_read(f"repos/{config.repo}/actions/policies?has_parents=true")
        policies = (data or {}).get("policies") or []
        current = next((p for p in policies if p.get("name") == config.policy.name), None)
        detail = current
        if current and current.get("id"):
            detail = gh.api_read(f"repos/{config.repo}/actions/policies/{current['id']}") or current
    except GhError as exc:
        plan.errors.append(f"cannot read policies: {exc}")
        return plan
    if detail and current:
        target = _merge_policy(detail, payload)
        if _same(detail, target):
            plan.skipped.append(f"{config.policy.name}: unchanged")
            return plan
        plan.changes.append(
            Change(
                "policy",
                "update",
                config.policy.name,
                old=pretty(detail) + "\n",
                new=pretty(target) + "\n",
                run=lambda: gh.api_write(
                    "PUT", f"repos/{config.repo}/actions/policies/{current['id']}", target
                ),
            )
        )
        return plan
    plan.changes.append(
        Change(
            "policy",
            "create",
            config.policy.name,
            new=pretty(payload) + "\n",
            run=lambda: gh.api_write("POST", f"repos/{config.repo}/actions/policies", payload),
        )
    )
    return plan


# --- Branch ruleset ---------------------------------------------------------
def _ruleset_payload(config: Config) -> dict:
    integration = config.ruleset.required_status_integration_id
    return {
        "name": config.ruleset.name,
        "target": "branch",
        "enforcement": config.ruleset.enforcement,
        "conditions": {"ref_name": {"include": list(config.ruleset.branches), "exclude": []}},
        "bypass_actors": [
            {
                "actor_id": config.ruleset.bypass_role,
                "actor_type": "RepositoryRole",
                "bypass_mode": "exempt",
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
                        {"context": c, "integration_id": integration} if integration else {"context": c}
                        for c in config.ruleset.required_status_checks
                    ],
                },
            },
        ],
    }


def _same_set(a: list, b: list) -> bool:
    return sorted(map(str, a)) == sorted(map(str, b))


def _merge_ruleset(current: dict, payload: dict) -> dict:
    """Write only writable fields; managed branches, checks and role replace old ones.

    Live ordering is kept where the sets are equal so an unchanged ruleset
    produces no diff. Other role bypass actors stay; the configured role is
    replaced by the payload's entry.
    """
    ref_name = dict((((current.get("conditions") or {}).get("ref_name")) or {}))
    live_include = list(ref_name.get("include") or [])
    include = live_include if _same_set(live_include, payload["conditions"]["ref_name"]["include"]) else list(payload["conditions"]["ref_name"]["include"])
    ours = payload["bypass_actors"][0]
    bypass = [
        b
        for b in current.get("bypass_actors") or []
        if not (b.get("actor_type") == "RepositoryRole" and b.get("actor_id") == ours["actor_id"])
    ] + list(payload["bypass_actors"])
    current_rules = [dict(rule) for rule in current.get("rules") or []]
    by_type = {rule.get("type"): rule for rule in current_rules}
    merged_by_type: dict[str, dict] = {}
    for rule in payload["rules"]:
        rule_type = rule["type"]
        base = by_type.get(rule_type, {})
        params = {**dict(base.get("parameters") or {}), **(rule.get("parameters") or {})}
        if rule_type == "required_status_checks":
            live_checks = list((base.get("parameters") or {}).get("required_status_checks") or [])
            wanted = rule["parameters"]["required_status_checks"]
            same = len(live_checks) == len(wanted) and all(
                any(lc == wc for lc in live_checks) for wc in wanted
            )
            params["required_status_checks"] = live_checks if same else list(wanted)
        merged_rule = {**base, **rule}
        if params:
            merged_rule["parameters"] = params
        merged_by_type[rule_type] = merged_rule
    ordered: list[dict] = []
    seen: set[str] = set()
    for rule in current_rules:
        rule_type = rule.get("type", "")
        ordered.append(merged_by_type.get(rule_type, rule))
        seen.add(rule_type)
    for rule_type, rule in merged_by_type.items():
        if rule_type not in seen:
            ordered.append(rule)
    return {
        "name": payload["name"],
        "target": payload["target"],
        "enforcement": payload["enforcement"],
        "conditions": {
            "ref_name": {"include": include, "exclude": list(ref_name.get("exclude") or [])}
        },
        "bypass_actors": bypass,
        "rules": ordered,
    }


def _normalized(value):
    """Order-insensitive copy for comparison: rule and actor lists sort by type or id."""
    if isinstance(value, dict):
        return {k: _normalized(v) for k, v in value.items()}
    if isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
        key = lambda v: (str(v.get("type", "")), str(v.get("actor_id", "")), json.dumps(v, sort_keys=True, default=str))  # noqa: E731
        return sorted((_normalized(v) for v in value), key=key)
    if isinstance(value, list):
        return [_normalized(v) for v in value]
    return value


def _same(current: dict, target: dict) -> bool:
    """True when every field the payload sets already has that value live."""
    for key, wanted in target.items():
        have = json.dumps(_normalized(current.get(key)), sort_keys=True, default=str)
        if have != json.dumps(_normalized(wanted), sort_keys=True, default=str):
            return False
    return True


def plan_ruleset(config: Config, gh: Gh) -> Plan:
    """Create or update the branch ruleset, preserving other rules."""
    plan = Plan(title="Branch ruleset")
    payload = _ruleset_payload(config)
    try:
        data = gh.api_read(f"repos/{config.repo}/rulesets")
        rulesets = data if isinstance(data, list) else []
        current = next((r for r in rulesets if r.get("name") == config.ruleset.name), None)
        detail = current
        if current and current.get("id"):
            detail = gh.api_read(f"repos/{config.repo}/rulesets/{current['id']}") or current
    except GhError as exc:
        plan.errors.append(f"cannot read rulesets: {exc}")
        return plan
    if detail and current:
        target = _merge_ruleset(detail, payload)
        if _same(detail, target):
            plan.skipped.append(f"{config.ruleset.name}: unchanged")
            return plan
        plan.changes.append(
            Change(
                "ruleset",
                "update",
                config.ruleset.name,
                old=pretty(detail) + "\n",
                new=pretty(target) + "\n",
                run=lambda: gh.api_write(
                    "PUT", f"repos/{config.repo}/rulesets/{current['id']}", target
                ),
            )
        )
        return plan
    plan.changes.append(
        Change(
            "ruleset",
            "create",
            config.ruleset.name,
            new=pretty(payload) + "\n",
            run=lambda: gh.api_write("POST", f"repos/{config.repo}/rulesets", payload),
        )
    )
    return plan


# --- Bootstrap --------------------------------------------------------------
def plan_bootstrap(gh: Gh) -> Plan:
    def dispatch() -> Action:
        if gh.dry_run:
            return Action("workflow", "agent-bootstrap.yml", "would dispatch", True)
        url = gh.workflow_run("agent-bootstrap.yml")
        return Action("workflow", "agent-bootstrap.yml", url or "dispatched", True)

    return single(
        Change("workflow", "dispatch", "agent-bootstrap.yml", new="run on the default branch", run=dispatch),
        "Agent Bootstrap",
    )


# --- Everything -------------------------------------------------------------
def plan_all(
    config: Config,
    gh: Gh,
    *,
    prompt_values: dict[str, str] | None = None,
    reset_secrets: bool = False,
    include_labels: bool = True,
    include_policy: bool = True,
    include_ruleset: bool = True,
) -> Plan:
    """Build the whole setup as one plan; a palette error stops before anything."""
    plan = Plan(title="Full setup")
    if include_labels:
        try:
            _palette(config)
        except FileError as exc:
            plan.errors.append(str(exc))
            return plan
    plan.add(plan_secrets(config, gh, prompt_values=prompt_values, reset=reset_secrets))
    plan.add(plan_variables(config, gh))
    if plan.errors:
        plan.changes = []
        return plan
    if include_labels:
        plan.add(plan_labels(config, gh, repair=True))
    if include_policy:
        plan.add(plan_policy(config, gh))
    if include_ruleset:
        plan.add(plan_ruleset(config, gh))
    return plan


def apply_secrets(config: Config, gh: Gh, **kwargs) -> ApplyResult:
    return plan_secrets(config, gh, **kwargs).execute()


def apply_variables(config: Config, gh: Gh, **kwargs) -> ApplyResult:
    return plan_variables(config, gh, **kwargs).execute()


def apply_labels(config: Config, gh: Gh, **kwargs) -> ApplyResult:
    return plan_labels(config, gh, **kwargs).execute()


def apply_policy(config: Config, gh: Gh) -> ApplyResult:
    return plan_policy(config, gh).execute()


def apply_ruleset(config: Config, gh: Gh) -> ApplyResult:
    return plan_ruleset(config, gh).execute()


def apply_bootstrap(config: Config, gh: Gh) -> ApplyResult:
    return plan_bootstrap(gh).execute()


def apply_all(config: Config, gh: Gh, **kwargs) -> ApplyResult:
    return plan_all(config, gh, **kwargs).execute()


def summarize(result: ApplyResult, dry_run: bool) -> str:
    """Render a short plain-language summary."""
    verb = "would" if dry_run else "did"
    lines = [f"{verb} {len(result.actions)} write(s)"]
    if result.skipped:
        lines.append(f"skipped {len(result.skipped)}")
    if result.errors:
        lines.append(f"{len(result.errors)} error(s)")
    return "; ".join(lines)
