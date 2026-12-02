"""Permission profile comparison against permissions.example.json.

The effective-verdict semantics live in the repository's own checker
(.github/actions/bot-setup/permission-drift.py), which is loaded from source
so this module cannot drift from what Bot Setup enforces at boot.
"""

from __future__ import annotations

import importlib.util
import json
from dataclasses import dataclass
from pathlib import Path

SCRIPT = Path(".github") / "actions" / "bot-setup" / "permission-drift.py"
EXAMPLE = Path(".github") / "actions" / "bot-setup" / "permissions.example.json"
DENY = "deny"


@dataclass(frozen=True)
class Loosened:
    """One pattern the live profile lets through where the example denies."""

    section: str
    probe: str
    example: str
    live: str


class PermissionError_(RuntimeError):
    """The example or the drift checker is unavailable."""


def example_path(repo_root: Path) -> Path:
    return repo_root / EXAMPLE


def load_example(repo_root: Path) -> dict:
    path = example_path(repo_root)
    if not path.exists():
        raise PermissionError_(f"example profile not found: {EXAMPLE}")
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("permission", {})
    except (OSError, ValueError) as exc:
        raise PermissionError_(f"cannot read {EXAMPLE}: {exc}") from exc


def _checker(repo_root: Path):
    path = repo_root / SCRIPT
    if not path.exists():
        raise PermissionError_(f"drift checker not found: {SCRIPT}")
    spec = importlib.util.spec_from_file_location("mirrobot_permission_drift", path)
    if spec is None or spec.loader is None:
        raise PermissionError_(f"cannot load {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def compare(repo_root: Path, live: dict) -> list[Loosened]:
    """Return every probe the live profile allows where the example denies."""
    checker = _checker(repo_root)
    example = load_example(repo_root)
    out: list[Loosened] = []
    for section, ex_val in example.items():
        ex_rules = checker.section_rules(ex_val)
        lv_rules = checker.section_rules((live or {}).get(section))
        probes = dict.fromkeys(p for p, _ in ex_rules)
        probes.update(dict.fromkeys(p for p, _ in lv_rules))
        for probe in probes:
            ex_verdict = checker.verdict(ex_rules, probe)
            live_verdict = checker.verdict(lv_rules, probe)
            if ex_verdict == DENY and live_verdict != DENY:
                out.append(Loosened(section, probe, ex_verdict, live_verdict))
    return out


def missing_rules(repo_root: Path, live: dict) -> list[tuple[str, str, str]]:
    """Return (section, pattern, verdict) for example rules absent from live."""
    example = load_example(repo_root)
    out: list[tuple[str, str, str]] = []
    for section, ex_val in example.items():
        if isinstance(ex_val, str):
            if not isinstance((live or {}).get(section), str):
                out.append((section, "*", ex_val))
            continue
        live_section = (live or {}).get(section)
        live_keys = set(live_section) if isinstance(live_section, dict) else set()
        for pattern, verdict in ex_val.items():
            if pattern not in live_keys:
                out.append((section, pattern, verdict))
    return out


def merge_example(repo_root: Path, live: dict) -> dict:
    """Append the missing example rules; last-match-wins keeps them effective."""
    example = load_example(repo_root)
    merged: dict = dict(live or {})
    for section, ex_val in example.items():
        current = merged.get(section)
        if isinstance(current, str):
            current = {"*": current}
        if not isinstance(current, dict):
            current = {}
        for pattern, verdict in (ex_val.items() if isinstance(ex_val, dict) else [("*", ex_val)]):
            if pattern not in current:
                current[pattern] = verdict
        merged[section] = current
    return merged
