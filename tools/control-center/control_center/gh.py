"""Thin, dry-run-aware gateway to the GitHub CLI.

Reads always execute. Writes are recorded when dry_run is on and only reach
`gh` when it is off. Every secret or variable value travels on stdin, never as
a process argument.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from typing import Any, Callable

GH_API_VERSION = "2026-03-10"


class GhError(RuntimeError):
    """A gh call failed."""


@dataclass
class Action:
    """One planned or executed write."""

    kind: str
    target: str
    detail: str = ""
    ok: bool | None = None
    error: str = ""


@dataclass
class Gh:
    """Repository-scoped gh calls with an explicit write gate."""

    repo: str
    dry_run: bool = True
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run
    actions: list[Action] = field(default_factory=list)
    last_output: str = ""

    def _run(
        self,
        args: list[str],
        *,
        stdin: str | None = None,
        write: bool = False,
        timeout: int = 120,
    ) -> str:
        """Run gh, or record a write in dry-run mode."""
        command = ["gh", *args]
        if write and self.dry_run:
            return ""
        try:
            proc = self.runner(
                command,
                input=stdin,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        except OSError as exc:
            raise GhError(f"cannot run gh: {exc}") from exc
        except subprocess.TimeoutExpired as exc:
            raise GhError(f"gh {' '.join(args)} timed out") from exc
        if proc.returncode != 0:
            message = (proc.stderr or proc.stdout or "").strip()
            raise GhError(message or f"gh {' '.join(args)} failed")
        self.last_output = proc.stdout or ""
        return self.last_output

    def _record(self, kind: str, target: str, detail: str = "") -> Action:
        action = Action(kind=kind, target=target, detail=detail, ok=True)
        self.actions.append(action)
        return action

    # Reads -----------------------------------------------------------------
    def repo_info(self) -> dict[str, Any]:
        """Return the repository object."""
        return json.loads(self._run(["api", f"repos/{self.repo}"]) or "{}")

    def user(self) -> dict[str, Any]:
        """Return the authenticated user."""
        return json.loads(self._run(["api", "user"]) or "{}")

    def secret_list(self) -> dict[str, str]:
        """Return secret name to updatedAt."""
        out = self._run(["secret", "list", "--repo", self.repo, "--json", "name,updatedAt"])
        try:
            rows = json.loads(out or "[]")
        except json.JSONDecodeError as exc:
            raise GhError("gh secret list returned invalid JSON") from exc
        return {row["name"]: row.get("updatedAt", "") for row in rows if "name" in row}

    def variable_list(self) -> dict[str, str]:
        """Return variable name to value."""
        out = self._run(
            ["variable", "list", "--repo", self.repo, "--json", "name,value,updatedAt"]
        )
        try:
            rows = json.loads(out or "[]")
        except json.JSONDecodeError as exc:
            raise GhError("gh variable list returned invalid JSON") from exc
        return {row["name"]: row.get("value", "") for row in rows if "name" in row}

    def label_list(self) -> list[dict[str, Any]]:
        """Return the live labels."""
        out = self._run(
            [
                "label",
                "list",
                "--repo",
                self.repo,
                "--limit",
                "200",
                "--json",
                "name,color,description",
            ]
        )
        try:
            return json.loads(out or "[]")
        except json.JSONDecodeError as exc:
            raise GhError("gh label list returned invalid JSON") from exc

    def api_read(self, endpoint: str) -> Any:
        """GET a REST endpoint and return parsed JSON."""
        out = self._run(["api", "-H", f"X-GitHub-Api-Version: {GH_API_VERSION}", endpoint])
        try:
            return json.loads(out or "null")
        except json.JSONDecodeError as exc:
            raise GhError(f"gh api {endpoint} returned invalid JSON") from exc

    def workflow_run(self, workflow: str, ref: str = "") -> str:
        """Dispatch a workflow and return the created run URL if gh printed it."""
        if self.dry_run:
            self._record("workflow", workflow, "would dispatch")
            return ""
        args = ["workflow", "run", workflow, "--repo", self.repo]
        if ref:
            args += ["--ref", ref]
        return self._run(args, write=True).strip()

    def run_list(self, workflow: str = "", limit: int = 5) -> list[dict[str, Any]]:
        """List recent runs."""
        args = ["run", "list", "--repo", self.repo, "--limit", str(limit)]
        if workflow:
            args += ["--workflow", workflow]
        args += ["--json", "databaseId,url,status,conclusion,displayTitle,createdAt"]
        out = self._run(args)
        try:
            return json.loads(out or "[]")
        except json.JSONDecodeError:
            return []

    def run_view(self, run_id: int) -> dict[str, Any]:
        """Return one run."""
        out = self._run(
            [
                "run",
                "view",
                str(run_id),
                "--repo",
                self.repo,
                "--json",
                "databaseId,url,status,conclusion,displayTitle,createdAt",
            ]
        )
        return json.loads(out or "{}")

    # Writes ----------------------------------------------------------------
    def secret_set(self, name: str, value: str) -> Action:
        """Set one secret with the value on stdin."""
        if self.dry_run:
            return self._record("secret", name, "would set")
        self._run(["secret", "set", name, "--repo", self.repo], stdin=value, write=True)
        return self._record("secret", name, "set")

    def variable_set(self, name: str, value: str) -> Action:
        """Set one variable with the value on stdin."""
        if self.dry_run:
            return self._record("variable", name, "would set")
        self._run(["variable", "set", name, "--repo", self.repo], stdin=value, write=True)
        return self._record("variable", name, "set")

    def variable_delete(self, name: str) -> Action:
        """Delete one variable; GitHub rejects empty values instead."""
        if self.dry_run:
            return self._record("variable", name, "would delete")
        self._run(["variable", "delete", name, "--repo", self.repo], write=True)
        return self._record("variable", name, "deleted")

    def secret_delete(self, name: str) -> Action:
        """Delete one secret. The only way to retire a value; it cannot be read back."""
        if self.dry_run:
            return self._record("secret", name, "would delete")
        self._run(["secret", "delete", name, "--repo", self.repo], write=True)
        return self._record("secret", name, "deleted")

    def label_create(self, name: str, color: str, description: str) -> Action:
        """Create one label."""
        if self.dry_run:
            return self._record("label", name, "would create")
        self._run(
            [
                "label",
                "create",
                name,
                "--repo",
                self.repo,
                "--color",
                color,
                "--description",
                description,
            ],
            write=True,
        )
        return self._record("label", name, "created")

    def label_edit(self, name: str, color: str, description: str) -> Action:
        """Update one label to the palette values."""
        if self.dry_run:
            return self._record("label", name, "would update")
        self._run(
            [
                "label",
                "edit",
                name,
                "--repo",
                self.repo,
                "--color",
                color,
                "--description",
                description,
            ],
            write=True,
        )
        return self._record("label", name, "updated")

    def api_write(self, method: str, endpoint: str, payload: Any) -> Action:
        """Write a REST payload with the JSON on stdin."""
        body = json.dumps(payload, separators=(",", ":"))
        target = endpoint
        if self.dry_run:
            action = self._record("api", target, f"would {method}")
            action.detail = f"would {method} ({len(body)} bytes)"
            return action
        self._run(
            [
                "api",
                "-X",
                method,
                "-H",
                f"X-GitHub-Api-Version: {GH_API_VERSION}",
                "--input",
                "-",
                endpoint,
            ],
            stdin=body,
            write=True,
        )
        return self._record("api", target, method)
