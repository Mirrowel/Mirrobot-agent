"""Changes, plans and the diff every save or apply shows.

A Change carries what the user sees (old and new, already masked) and the
callable that performs the write. A Plan is a list of changes plus the items
that were skipped and the errors that stopped the plan. Nothing here prints a
secret: secret changes describe their source and byte count only.
"""

from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass, field
from typing import Callable

from rich.text import Text

from .gh import Action, GhError

SECRET_KEY = re.compile(r"(?i)(api[-_]?key|key|token|secret|password|passwd|authorization|cookie)")


@dataclass
class ApplyResult:
    """Collected actions from one executed plan."""

    actions: list[Action] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> int:
        return sum(1 for a in self.actions if a.ok is not False)

    def extend(self, actions: list[Action]) -> None:
        self.actions.extend(actions)


@dataclass
class Change:
    """One planned write with a masked before/after for the diff view."""

    kind: str
    op: str
    target: str
    old: str | None = None
    new: str | None = None
    detail: str = ""
    run: Callable[[], Action] | None = None

    def lines(self) -> list[str]:
        head = f"{self.kind} {self.op}: {self.target}"
        if self.detail:
            head += f"  ({self.detail})"
        out = [head]
        if self.old is None and self.new is None:
            return out
        if self.op == "delete":
            out.extend(f"- {line}" for line in _lines(self.old or ""))
            return out
        if self.old is None:
            out.extend(f"+ {line}" for line in _lines(self.new or ""))
            return out
        if self.new is None:
            out.extend(f"- {line}" for line in _lines(self.old or ""))
            return out
        if "\n" in self.old or "\n" in self.new or len(self.old) > 160 or len(self.new) > 160:
            out.extend(unified(self.old, self.new, self.target))
        else:
            out.append(f"- {self.old}")
            out.append(f"+ {self.new}")
        return out


@dataclass
class Plan:
    """A set of changes the user reviews before anything is written."""

    title: str = "Apply"
    changes: list[Change] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def add(self, other: Plan) -> None:
        self.changes.extend(other.changes)
        self.skipped.extend(other.skipped)
        self.errors.extend(other.errors)

    def lines(self) -> list[str]:
        out: list[str] = []
        for change in self.changes:
            out.extend(change.lines())
            out.append("")
        if self.errors:
            out.append("Errors (nothing is written while these remain):")
            out.extend(f"! {error}" for error in self.errors)
        if self.skipped:
            out.append("")
            out.append(f"{len(self.skipped)} item(s) left unchanged or without a source")
        return out

    def execute(self) -> ApplyResult:
        result = ApplyResult(skipped=list(self.skipped))
        result.errors.extend(self.errors)
        if self.errors:
            return result
        for change in self.changes:
            if change.run is None:
                continue
            try:
                action = change.run()
            except GhError as exc:
                result.errors.append(f"{change.target}: {exc}")
                continue
            result.actions.append(action)
        return result


def _lines(text: str) -> list[str]:
    return text.splitlines() or [""]


def unified(old: str | None, new: str | None, label: str = "file") -> list[str]:
    """Return unified diff lines between two texts; None means the file is new."""
    before = (old or "").splitlines()
    after = (new or "").splitlines()
    from_file = label if old is not None else "/dev/null"
    to_file = label if new is not None else "/dev/null"
    diff = difflib.unified_diff(
        before, after, fromfile=from_file, tofile=to_file, lineterm="", n=2
    )
    return [line.rstrip("\n") for line in diff]


def mask(value, key: str | None = None):
    """Return a copy of a JSON-like value with secret-looking leaves replaced."""
    if isinstance(value, dict):
        if key is not None and key.lower() == "headers":
            return {name: "***" for name in value}
        return {name: mask(item, name) for name, item in value.items()}
    if isinstance(value, list):
        return [mask(item, key) for item in value]
    if isinstance(value, str) and key is not None and SECRET_KEY.search(key):
        return "***"
    return value


def pretty(value) -> str:
    """Pretty JSON for a diff; secrets must be masked before this."""
    return json.dumps(value, indent=2, ensure_ascii=False)


def colored(lines: list[str]) -> list[Text]:
    """Color diff lines for the screen and the terminal."""
    out: list[Text] = []
    for line in lines:
        if line.startswith("+"):
            out.append(Text(line, style="green"))
        elif line.startswith("-"):
            out.append(Text(line, style="red"))
        elif line.startswith("@@"):
            out.append(Text(line, style="cyan"))
        elif line.startswith("!"):
            out.append(Text(line, style="red"))
        elif line and line[0].isalpha() and ":" in line.split("(", 1)[0]:
            out.append(Text(line, style="bold"))
        else:
            out.append(Text(line, style="dim"))
    return out
