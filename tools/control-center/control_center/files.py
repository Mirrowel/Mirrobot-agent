"""Editable repository settings files.

Only the two settings files live here: the label palette and the compliance
rule index. Prompt prose, rule documents and workflows are edited in an IDE.
The validators mirror the runtime checkers (render-labels.sh and
compliance-rules.py) so the control center cannot save a file a run rejects.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from .config import Config

LABELS_PATH = ".github/labels.txt"
COMPLIANCE_PATH = ".github/compliance.toml"
LABEL_CLASSES = (
    "kind",
    "flag",
    "severity",
    "value",
    "risk",
    "ai",
    "waiting",
    "resolution",
    "decision",
    "contribution",
    "automation",
)
MAINTAINER_CLASSES = {"decision", "contribution", "automation"}
MAX_DOCUMENT_BYTES = 200_000
MAX_DOCUMENTS = 32


class FileError(RuntimeError):
    """A file could not be read, parsed or validated."""


@dataclass(frozen=True)
class Label:
    """One palette row."""

    name: str
    color: str
    cls: str
    who: str
    description: str


@dataclass(frozen=True)
class EditableFile:
    """One settings file the Repo screen can edit."""

    path: str
    title: str
    kind: str
    description: str
    docs: str = ""


def parse_labels(text: str) -> list[Label]:
    """Parse and validate the palette exactly as render-labels.sh does."""
    seen: set[str] = set()
    rows: list[Label] = []
    for raw in text.replace("\r", "").split("\n"):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = raw.split("|")
        if len(parts) != 5:
            raise FileError(f"want name|color|class|who|description: {line[:60]}")
        name, color, cls, who, description = parts
        if name != name.strip():
            raise FileError(f"name has leading or trailing whitespace: {name}")
        if name in seen:
            raise FileError(f"duplicate label name: {name}")
        seen.add(name)
        if len(color) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in color):
            raise FileError(f"{name}: color must be six hex digits without '#'")
        if cls not in LABEL_CLASSES:
            raise FileError(f"{name}: unknown class {cls!r}; one of {', '.join(LABEL_CLASSES)}")
        if who not in {"agent", "maintainer"}:
            raise FileError(f"{name}: who must be agent or maintainer")
        if (cls in MAINTAINER_CLASSES) != (who == "maintainer"):
            raise FileError(
                f"{name}: only {', '.join(sorted(MAINTAINER_CLASSES))} labels belong to the maintainer"
            )
        if not description:
            raise FileError(f"{name}: empty description")
        if len(description) > 100:
            raise FileError(f"{name}: description over 100 characters")
        rows.append(Label(name, color, cls, who, description))
    return rows


def validate_labels(text: str) -> None:
    """Validate the palette; raises FileError on the first problem."""
    parse_labels(text)


def validate_compliance(text: str, repo_root: Path) -> None:
    """Validate the rule index exactly as compliance-rules.py does."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise FileError(f"invalid TOML: {exc}") from exc
    documents = data.get("document")
    if not isinstance(documents, list) or not documents:
        raise FileError("at least one [[document]] is required")
    if len(documents) > MAX_DOCUMENTS:
        raise FileError(f"more than {MAX_DOCUMENTS} documents")
    names: set[str] = set()
    root = repo_root.resolve()
    for index, document in enumerate(documents, 1):
        if not isinstance(document, dict):
            raise FileError(f"document #{index} is not a table")
        name = document.get("name")
        if not isinstance(name, str) or not name.strip():
            raise FileError(f"document #{index} has no name")
        if name in names:
            raise FileError(f"duplicate document name: {name}")
        names.add(name)
        rule_path = document.get("path")
        has_path = isinstance(rule_path, str) and rule_path.strip() != ""
        instructions = document.get("instructions")
        has_inline = isinstance(instructions, str) and instructions.strip() != ""
        if has_path == has_inline:
            raise FileError(f"{name}: needs exactly one of path or instructions")
        apply_to = document.get("apply_to", [])
        if not isinstance(apply_to, list) or not all(
            isinstance(item, str) and item.strip() for item in apply_to
        ):
            raise FileError(f"{name}: apply_to must be a list of non-empty globs")
        if has_path:
            if rule_path.startswith(("/", "\\")) or ":" in rule_path:
                raise FileError(f"{name}: path must be repository-relative: {rule_path!r}")
            path = (root / rule_path).resolve()
            try:
                path.relative_to(root)
            except ValueError as exc:
                raise FileError(f"{name}: path escapes the repository: {rule_path}") from exc
            if not path.is_file():
                raise FileError(f"{name}: rule document not found: {rule_path}")
            if path.stat().st_size > MAX_DOCUMENT_BYTES:
                raise FileError(f"{name}: rule document over {MAX_DOCUMENT_BYTES} bytes")


def editable_files(config: Config) -> list[EditableFile]:
    """Return the two settings files the Repo screen edits."""
    return [
        EditableFile(
            LABELS_PATH,
            "Label palette",
            "labels",
            "One line per label: name|color|class|who|description.",
            "docs/customization.md#the-label-palette",
        ),
        EditableFile(
            COMPLIANCE_PATH,
            "Compliance rules",
            "compliance",
            "Names and scopes the compliance rule documents.",
            "docs/workflows/compliance-check.md",
        ),
    ]


def read_file(entry: EditableFile, config: Config) -> str:
    """Read one settings file; a missing file reads as empty."""
    path = config.repo_root / entry.path
    if not path.exists():
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise FileError(f"cannot read {entry.path}: {exc}") from exc


def validate_file(entry: EditableFile, text: str, config: Config) -> None:
    """Validate one settings file without writing it."""
    if entry.kind == "labels":
        validate_labels(text)
    elif entry.kind == "compliance":
        validate_compliance(text, config.repo_root)


def write_file(entry: EditableFile, text: str, config: Config) -> Path:
    """Validate and write one settings file."""
    validate_file(entry, text, config)
    path = config.repo_root / entry.path
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except OSError as exc:
        raise FileError(f"cannot write {entry.path}: {exc}") from exc
    return path
