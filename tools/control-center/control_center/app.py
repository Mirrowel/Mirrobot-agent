"""The Textual control center."""

from __future__ import annotations

import secrets
from pathlib import Path
from typing import Iterable

from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    RichLog,
    Static,
    Switch,
    TabbedContent,
    TabPane,
)

from . import catalog
from .apply import ApplyResult, apply_all
from .config import Config, load_config, save_config
from .doctor import Check, Report, run_doctor
from .gh import Gh, GhError
from .sources import SourceError, resolve

CSS = """
Screen { background: $surface; }
#banner { padding: 0 1; color: $text-muted; }
.section { padding: 1 1 0 1; }
DataTable { height: 1fr; }
.hint { color: $text-muted; padding: 0 1; }
.actions { height: auto; padding: 1 0; }
#doctor-summary { padding: 0 1; }
#repo-status { padding: 0 1; color: $text-muted; }
Footer { background: $panel; }
"""


class SecretPrompt(ModalScreen[str | None]):
    """Ask for a secret value; saves the last prompt for the apply pass."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, name: str, hint: str) -> None:
        super().__init__()
        self.name = name
        self.hint = hint

    def compose(self) -> ComposeResult:
        with Vertical(id="prompt-box"):
            yield Label(f"Set {self.name}")
            yield Static(self.hint, classes="hint")
            yield Input(password=True, placeholder="value (hidden)")
            with Horizontal(classes="actions"):
                yield Button("Set", variant="primary", id="ok")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            value = self.query_one(Input).value.strip()
            self.dismiss(value or None)
        else:
            self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class VariableEdit(ModalScreen[str | None]):
    """Edit a public variable value."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, name: str, value: str) -> None:
        super().__init__()
        self.name = name
        self.value = value

    def compose(self) -> ComposeResult:
        with Vertical(id="prompt-box"):
            yield Label(f"Edit {self.name}")
            yield Input(value=self.value, placeholder="value")
            with Horizontal(classes="actions"):
                yield Button("Save", variant="primary", id="ok")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            self.dismiss(self.query_one(Input).value)
        else:
            self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ControlCenterApp(App[None]):
    """Operate the repository setup from one screen."""

    TITLE = "Mirrobot Control Center"
    SUB_TITLE = "repository setup"
    CSS = CSS
    BINDINGS = [
        Binding("r", "refresh", "Refresh"),
        Binding("ctrl+d", "doctor", "Doctor"),
        Binding("a", "apply", "Apply"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(self, config: Config, gh: Gh) -> None:
        super().__init__()
        self.config = config
        self.gh = gh
        self.report: Report | None = None
        self.prompt_values: dict[str, str] = {}
        self.secret_names: set[str] = set()
        self.variable_values: dict[str, str] = {}
        self.sources: dict[str, str] = {}

    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent():
            with TabPane("Dashboard", id="dashboard"):
                with VerticalScroll():
                    yield Static(id="dashboard-body", classes="section")
            with TabPane("Secrets", id="secrets"):
                with Vertical():
                    yield Static(
                        "Values are read from the configured files or prompted. They are never displayed.",
                        classes="hint",
                    )
                    yield DataTable(id="secrets-table")
                    with Horizontal(classes="actions"):
                        yield Button("Set selected from source", id="secret-source", variant="primary")
                        yield Button("Set selected from prompt", id="secret-prompt")
                        yield Button("Doctor", id="secret-doctor")
            with TabPane("Variables", id="variables"):
                with Vertical():
                    yield Static(
                        "Public values. Empty optional variables are intentionally absent.",
                        classes="hint",
                    )
                    yield DataTable(id="variables-table")
                    with Horizontal(classes="actions"):
                        yield Button("Edit selected", id="variable-edit", variant="primary")
                        yield Button("Reset to default", id="variable-reset")
            with TabPane("Sources", id="sources"):
                with Vertical():
                    yield Static(
                        "File sources used by the file-backed secrets. Paths are repo-relative.",
                        classes="hint",
                    )
                    yield DataTable(id="sources-table")
            with TabPane("Doctor", id="doctor"):
                with Vertical():
                    yield Static(id="doctor-summary", classes="section")
                    yield DataTable(id="doctor-table")
                    with Horizontal(classes="actions"):
                        yield Button("Run doctor", id="doctor-run", variant="primary")
            with TabPane("Repo", id="repo"):
                with Vertical():
                    yield Static(id="repo-status", classes="section")
                    with Horizontal(classes="actions"):
                        yield Button("Seed labels", id="run-labels")
                        yield Button("Apply Actions policy", id="run-policy")
                        yield Button("Apply ruleset", id="run-ruleset")
                        yield Button("Run Agent Bootstrap", id="run-bootstrap")
                    yield RichLog(id="repo-log", markup=False)
            with TabPane("Settings", id="settings"):
                with VerticalScroll():
                    yield Label("Repository")
                    yield Input(id="cfg-repo", placeholder="owner/repo")
                    yield Label("Dry run (on means nothing is written)")
                    yield Switch(value=True, id="cfg-dry")
                    yield Label("OpenCode config file")
                    yield Input(id="cfg-custom", placeholder="custom_providers.json")
                    yield Label("Magic Context config file")
                    yield Input(id="cfg-magic", placeholder="magic_context.config.jsonc")
                    yield Label("OpenShare config file")
                    yield Input(id="cfg-openshare", placeholder=".github/plugins/openshare.ci.config.json")
                    yield Label("Bot token file")
                    yield Input(id="cfg-token", placeholder="token.txt")
                    yield Label("App ID (stored in this config, not a secret file)")
                    yield Input(id="cfg-app-id", placeholder="123456")
                    yield Label("App private key file")
                    yield Input(id="cfg-bot-private", placeholder="path/to/app.private-key.pem")
                    yield Label("Session artifact public key file")
                    yield Input(id="cfg-artifact-pub", placeholder="path/to/public.pem")
                    yield Label("State key file")
                    yield Input(id="cfg-state-key", placeholder="path/to/state.key")
                    with Horizontal(classes="actions"):
                        yield Button("Save config", id="save-settings", variant="primary")
                        yield Button("Reload config", id="cfg-reload")
                        yield Button("Generate state key", id="cfg-gen-state")
            with TabPane("Help", id="help"):
                with VerticalScroll():
                    yield Static(id="help-body", classes="section")
        yield Footer()

    # Lifecycle ------------------------------------------------------------
    def on_mount(self) -> None:
        self.refresh_all()

    def refresh_all(self) -> None:
        self.refresh_secrets()
        self.refresh_variables()
        self.refresh_sources()
        self.refresh_dashboard()
        self.refresh_repo()
        self.refresh_settings()

    # Tables ---------------------------------------------------------------
    def _prepare(self, table_id: str, columns: list[str]) -> DataTable:
        table = self.query_one(f"#{table_id}", DataTable)
        if not table.columns:
            table.add_columns(*columns)
        return table

    def refresh_secrets(self) -> None:
        try:
            self.secret_names = set(self.gh.secret_list())
        except GhError as exc:
            self.secret_names = set()
            self.notify(f"cannot list secrets: {exc}", severity="error")
        table = self._prepare("secrets-table", ["Secret", "State", "Source"])
        table.clear()
        for entry in catalog.SECRETS:
            path = self.config.paths.custom_providers
            state = "set" if entry.name in self.secret_names else "missing" if entry.required else "optional"
            table.add_row(entry.name, state, self._source_label(entry), key=entry.name)

    def refresh_variables(self) -> None:
        try:
            self.variable_values = self.gh.variable_list()
        except GhError as exc:
            self.variable_values = {}
            self.notify(f"cannot list variables: {exc}", severity="error")
        table = self._prepare("variables-table", ["Variable", "State", "Value"])
        table.clear()
        for entry in catalog.VARIABLES:
            value = self.variable_values.get(entry.name)
            state = "set" if value is not None else "absent"
            shown = (value or "")[:48]
            table.add_row(entry.name, state, shown, key=entry.name)

    def refresh_sources(self) -> None:
        table = self._prepare("sources-table", ["Secret", "Path", "State"])
        table.clear()
        for entry in catalog.SECRETS:
            if entry.source not in {"file-json", "file-jsonc", "file-pem", "file-text"}:
                continue
            try:
                resolved = resolve(entry, self.config, gh=self.gh)
                self.sources[entry.name] = resolved.source
                state = "ok" if not resolved.warnings else "warn: " + "; ".join(resolved.warnings)
            except SourceError as exc:
                self.sources[entry.name] = ""
                state = f"missing or invalid: {exc}"
            table.add_row(entry.name, self._source_label(entry), state, key=entry.name)

    def refresh_dashboard(self) -> None:
        secret_set = len([e for e in catalog.SECRETS if e.name in self.secret_names])
        variable_set = len([e for e in catalog.VARIABLES if e.name in self.variable_values])
        body = (
            f"Repository: {self.config.repo}\n"
            f"Root: {self.config.repo_root}\n"
            f"Mode: {'dry run' if self.gh.dry_run else 'APPLY'}\n\n"
            f"Secrets set: {secret_set}/{len(catalog.SECRETS)}\n"
            f"Variables set: {variable_set}/{len(catalog.VARIABLES)}\n"
            f"Config: {self.config.config_path or 'not created yet'}\n\n"
            "Press r to refresh, d for the doctor, a to preview the full apply."
        )
        self.query_one("#dashboard-body", Static).update(body)

    def refresh_repo(self) -> None:
        rows = [
            f"Dry run: {'on' if self.gh.dry_run else 'off'}",
            f"Labels palette: {self.config.repo_root / '.github' / 'labels.txt'}",
            f"Actions policy: {self.config.policy.name}",
            f"Ruleset: {self.config.ruleset.name} (requires {', '.join(self.config.ruleset.required_status_checks)})",
            "",
            "A dry run only prints the planned writes. Toggle dry run off in the config to apply.",
        ]
        self.query_one("#repo-status", Static).update("\n".join(rows))
        self.query_one("#help-body", Static).update(
            "Docs live in docs/.\n\n"
            "- Configuration: docs/configuration.md\n"
            "- Getting started: docs/getting-started.md\n"
            "- Security: docs/security.md\n"
            "- Workflows: docs/workflows/overview.md\n"
            "- Control center: tools/control-center/README.md\n\n"
            "Each secret and variable in the catalog links to its configuration anchor."
        )

    def _source_label(self, entry: catalog.Entry) -> str:
        if entry.source == "prompt":
            return "prompt"
        if entry.source == "generate":
            return "generated"
        if entry.source == "auto":
            return "github /user"
        if entry.source == "literal":
            return "config/default"
        try:
            mapping = {
                "OPENCODE_CONFIG_JSON": self.config.paths.custom_providers,
                "MAGIC_CONTEXT_CONFIG_JSON": self.config.paths.magic_context,
                "OPENSHARE_CONFIG_JSON": self.config.paths.openshare,
                "ACCOUNT_GH_TOKEN": self.config.paths.bot_token,
                "SESSION_ARTIFACT_PUBKEY": self.config.paths.artifact_pubkey,
                "SESSION_STATE_KEY": self.config.paths.state_key,
            }
            return mapping.get(entry.name, entry.path)
        except Exception:
            return entry.path

    def refresh_settings(self) -> None:
        self.query_one("#cfg-repo", Input).value = self.config.repo
        self.query_one("#cfg-dry", Switch).value = self.config.dry_run
        self.query_one("#cfg-custom", Input).value = self.config.paths.custom_providers
        self.query_one("#cfg-magic", Input).value = self.config.paths.magic_context
        self.query_one("#cfg-openshare", Input).value = self.config.paths.openshare
        self.query_one("#cfg-token", Input).value = self.config.paths.bot_token
        self.query_one("#cfg-app-id", Input).value = self.config.values.get("BOT_APP_ID", "")
        self.query_one("#cfg-bot-private", Input).value = self.config.paths.bot_private_key
        self.query_one("#cfg-artifact-pub", Input).value = self.config.paths.artifact_pubkey
        self.query_one("#cfg-state-key", Input).value = self.config.paths.state_key

    def _save_settings(self) -> None:
        self.config.repo = self.query_one("#cfg-repo", Input).value.strip() or self.config.repo
        self.config.dry_run = self.query_one("#cfg-dry", Switch).value
        self.config.paths.custom_providers = self.query_one("#cfg-custom", Input).value.strip()
        self.config.paths.magic_context = self.query_one("#cfg-magic", Input).value.strip()
        self.config.paths.openshare = self.query_one("#cfg-openshare", Input).value.strip()
        self.config.paths.bot_token = self.query_one("#cfg-token", Input).value.strip()
        self.config.paths.bot_private_key = self.query_one("#cfg-bot-private", Input).value.strip()
        self.config.paths.artifact_pubkey = self.query_one("#cfg-artifact-pub", Input).value.strip()
        self.config.paths.state_key = self.query_one("#cfg-state-key", Input).value.strip()
        app_id = self.query_one("#cfg-app-id", Input).value.strip()
        if app_id:
            self.config.values["BOT_APP_ID"] = app_id
        else:
            self.config.values.pop("BOT_APP_ID", None)
        try:
            path = save_config(self.config)
        except OSError as exc:
            self.notify(f"cannot save config: {exc}", severity="error")
            return
        self.gh.repo = self.config.repo
        self.gh.dry_run = self.config.dry_run
        self.notify(f"config saved to {path.name}")
        self.refresh_all()

    def _reload_settings(self) -> None:
        try:
            self.config = load_config(self.config.repo_root, self.config.config_path)
        except Exception as exc:  # noqa: BLE001
            self.notify(f"cannot reload config: {exc}", severity="error")
            return
        self.gh.repo = self.config.repo
        self.gh.dry_run = self.config.dry_run
        self.refresh_all()
        self.notify("config reloaded")

    # Events ---------------------------------------------------------------
    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id == "secrets-table":
            self._set_secret(str(event.row_key.value or ""))
        elif event.data_table.id == "variables-table":
            self._edit_variable(str(event.row_key.value or ""))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button = event.button.id
        if button == "secret-source":
            row = self.query_one("#secrets-table", DataTable).cursor_row_key
            self._set_secret(str(row.value or ""))
        elif button == "secret-prompt":
            row = self.query_one("#secrets-table", DataTable).cursor_row_key
            self._prompt_secret(str(row.value or ""))
        elif button == "variable-edit":
            row = self.query_one("#variables-table", DataTable).cursor_row_key
            self._edit_variable(str(row.value or ""))
        elif button == "variable-reset":
            row = self.query_one("#variables-table", DataTable).cursor_row_key
            entry = catalog.BY_NAME.get(str(row.value or ""))
            if entry:
                self.gh.variable_set(entry.name, entry.default)
                self.refresh_variables()
        elif button == "doctor-run" or button == "secret-doctor":
            self.action_doctor()
        elif button == "run-labels":
            self._run_repo("labels")
        elif button == "run-policy":
            self._run_repo("policy")
        elif button == "run-ruleset":
            self._run_repo("ruleset")
        elif button == "run-bootstrap":
            self._run_repo("bootstrap")
        elif button == "save-settings":
            self._save_settings()
        elif button == "cfg-reload":
            self._reload_settings()
        elif button == "cfg-gen-state":
            self.prompt_values["SESSION_STATE_KEY"] = secrets.token_hex(64)
            self.notify("new state key staged; apply the secret deliberately")

    def action_refresh(self) -> None:
        self.refresh_all()
        self.notify("refreshed")

    def action_doctor(self) -> None:
        self.run_doctor_worker()

    def action_apply(self) -> None:
        result = apply_all(self.config, self.gh, prompt_values=self.prompt_values)
        self._log_result(result)
        self.refresh_all()

    def _set_secret(self, name: str) -> None:
        entry = catalog.BY_NAME.get(name)
        if not entry or entry.kind != "secret":
            return
        if entry.source == "prompt":
            self._prompt_secret(name)
            return
        try:
            resolved = resolve(entry, self.config, gh=self.gh)
        except SourceError as exc:
            self.notify(str(exc), severity="error")
            return
        if not resolved.value:
            self.notify("empty source; nothing written", severity="warning")
            return
        self.gh.secret_set(entry.name, resolved.value)
        self._log_result(
            ApplyResult(actions=self.gh.actions[-1:]),
        )
        self.refresh_secrets()

    def _prompt_secret(self, name: str) -> None:
        entry = catalog.BY_NAME.get(name)
        if not entry:
            return

        def done(value: str | None) -> None:
            if value is None:
                return
            self.prompt_values[name] = value
            self.gh.secret_set(name, value)
            self.notify(f"{name} staged" + (" (dry run)" if self.gh.dry_run else ""))
            self.refresh_secrets()

        self.push_screen(SecretPrompt(name, entry.description), done)

    def _edit_variable(self, name: str) -> None:
        entry = catalog.BY_NAME.get(name)
        if not entry or entry.kind != "variable":
            return

        def done(value: str | None) -> None:
            if value is None:
                return
            self.gh.variable_set(name, value)
            self.refresh_variables()

        self.push_screen(VariableEdit(name, self.variable_values.get(name, entry.default)), done)

    def _run_repo(self, what: str) -> None:
        from .apply import apply_bootstrap, apply_labels, apply_policy, apply_ruleset

        if what == "labels":
            result = apply_labels(self.config, self.gh)
        elif what == "policy":
            result = apply_policy(self.config, self.gh)
        elif what == "ruleset":
            result = apply_ruleset(self.config, self.gh)
        else:
            result = apply_bootstrap(self.config, self.gh)
        self._log_result(result)

    def _log_result(self, result: ApplyResult) -> None:
        log = self.query_one("#repo-log", RichLog)
        mode = "DRY RUN" if self.gh.dry_run else "APPLIED"
        log.write(f"[{mode}]")
        for action in result.actions:
            log.write(f"  {action.kind:8} {action.target} {action.detail} {action.error}")
        for skipped in result.skipped:
            log.write(f"  skip     {skipped}")
        for error in result.errors:
            log.write(f"  error    {error}")
        if not result.actions and not result.errors:
            log.write("  nothing to do")
        self.notify(f"{mode}: {len(result.actions)} write(s), {len(result.errors)} error(s)")

    @work(thread=True, exclusive=True)
    def run_doctor_worker(self) -> None:
        report = run_doctor(self.config, self.gh)
        self.call_from_thread(self._show_doctor, report)

    def _show_doctor(self, report: Report) -> None:
        self.report = report
        table = self._prepare("doctor-table", ["Check", "Status", "Detail", "Fix"])
        table.clear()
        for check in report.checks:
            table.add_row(check.name, check.status, check.detail, check.fix, key=check.name)
        summary = f"{report.ok} ok, {report.warn} warn, {report.fail} fail"
        self.query_one("#doctor-summary", Static).update(summary)
        self.notify(summary)


def run_tui(config: Config, gh: Gh) -> None:
    """Run the interactive app."""
    ControlCenterApp(config, gh).run()
