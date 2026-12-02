"""Public configuration file validation and editing."""

from __future__ import annotations

from pathlib import Path

import pytest

from control_center.config import Config
from control_center.files import (
    COMPLIANCE_PATH,
    FileError,
    editable_files,
    read_file,
    validate_compliance,
    validate_labels,
    write_file,
)


def test_labels_validation() -> None:
    validate_labels("bug|d73a4a|type|agent|Something is wrong\n")
    with pytest.raises(FileError):
        validate_labels("bug|d73a4a|type\n")
    with pytest.raises(FileError):
        validate_labels("bug|zzzzzz|type|agent|Something\n")
    with pytest.raises(FileError):
        validate_labels("bug|d73a4a|type|agent|" + "x" * 101 + "\n")


def test_compliance_requires_existing_rule_files(tmp_path: Path) -> None:
    (tmp_path / ".github" / "compliance").mkdir(parents=True)
    (tmp_path / ".github" / "compliance" / "rule.md").write_text("# Rule\n", encoding="utf-8")
    good = '[[document]]\nname = "Rule"\npath = ".github/compliance/rule.md"\n'
    validate_compliance(good, tmp_path)
    with pytest.raises(FileError):
        validate_compliance(
            '[[document]]\nname = "Missing"\npath = ".github/compliance/missing.md"\n',
            tmp_path,
        )
    with pytest.raises(FileError):
        validate_compliance(
            '[[document]]\nname = "Rule"\npath = "../outside.md"\n', tmp_path
        )


def test_editable_files_lists_compliance_and_prompts(tmp_path: Path) -> None:
    (tmp_path / ".github" / "compliance").mkdir(parents=True)
    (tmp_path / ".github" / "compliance" / "rule.md").write_text("# Rule\n", encoding="utf-8")
    (tmp_path / ".github" / "prompts" / "parts").mkdir(parents=True)
    (tmp_path / ".github" / "prompts" / "parts" / "core.md").write_text("core", encoding="utf-8")
    (tmp_path / ".github" / "prompts" / "security-brief.md").write_text("brief", encoding="utf-8")
    (tmp_path / ".github" / "labels.txt").write_text(
        "bug|d73a4a|type|agent|Something is wrong\n", encoding="utf-8"
    )
    (tmp_path / COMPLIANCE_PATH).write_text(
        '[[document]]\nname = "Rule"\npath = ".github/compliance/rule.md"\n',
        encoding="utf-8",
    )
    cfg = Config(repo_root=tmp_path, repo="o/r")
    files = editable_files(cfg)
    paths = {entry.path for entry in files}
    assert ".github/labels.txt" in paths
    assert COMPLIANCE_PATH in paths
    assert ".github/compliance/rule.md" in paths
    assert ".github/prompts/parts/core.md" in paths
    assert ".github/prompts/security-brief.md" in paths


def test_write_and_read_labels(tmp_path: Path) -> None:
    (tmp_path / ".github").mkdir()
    (tmp_path / ".github" / "labels.txt").write_text(
        "bug|d73a4a|type|agent|Something is wrong\n", encoding="utf-8"
    )
    cfg = Config(repo_root=tmp_path, repo="o/r")
    entry = next(entry for entry in editable_files(cfg) if entry.kind == "labels")
    text = read_file(entry, cfg)
    text += "wish|0e8a16|kind|agent|A bare idea\n"
    path = write_file(entry, text, cfg)
    assert path.read_text(encoding="utf-8") == text
