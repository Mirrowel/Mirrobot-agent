"""Settings-file validators match the runtime checkers."""

from __future__ import annotations

from pathlib import Path

import pytest

from control_center.config import Config
from control_center.files import (
    COMPLIANCE_PATH,
    LABELS_PATH,
    FileError,
    editable_files,
    parse_labels,
    read_file,
    validate_compliance,
    validate_labels,
    write_file,
)


def test_labels_match_render_labels_rules() -> None:
    good = "bug|d73a4a|kind|agent|Something is wrong\n"
    assert parse_labels(good)[0].name == "bug"
    for bad in (
        "bug|zzzzzz|kind|agent|x\n",  # color
        "bug|d73a4a|type|agent|x\n",  # unknown class
        "bug|d73a4a|kind|robot|x\n",  # who
        "accepted|d73a4a|decision|agent|x\n",  # decision is maintainer-only
        "bug|d73a4a|kind|agent|\n",  # empty description
        " bug|d73a4a|kind|agent|x\n",  # leading space in the name
        "bug|d73a4a|kind|agent|" + "x" * 101 + "\n",
        "a|d73a4a|kind|agent|x\na|d73a4a|kind|agent|y\n",  # duplicate
        "bug|d73a4a|kind|agent\n",  # four fields
    ):
        with pytest.raises(FileError):
            validate_labels(bad)


def test_compliance_matches_compliance_rules_py(tmp_path: Path) -> None:
    (tmp_path / ".github" / "compliance").mkdir(parents=True)
    (tmp_path / ".github" / "compliance" / "rule.md").write_text("# Rule\n", encoding="utf-8")
    validate_compliance('[[document]]\nname = "Rule"\npath = ".github/compliance/rule.md"\n', tmp_path)
    for bad in (
        '[[document]]\nname = "R"\npath = ".github/compliance/rule.md"\ninstructions = """x"""\n',
        '[[document]]\nname = "R"\npath = ".github/compliance/missing.md"\n',
        '[[document]]\nname = "R"\npath = "../outside.md"\n',
        '[[document]]\nname = "R"\npath = ".github/compliance/rule.md"\napply_to = [""]\n',
        "[[document]]\nname = \"R\"\ninstructions = \"\"\"\"\"\"\n",
    ):
        with pytest.raises(FileError):
            validate_compliance(bad, tmp_path)
    (tmp_path / "big.md").write_text("x" * 200_001, encoding="utf-8")
    with pytest.raises(FileError):
        validate_compliance('[[document]]\nname = "Big"\npath = "big.md"\n', tmp_path)
    with pytest.raises(FileError):
        validate_compliance(
            "".join(f'[[document]]\nname = "D{i}"\ninstructions = """x"""\n' for i in range(33)),
            tmp_path,
        )


def test_only_settings_files_are_editable(tmp_path: Path) -> None:
    (tmp_path / ".github" / "prompts" / "parts").mkdir(parents=True)
    (tmp_path / ".github" / "prompts" / "parts" / "core.md").write_text("x", encoding="utf-8")
    cfg = Config(repo_root=tmp_path, repo="o/r")
    assert [entry.path for entry in editable_files(cfg)] == [LABELS_PATH, COMPLIANCE_PATH]


def test_write_and_read_labels(tmp_path: Path) -> None:
    (tmp_path / ".github").mkdir()
    (tmp_path / LABELS_PATH).write_text("bug|d73a4a|kind|agent|Something is wrong\n", encoding="utf-8")
    cfg = Config(repo_root=tmp_path, repo="o/r")
    entry = editable_files(cfg)[0]
    text = read_file(entry, cfg) + "wish|bfd4f2|kind|agent|A bare idea\n"
    assert write_file(entry, text, cfg).read_text(encoding="utf-8") == text
    with pytest.raises(FileError):
        write_file(entry, text + "bad|d73a4a|kind|agent\n", cfg)
