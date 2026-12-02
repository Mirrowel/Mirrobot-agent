"""The TUI composes, acts on the selected row and saves the config."""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from typing import Any

from textual.widgets import Button

from control_center.app import ControlCenterApp
from control_center.config import load_config
from control_center.gh import Gh


class FakeRunner:
    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
        out = "[]"
        if "secret" in args and "list" in args:
            out = json.dumps([{"name": "OPENCODE_CONFIG_JSON", "updatedAt": "now"}])
        elif "variable" in args and "list" in args:
            out = "[]"
        elif "label" in args and "list" in args:
            out = "[]"
        return subprocess.CompletedProcess(args, 0, stdout=out, stderr="")


def _write_config(tmp_path: Path) -> None:
    (tmp_path / "custom_providers.json").write_text(
        '{"model":"p/m","permission":{"bash":{"*":"allow"}}}', encoding="utf-8"
    )
    (tmp_path / "control-center.toml").write_text(
        "# keep me\n"
        "[repo]\n"
        'name = "o/r"\n'
        'custom_key = "keep"\n'
        "[flags]\n"
        "dry_run = true\n"
        "[variables]\n"
        'UNKNOWN_KEY = "x"\n',
        encoding="utf-8",
    )


def test_app_mounts(tmp_path: Path) -> None:
    _write_config(tmp_path)
    cfg = load_config(tmp_path)
    gh = Gh(repo="o/r", dry_run=True, runner=FakeRunner())
    app = ControlCenterApp(cfg, gh)

    async def run() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            assert app.query_one("#secrets-table")
            assert app.query_one("#doctor-table")

    asyncio.run(run())


def test_secret_button_uses_the_cursor_row(tmp_path: Path) -> None:
    _write_config(tmp_path)
    cfg = load_config(tmp_path)
    gh = Gh(repo="o/r", dry_run=True, runner=FakeRunner())
    app = ControlCenterApp(cfg, gh)

    async def run() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            app.query_one("TabbedContent").active = "secrets"
            await pilot.pause()
            table = app.query_one("#secrets-table")
            table.move_cursor(row=0)
            await pilot.click("#secret-source")
            await pilot.pause()
            assert any(
                action.kind == "secret" and action.target == "OPENCODE_CONFIG_JSON"
                for action in gh.actions
            )

    asyncio.run(run())


def test_settings_save_preserves_unknown_keys(tmp_path: Path) -> None:
    _write_config(tmp_path)
    cfg = load_config(tmp_path)
    gh = Gh(repo="o/r", dry_run=True, runner=FakeRunner())
    app = ControlCenterApp(cfg, gh)

    async def run() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            app.query_one("TabbedContent").active = "settings"
            await pilot.pause()
            app.query_one("#save-settings", Button).press()
            await pilot.pause()
            text = (tmp_path / "control-center.toml").read_text(encoding="utf-8")
            assert 'custom_key = "keep"' in text
            assert "# keep me" in text
            assert 'UNKNOWN_KEY = "x"' in text
            assert "required_status_checks" in text

    asyncio.run(run())
