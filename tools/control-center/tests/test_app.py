"""The TUI composes and refreshes against a fake gh."""

from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from typing import Any

from control_center.app import ControlCenterApp
from control_center.config import Config
from control_center.gh import Gh


class FakeRunner:
    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
        out = "[]"
        if "user" in args:
            out = json.dumps({"login": "mirrobot-agent"})
        return subprocess.CompletedProcess(args, 0, stdout=out, stderr="")


def test_app_mounts(tmp_path: Path) -> None:
    (tmp_path / "custom_providers.json").write_text(
        '{"model":"p/m","permission":{"bash":{"*":"allow"}}}', encoding="utf-8"
    )
    cfg = Config(repo_root=tmp_path, repo="o/r", dry_run=True)
    gh = Gh(repo="o/r", dry_run=True, runner=FakeRunner())
    app = ControlCenterApp(cfg, gh)

    async def run() -> None:
        async with app.run_test() as pilot:
            await pilot.pause()
            assert app.query_one("#secrets-table")
            assert app.query_one("#doctor-table")

    asyncio.run(run())
