"""Editable public configuration files.

Only public sources are listed here. Secret-bearing files (the OpenCode
config, the OpenShare live config, tokens and keys) are edited through the
Secrets and OpenShare screens and never rendered as text.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from .config import Config

LABELS_PATH = ".github/labels.txt"
COMPLIANCE_PATH = ".github/compliance.toml"
PROMPTS_DIR = ".github/prompts"
PROMPTS_PARTS = ".github/prompts/parts"
SECURITY_BRIEFS = (
    ".github/prompts/security-brief.md",
    ".github/prompts/security-brief-guest.md",
)


class FileError(RuntimeError):
    """A file could not be read, parsed or validated."""


@dataclass(frozen=True)
class EditableFile:
    """One public file the Files screen can edit."""

    path: str
    title: str
    kind: str
    description: str
    docs: str = ""


def validate_labels(text: str) -> None:
    """Validate the five-field label palette."""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("|")
        if len(parts) != 5:
            raise FileError(f"labels line must have 5 fields: {line[:60]}")
        name, color, description = parts[0].strip(), parts[1].lstrip("#"), parts[4]
        if not name:
            raise FileError(f"labels line has no name: {line[:60]}")
        if len(color) != 6 or any(ch not in "0123456789abcdefABCDEF" for ch in color):
            raise FileError(f"{name}: color must be six hex characters")
        if len(description) > 100:
            raise FileError(f"{name}: description is over GitHub's 100-character limit")


def compliance_documents(config: Config) -> list[tuple[str, str]]:
    """Return (name, repository-relative path) for the configured rule documents."""
    path = config.repo_root / COMPLIANCE_PATH
    if not path.exists():
        return []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        return []
    documents = data.get("document")
    if not isinstance(documents, list):
        return []
    result: list[tuple[str, str]] = []
    for document in documents:
        if not isinstance(document, dict):
            continue
        name = document.get("name")
        rule_path = document.get("path")
        if isinstance(name, str) and isinstance(rule_path, str):
            result.append((name, rule_path))
    return result


def validate_compliance(text: str, repo_root: Path) -> None:
    """Validate the compliance document list and that every rule file exists."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise FileError(f"invalid TOML: {exc}") from exc
    documents = data.get("document")
    if not isinstance(documents, list) or not documents:
        raise FileError("at least one [[document]] is required")
    names: set[str] = set()
    for index, document in enumerate(documents, 1):
        if not isinstance(document, dict):
            raise FileError(f"document {index} must be a table")
        name = document.get("name")
        if not isinstance(name, str) or not name.strip():
            raise FileError(f"document {index}: name is required")
        if name in names:
            raise FileError(f"document name is duplicated: {name}")
        names.add(name)
        rule_path = document.get("path")
        instructions = document.get("instructions")
        if rule_path is None and instructions is None:
            raise FileError(f"{name}: path or instructions is required")
        if rule_path is not None:
            if not isinstance(rule_path, str):
                raise FileError(f"{name}: path must be a string")
            candidate = Path(rule_path)
            if candidate.is_absolute() or ".." in candidate.parts:
                raise FileError(f"{name}: path must be repository-relative without ..")
            if not (repo_root / candidate).is_file():
                raise FileError(f"{name}: rule file not found: {rule_path}")
        if instructions is not None and not isinstance(instructions, str):
            raise FileError(f"{name}: instructions must be a string")
        apply_to = document.get("apply_to")
        if apply_to is not None and (
            not isinstance(apply_to, list) or any(not isinstance(item, str) for item in apply_to)
        ):
            raise FileError(f"{name}: apply_to must be a list of strings")


def editable_files(config: Config) -> list[EditableFile]:
    """Return every public configuration file, with compliance and prompt files."""
    files = [
        EditableFile(
            LABELS_PATH,
            "Label palette",
            "labels",
            "The whole label system: name|color|class|who|description.",
            "docs/customization.md#the-label-palette",
        ),
        EditableFile(
            COMPLIANCE_PATH,
            "Compliance rule index",
            "compliance",
            "Names and scopes the compliance rule documents.",
            "docs/workflows/compliance-check.md",
        ),
    ]
    for name, path in compliance_documents(config):
        files.append(
            EditableFile(
                path,
                f"Rule: {name}",
                "markdown",
                "Compliance rule document.",
                "docs/workflows/compliance-check.md",
            )
        )
    parts = config.repo_root / PROMPTS_PARTS
    if parts.is_dir():
        for path in sorted(parts.glob("*.md")):
            rel = path.relative_to(config.repo_root).as_posix()
            files.append(
                EditableFile(
                    rel,
                    f"Prompt part: {path.stem}",
                    "markdown",
                    "Agent standing instruction part.",
                    "docs/customization.md#prompts",
                )
            )
    for rel in SECURITY_BRIEFS:
        if (config.repo_root / rel).is_file():
            files.append(
                EditableFile(
                    rel,
                    f"Prompt brief: {Path(rel).stem}",
                    "markdown",
                    "Security brief loaded by the agent lanes.",
                    "docs/customization.md#prompts",
                )
            )
    return files


def read_file(entry: EditableFile, config: Config) -> str:
    """Read one editable file; a missing file reads as empty."""
    path = config.repo_root / entry.path
    if not path.exists():
        return ""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise FileError(f"cannot read {entry.path}: {exc}") from exc


def write_file(entry: EditableFile, text: str, config: Config) -> Path:
    """Validate and write one editable file."""
    if entry.kind == "labels":
        validate_labels(text)
    elif entry.kind == "compliance":
        validate_compliance(text, config.repo_root)
    path = config.repo_root / entry.path
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except OSError as exc:
        raise FileError(f"cannot write {entry.path}: {exc}") from exc
    return path


def validate_file(entry: EditableFile, text: str, config: Config) -> None:
    """Validate one editable file without writing it."""
    if entry.kind == "labels":
        validate_labels(text)
    elif entry.kind == "compliance":
        validate_compliance(text, config.repo_root)
