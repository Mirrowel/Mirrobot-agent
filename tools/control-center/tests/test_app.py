"""The TUI reviews every save and apply as a diff before it happens."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from textual.widgets import Button, DataTable, Input, TabbedContent, TextArea

from control_center.app import DiffScreen, ControlCenterApp, PromptScreen
from control_center.config import load_config
from control_center.gh import Gh
from conftest import FakeRunner

PERMISSIONS_EXAMPLE = {
    "provider": {"your-provider": {"options": {"apiKey": "sk-replace-me"}, "models": {"m": {}}}},
    "model": "your-provider/m",
    "permission": {"bash": {"*": "allow", "sudo*": "deny"}},
}


def _setup(tmp_path: Path, *, with_config: bool = True) -> None:
    if with_config:
        (tmp_path / "custom_providers.json").write_text(
            '{"model":"p/m","provider":{"p":{"options":{"apiKey":"sk-live-secret"},"models":{"m":{}}}},"permission":{"bash":{"*":"allow"}}}',
            encoding="utf-8",
        )
    example = tmp_path / ".github" / "actions" / "bot-setup" / "permissions.example.json"
    example.parent.mkdir(parents=True)
    example.write_text(json.dumps(PERMISSIONS_EXAMPLE), encoding="utf-8")
    example.with_name("permission-drift.py").write_text(
        "def section_rules(v):\n    return [('*', v)] if isinstance(v, str) else ([(str(k), str(x)) for k, x in v.items()] if isinstance(v, dict) else [])\n"
        "def verdict(rules, probe):\n    v='allow'\n    for p,x in rules:\n        if p == '*' or p == probe: v=x\n    return v\n",
        encoding="utf-8",
    )
    (tmp_path / ".github" / "labels.txt").write_text("bug|d73a4a|kind|agent|Something is wrong\n", encoding="utf-8")
    (tmp_path / ".github" / "plugins").mkdir(parents=True)
    (tmp_path / ".github" / "plugins" / "openshare.ci.EXAMPLE.json").write_text(
        json.dumps(
            {
                "servers": {"https://your-openshare-worker.example.com": {"token": "osk_scoped_token_here"}},
                "authLogin": "mirrobot",
                "authPassword": "choose-a-viewer-password",
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "magic_context.EXAMPLE.jsonc").write_text('{"compaction": {"enabled": true}}\n', encoding="utf-8")
    (tmp_path / "control-center.toml").write_text(
        "# keep me\n[repo]\nname = \"o/r\"\ncustom_key = \"keep\"\n[flags]\ndry_run = true\n[variables]\nUNKNOWN_KEY = \"x\"\n",
        encoding="utf-8",
    )


async def _settle(pilot, app: ControlCenterApp) -> None:
    await app.workers.wait_for_complete()
    await pilot.pause()
    await app.workers.wait_for_complete()
    await pilot.pause()


async def _open(pilot, app: ControlCenterApp, tab: str) -> None:
    await _settle(pilot, app)
    app.query_one(TabbedContent).active = tab
    await _settle(pilot, app)


async def _confirm(pilot, app: ControlCenterApp) -> str:
    assert isinstance(app.screen, DiffScreen), f"expected a diff, got {type(app.screen).__name__}"
    shown = "\n".join(str(line) for line in app.screen.lines)
    app.screen.query_one("#ok", Button).press()
    await _settle(pilot, app)
    return shown


def test_app_mounts_and_leads_with_the_doctor(tmp_path: Path) -> None:
    _setup(tmp_path)
    app = ControlCenterApp(load_config(tmp_path), Gh(repo="o/r", dry_run=True, runner=FakeRunner(secrets=["OPENCODE_CONFIG_JSON"])))

    async def run() -> None:
        async with app.run_test(size=(140, 45)) as pilot:
            await _open(pilot, app, "dashboard")
            report = app.live.report
            assert report is not None and report.find("Identity pair").status == "fail"
            problems = len([c for c in report.checks if c.status != "ok"])
            table = app.query_one("#doctor-table", DataTable)
            assert table.row_count == problems
            assert str(app.query_one("#doctor-show-ok", Button).label) == "Show passing"
            app.query_one("#doctor-show-ok", Button).press()
            await _settle(pilot, app)
            assert table.row_count == len(report.checks)
            assert str(app.query_one("#doctor-show-ok", Button).label) == "Hide passing"

    asyncio.run(run())


def test_setting_a_secret_shows_the_diff_first(tmp_path: Path) -> None:
    _setup(tmp_path)
    gh = Gh(repo="o/r", dry_run=False, runner=FakeRunner())
    app = ControlCenterApp(load_config(tmp_path), gh)

    async def run() -> None:
        async with app.run_test(size=(140, 45)) as pilot:
            await _open(pilot, app, "secrets")
            app.query_one("#secrets-table", DataTable).move_cursor(row=0)
            app.query_one("#secret-source", Button).press()
            await _settle(pilot, app)
            assert isinstance(app.screen, DiffScreen)
            shown = "\n".join(str(line) for line in app.screen.lines)
            assert "secret create: OPENCODE_CONFIG_JSON" in shown
            assert "sk-live-secret" not in shown
            app.screen.query_one("#ok", Button).press()
            await _settle(pilot, app)
            assert any(a.kind == "secret" and a.target == "OPENCODE_CONFIG_JSON" for a in gh.actions)

    asyncio.run(run())


def test_explicit_set_on_an_existing_secret_is_an_update_not_a_silent_skip(tmp_path: Path) -> None:
    _setup(tmp_path)
    app = ControlCenterApp(load_config(tmp_path), Gh(repo="o/r", dry_run=True, runner=FakeRunner(secrets=["OPENCODE_CONFIG_JSON"])))

    async def run() -> None:
        async with app.run_test(size=(140, 45)) as pilot:
            await _open(pilot, app, "secrets")
            app.query_one("#secrets-table", DataTable).move_cursor(row=0)
            app.query_one("#secret-source", Button).press()
            await _settle(pilot, app)
            assert isinstance(app.screen, DiffScreen)
            assert "secret update: OPENCODE_CONFIG_JSON" in "\n".join(str(line) for line in app.screen.lines)
            app.screen.query_one("#cancel", Button).press()
            await _settle(pilot, app)

    asyncio.run(run())


def test_variable_edit_shows_old_and_new(tmp_path: Path) -> None:
    _setup(tmp_path)
    gh = Gh(repo="o/r", dry_run=False, runner=FakeRunner(variables={"AGENT_PAUSED": "false"}))
    app = ControlCenterApp(load_config(tmp_path), gh)

    async def run() -> None:
        async with app.run_test(size=(140, 45)) as pilot:
            await _open(pilot, app, "variables")
            app.query_one("#variables-table", DataTable).move_cursor(row=0)
            app.query_one("#variable-edit", Button).press()
            await _settle(pilot, app)
            assert isinstance(app.screen, PromptScreen)
            app.screen.query_one("#value", TextArea).text = "true"
            app.screen.query_one("#ok", Button).press()
            await _settle(pilot, app)
            shown = await _confirm(pilot, app)
            assert "- false" in shown and "+ true" in shown
            assert any(a.kind == "variable" and a.target == "AGENT_PAUSED" for a in gh.actions)

    asyncio.run(run())


def test_settings_save_shows_the_config_diff(tmp_path: Path) -> None:
    _setup(tmp_path)
    app = ControlCenterApp(load_config(tmp_path), Gh(repo="o/r", dry_run=True, runner=FakeRunner()))

    async def run() -> None:
        async with app.run_test(size=(140, 45)) as pilot:
            await _open(pilot, app, "settings")
            app.query_one("#cfg-repo", Input).value = "x/y"
            app.query_one("#save-settings", Button).press()
            await _settle(pilot, app)
            shown = await _confirm(pilot, app)
            assert '+name = "x/y"' in shown and '-name = "o/r"' in shown
            text = (tmp_path / "control-center.toml").read_text(encoding="utf-8")
            assert 'name = "x/y"' in text and "# keep me" in text and 'UNKNOWN_KEY = "x"' in text

    asyncio.run(run())


def test_opencode_create_from_example_and_masked_save(tmp_path: Path) -> None:
    _setup(tmp_path, with_config=False)
    app = ControlCenterApp(load_config(tmp_path), Gh(repo="o/r", dry_run=True, runner=FakeRunner()))

    async def run() -> None:
        async with app.run_test(size=(140, 45)) as pilot:
            await _open(pilot, app, "opencode")
            app.query_one("#oc-create", Button).press()
            await _settle(pilot, app)
            await _confirm(pilot, app)
            path = tmp_path / "custom_providers.json"
            assert path.exists() and "\n" not in path.read_text(encoding="utf-8").strip()
            app.query_one("#oc-model", Input).value = "your-provider/other"
            app.query_one("#oc-perm-example", Button).press()
            app.query_one("#oc-save", Button).press()
            await _settle(pilot, app)
            shown = await _confirm(pilot, app)
            assert "sk-replace-me" not in shown
            assert '-  "model": "your-provider/m",' in shown
            assert json.loads(path.read_text(encoding="utf-8"))["model"] == "your-provider/other"

    asyncio.run(run())


def test_opencode_drift_is_shown(tmp_path: Path) -> None:
    _setup(tmp_path)
    app = ControlCenterApp(load_config(tmp_path), Gh(repo="o/r", dry_run=True, runner=FakeRunner()))

    async def run() -> None:
        async with app.run_test(size=(140, 45)) as pilot:
            await _open(pilot, app, "opencode")
            app.query_one("#oc-perm-check", Button).press()
            await _settle(pilot, app)
            assert "sudo*" in str(app.query_one("#oc-drift").content)
            app.query_one("#oc-perm-merge", Button).press()
            await _settle(pilot, app)
            assert '"sudo*": "deny"' in app.query_one("#oc-permission", TextArea).text

    asyncio.run(run())


def test_openshare_save_masks_the_token(tmp_path: Path) -> None:
    _setup(tmp_path)
    app = ControlCenterApp(load_config(tmp_path), Gh(repo="o/r", dry_run=True, runner=FakeRunner()))

    async def run() -> None:
        async with app.run_test(size=(140, 45)) as pilot:
            await _open(pilot, app, "openshare")
            app.query_one("#os-worker", Input).value = "https://share.example.com"
            app.query_one("#os-token", Input).value = "osk_scoped_real"
            app.query_one("#os-password", Input).value = "viewer-password"
            app.query_one("#os-save", Button).press()
            await _settle(pilot, app)
            shown = await _confirm(pilot, app)
            assert "osk_scoped_real" not in shown and "viewer-password" not in shown
            assert (tmp_path / ".github" / "plugins" / "openshare.ci.config.json").exists()

    asyncio.run(run())


def test_repo_file_save_diffs_and_rejects_a_bad_palette(tmp_path: Path) -> None:
    _setup(tmp_path)
    app = ControlCenterApp(load_config(tmp_path), Gh(repo="o/r", dry_run=True, runner=FakeRunner()))

    async def run() -> None:
        async with app.run_test(size=(140, 45)) as pilot:
            await _open(pilot, app, "repo")
            editor = app.query_one("#repo-file-editor", TextArea)
            assert "bug|d73a4a" in editor.text
            editor.text += "bad|zzzzzz|kind|agent|x\n"
            app.query_one("#file-save", Button).press()
            await _settle(pilot, app)
            assert "six hex" in str(app.query_one("#repo-file-error").content)
            editor.text = "bug|d73a4a|kind|agent|Something is wrong\nwish|bfd4f2|kind|agent|A bare idea\n"
            app.query_one("#file-save", Button).press()
            await _settle(pilot, app)
            shown = await _confirm(pilot, app)
            assert "+wish|bfd4f2" in shown
            assert "wish|bfd4f2" in (tmp_path / ".github" / "labels.txt").read_text(encoding="utf-8")

    asyncio.run(run())


def test_help_opens_as_a_modal(tmp_path: Path) -> None:
    _setup(tmp_path)
    app = ControlCenterApp(load_config(tmp_path), Gh(repo="o/r", dry_run=True, runner=FakeRunner()))

    async def run() -> None:
        async with app.run_test(size=(140, 45)) as pilot:
            await _settle(pilot, app)
            await pilot.press("question_mark")
            assert type(app.screen).__name__ == "HelpScreen"
            await pilot.press("escape")
            assert type(app.screen).__name__ != "HelpScreen"

    asyncio.run(run())

