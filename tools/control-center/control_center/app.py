"""The Textual control center."""

from __future__ import annotations

import re
import secrets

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
    TextArea,
)

from . import catalog
from .apply import ApplyResult, apply_all
from .config import Config, load_config, save_config
from .doctor import Check, Report, run_doctor
from .files import EditableFile, FileError, editable_files, read_file, write_file
from .gh import Gh, GhError
from .openshare import (
    BUNDLE_DEV,
    BUNDLE_MASTER,
    OpenShareError,
    OpenShareSettings,
    bundle_target,
    describe_bundle,
    load_settings,
    save_settings,
    set_secret,
    write_starter,
)
from .sources import SourceError, resolve, validate

ENFORCEMENT = {"active", "disabled", "evaluate"}


def _split_list(text: str) -> list[str]:
    return [item.strip() for item in text.split(",") if item.strip()]

CSS = """
Screen { background: $surface; }
#banner { padding: 0 1; color: $text-muted; }
.section { padding: 1 1 0 1; }
DataTable { height: 1fr; }
.hint { color: $text-muted; padding: 0 1; }
.actions { height: auto; padding: 1 0; }
#doctor-summary { padding: 0 1; }
#repo-status { padding: 0 1; color: $text-muted; }
#prompt-box {
    width: 70%;
    height: auto;
    max-height: 80%;
    padding: 1 2;
    border: solid $primary;
    background: $panel;
}
#prompt-text { height: 10; }
#cfg-variable-overrides { height: 8; }
#files-table { height: 12; }
#file-editor { height: 1fr; }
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


class MultilinePrompt(ModalScreen[str | None]):
    """Ask for a multi-line value such as a PEM key."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, name: str, hint: str) -> None:
        super().__init__()
        self.name = name
        self.hint = hint

    def compose(self) -> ComposeResult:
        with Vertical(id="prompt-box"):
            yield Label(f"Set {self.name}")
            yield Static(self.hint, classes="hint")
            yield TextArea(id="prompt-text")
            with Horizontal(classes="actions"):
                yield Button("Set", variant="primary", id="ok")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            value = self.query_one(TextArea).text.strip()
            self.dismiss(value or None)
        else:
            self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class Confirm(ModalScreen[bool]):
    """Confirm a write before it leaves dry run."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, message: str, confirm_label: str = "Apply") -> None:
        super().__init__()
        self.message = message
        self.confirm_label = confirm_label

    def compose(self) -> ComposeResult:
        with Vertical(id="prompt-box"):
            yield Label("Confirm")
            yield Static(self.message)
            with Horizontal(classes="actions"):
                yield Button(self.confirm_label, variant="primary", id="ok")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "ok")

    def action_cancel(self) -> None:
        self.dismiss(False)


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
        self._settings_snapshot: dict[str, str] = {}
        self.files: list[EditableFile] = []
        self.current_file: EditableFile | None = None
        self.openshare: OpenShareSettings | None = None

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
                        yield Button("Fix selected", id="doctor-fix")
            with TabPane("Repo", id="repo"):
                with Vertical():
                    yield Static(id="repo-status", classes="section")
                    with Horizontal(classes="actions"):
                        yield Button("Seed / repair labels", id="run-labels")
                        yield Button("Apply Actions policy", id="run-policy")
                        yield Button("Apply ruleset", id="run-ruleset")
                        yield Button("Run Agent Bootstrap", id="run-bootstrap")
                    yield RichLog(id="repo-log", markup=False)
            with TabPane("OpenShare", id="openshare"):
                with VerticalScroll():
                    yield Static(id="os-status", classes="section")
                    yield Label("Worker URL")
                    yield Input(id="os-worker", placeholder="https://openshare.example.com")
                    yield Label("Scoped token (hidden; leave blank to keep)")
                    yield Input(id="os-token", password=True)
                    yield Label("Viewer login")
                    yield Input(id="os-login")
                    yield Label("Viewer password (hidden; leave blank to keep)")
                    yield Input(id="os-password", password=True)
                    yield Label("TTL hours")
                    yield Input(id="os-ttl", type="integer")
                    yield Label("Share mode (all or manual)")
                    yield Input(id="os-mode")
                    yield Label("Model label")
                    yield Input(id="os-model-label")
                    yield Label("Announce on stderr")
                    yield Switch(id="os-announce")
                    yield Label("Meta repo")
                    yield Input(id="os-meta-repo")
                    yield Label("Meta run")
                    yield Input(id="os-meta-run")
                    yield Label("Meta lane")
                    yield Input(id="os-meta-lane")
                    yield Label("Bundle target (blank = released master)")
                    yield Input(id="os-bundle")
                    with Horizontal(classes="actions"):
                        yield Button("Write starter config", id="os-starter")
                        yield Button("Save config", id="os-save", variant="primary")
                        yield Button("Save + set secret", id="os-save-secret")
                        yield Button("Apply bundle target", id="os-bundle-apply")
                        yield Button("Reload", id="os-refresh")
                    yield Static(id="os-help", classes="hint")
            with TabPane("Files", id="files"):
                with Vertical():
                    yield Static(
                        "Edit the public configuration files. Saving writes the local checkout; "
                        "commit and push to deploy them.",
                        classes="hint",
                    )
                    yield DataTable(id="files-table")
                    yield Static(id="file-title", classes="section")
                    yield TextArea(id="file-editor")
                    with Horizontal(classes="actions"):
                        yield Button("Open selected", id="file-open", variant="primary")
                        yield Button("Save file", id="file-save")
                        yield Button("Reload file", id="file-reload")
                        yield Button("Repair live labels", id="file-repair-labels")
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
                    yield Label("App private key file (PEM)")
                    yield Input(id="cfg-bot-private", placeholder="path/to/app.private-key.pem")
                    yield Label("Session artifact public key file (PEM)")
                    yield Input(id="cfg-artifact-pub", placeholder="path/to/public.pem")
                    yield Label("State key file (optional; otherwise prompt or generate)")
                    yield Input(id="cfg-state-key", placeholder="path/to/state.key")
                    yield Label("Actions policy name")
                    yield Input(id="cfg-policy-name", placeholder="Allow pull_request_target for agent PR triggers")
                    yield Label("Actions policy workflows (comma-separated)")
                    yield Input(id="cfg-policy-workflows")
                    yield Label("Actions policy allowed events (comma-separated)")
                    yield Input(id="cfg-policy-events")
                    yield Label("Actions policy enforcement (active, disabled, evaluate)")
                    yield Input(id="cfg-policy-enforcement")
                    yield Label("Ruleset name")
                    yield Input(id="cfg-ruleset-name", placeholder="Base branch protection")
                    yield Label("Ruleset branches (comma-separated)")
                    yield Input(id="cfg-ruleset-branches")
                    yield Label("Ruleset required status checks (comma-separated)")
                    yield Input(id="cfg-ruleset-checks")
                    yield Label("Ruleset required approvals (0 is required for bot merges)")
                    yield Input(id="cfg-ruleset-approvals", type="integer")
                    yield Label("Ruleset bypass role id (5 is Repository Admin)")
                    yield Input(id="cfg-ruleset-bypass", type="integer")
                    yield Label("Ruleset required status integration id (0 = any source; the App ID pins it)")
                    yield Input(id="cfg-ruleset-integration", type="integer")
                    yield Label("Ruleset enforcement (active, disabled, evaluate)")
                    yield Input(id="cfg-ruleset-enforcement")
                    yield Label("Variable overrides (one NAME=value per line; these are written on apply)")
                    yield TextArea(id="cfg-variable-overrides")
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
        self.refresh_files()
        self.refresh_openshare()
        self.refresh_settings()

    # Tables ---------------------------------------------------------------
    def _prepare(self, table_id: str, columns: list[str]) -> DataTable:
        table = self.query_one(f"#{table_id}", DataTable)
        if not table.columns:
            table.add_columns(*columns)
        if table.cursor_type != "row":
            table.cursor_type = "row"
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
            "r refreshes, ctrl+d runs the doctor, a applies (with a confirmation when not in dry run)."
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
            "Settings edits the config, including the policy, ruleset and variable overrides. "
            "Secrets are read from files or prompted; they are never written to the config. "
            "Apply preserves live variables unless a name is listed under variable overrides."
        )

    def _source_label(self, entry: catalog.Entry) -> str:
        if entry.source == "prompt":
            return "prompt"
        if entry.source == "generate":
            return self.config.paths.state_key or "generate on first set"
        if entry.source == "auto":
            return "explicit"
        if entry.source == "literal":
            return "config/default"
        mapping = {
            "OPENCODE_CONFIG_JSON": self.config.paths.custom_providers,
            "MAGIC_CONTEXT_CONFIG_JSON": self.config.paths.magic_context,
            "OPENSHARE_CONFIG_JSON": self.config.paths.openshare,
            "ACCOUNT_GH_TOKEN": self.config.paths.bot_token,
            "BOT_PRIVATE_KEY": self.config.paths.bot_private_key,
            "SESSION_ARTIFACT_PUBKEY": self.config.paths.artifact_pubkey,
            "SESSION_STATE_KEY": self.config.paths.state_key,
        }
        return mapping.get(entry.name) or entry.path

    def _settings_values(self) -> dict[str, str]:
        return {
            "repo": self.query_one("#cfg-repo", Input).value,
            "dry": "on" if self.query_one("#cfg-dry", Switch).value else "off",
            "custom": self.query_one("#cfg-custom", Input).value,
            "magic": self.query_one("#cfg-magic", Input).value,
            "openshare": self.query_one("#cfg-openshare", Input).value,
            "token": self.query_one("#cfg-token", Input).value,
            "bot_private": self.query_one("#cfg-bot-private", Input).value,
            "artifact_pub": self.query_one("#cfg-artifact-pub", Input).value,
            "state_key": self.query_one("#cfg-state-key", Input).value,
            "policy_name": self.query_one("#cfg-policy-name", Input).value,
            "policy_workflows": self.query_one("#cfg-policy-workflows", Input).value,
            "policy_events": self.query_one("#cfg-policy-events", Input).value,
            "policy_enforcement": self.query_one("#cfg-policy-enforcement", Input).value,
            "ruleset_name": self.query_one("#cfg-ruleset-name", Input).value,
            "ruleset_branches": self.query_one("#cfg-ruleset-branches", Input).value,
            "ruleset_checks": self.query_one("#cfg-ruleset-checks", Input).value,
            "ruleset_approvals": self.query_one("#cfg-ruleset-approvals", Input).value,
            "ruleset_bypass": self.query_one("#cfg-ruleset-bypass", Input).value,
            "ruleset_integration": self.query_one("#cfg-ruleset-integration", Input).value,
            "ruleset_enforcement": self.query_one("#cfg-ruleset-enforcement", Input).value,
            "overrides": self.query_one("#cfg-variable-overrides", TextArea).text,
        }

    def refresh_settings(self) -> None:
        self.query_one("#cfg-repo", Input).value = self.config.repo
        self.query_one("#cfg-dry", Switch).value = self.config.dry_run
        self.query_one("#cfg-custom", Input).value = self.config.paths.custom_providers
        self.query_one("#cfg-magic", Input).value = self.config.paths.magic_context
        self.query_one("#cfg-openshare", Input).value = self.config.paths.openshare
        self.query_one("#cfg-token", Input).value = self.config.paths.bot_token
        self.query_one("#cfg-bot-private", Input).value = self.config.paths.bot_private_key
        self.query_one("#cfg-artifact-pub", Input).value = self.config.paths.artifact_pubkey
        self.query_one("#cfg-state-key", Input).value = self.config.paths.state_key
        self.query_one("#cfg-policy-name", Input).value = self.config.policy.name
        self.query_one("#cfg-policy-workflows", Input).value = ", ".join(
            self.config.policy.workflows
        )
        self.query_one("#cfg-policy-events", Input).value = ", ".join(
            self.config.policy.allowed_events
        )
        self.query_one("#cfg-policy-enforcement", Input).value = self.config.policy.enforcement
        self.query_one("#cfg-ruleset-name", Input).value = self.config.ruleset.name
        self.query_one("#cfg-ruleset-branches", Input).value = ", ".join(
            self.config.ruleset.branches
        )
        self.query_one("#cfg-ruleset-checks", Input).value = ", ".join(
            self.config.ruleset.required_status_checks
        )
        self.query_one("#cfg-ruleset-approvals", Input).value = str(
            self.config.ruleset.required_approvals
        )
        self.query_one("#cfg-ruleset-bypass", Input).value = str(self.config.ruleset.bypass_role)
        self.query_one("#cfg-ruleset-integration", Input).value = str(
            self.config.ruleset.required_status_integration_id
        )
        self.query_one("#cfg-ruleset-enforcement", Input).value = self.config.ruleset.enforcement
        self.query_one("#cfg-variable-overrides", TextArea).text = "\n".join(
            f"{name}={value}" for name, value in self.config.variables.items()
        )
        self._settings_snapshot = self._settings_values()

    def _settings_dirty(self) -> bool:
        return self._settings_values() != self._settings_snapshot

    def _save_settings(self) -> None:
        values = self._settings_values()
        repo = values["repo"].strip()
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) or ".." in repo.split("/"):
            self.notify("repository must be owner/name", severity="error")
            return
        if not values["custom"].strip():
            self.notify("OpenCode config path cannot be empty", severity="error")
            return
        if not values["policy_name"].strip() or not values["ruleset_name"].strip():
            self.notify("policy and ruleset names cannot be empty", severity="error")
            return
        if values["policy_enforcement"] not in ENFORCEMENT:
            self.notify("policy enforcement must be active, disabled or evaluate", severity="error")
            return
        if values["ruleset_enforcement"] not in ENFORCEMENT:
            self.notify("ruleset enforcement must be active, disabled or evaluate", severity="error")
            return
        try:
            approvals = int(values["ruleset_approvals"] or "0")
            bypass = int(values["ruleset_bypass"] or "5")
            integration = int(values["ruleset_integration"] or "0")
        except ValueError:
            self.notify("approvals, bypass role and integration id must be integers", severity="error")
            return
        if approvals < 0 or bypass < 0 or integration < 0:
            self.notify("approvals, bypass role and integration id cannot be negative", severity="error")
            return
        workflows = _split_list(values["policy_workflows"])
        events = _split_list(values["policy_events"])
        branches = _split_list(values["ruleset_branches"])
        checks = _split_list(values["ruleset_checks"])
        if not workflows or not events or not branches or not checks:
            self.notify("policy and ruleset lists cannot be empty", severity="error")
            return
        if any(not item.endswith((".yml", ".yaml")) for item in workflows):
            self.notify("policy workflows must be .yml or .yaml paths", severity="error")
            return
        overrides: dict[str, str] = {}
        for line in values["overrides"].splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                self.notify(f"variable override must be NAME=value: {line}", severity="error")
                return
            name, value = line.split("=", 1)
            name = name.strip()
            entry = catalog.BY_NAME.get(name)
            if entry is None:
                overrides[name] = value.strip()
                continue
            if entry.kind != "variable":
                self.notify(f"{name} is a secret and is not stored in the config", severity="error")
                return
            try:
                validate(entry, value.strip(), repo_root=self.config.repo_root)
            except SourceError as exc:
                self.notify(str(exc), severity="error")
                return
            overrides[name] = value.strip()
        self.config.repo = repo
        self.config.dry_run = self.query_one("#cfg-dry", Switch).value
        self.config.paths.custom_providers = values["custom"].strip()
        self.config.paths.magic_context = values["magic"].strip()
        self.config.paths.openshare = values["openshare"].strip()
        self.config.paths.bot_token = values["token"].strip()
        self.config.paths.bot_private_key = values["bot_private"].strip()
        self.config.paths.artifact_pubkey = values["artifact_pub"].strip()
        self.config.paths.state_key = values["state_key"].strip()
        self.config.policy.name = values["policy_name"].strip()
        self.config.policy.workflows = workflows
        self.config.policy.allowed_events = events
        self.config.policy.enforcement = values["policy_enforcement"]
        self.config.ruleset.name = values["ruleset_name"].strip()
        self.config.ruleset.branches = branches
        self.config.ruleset.required_status_checks = checks
        self.config.ruleset.required_approvals = approvals
        self.config.ruleset.bypass_role = bypass
        self.config.ruleset.required_status_integration_id = integration
        self.config.ruleset.enforcement = values["ruleset_enforcement"]
        self.config.variables = overrides
        self.config.values.pop("BOT_APP_ID", None)
        try:
            path = save_config(self.config)
        except (OSError, UnicodeError, ValueError) as exc:
            self.notify(f"cannot save config: {exc}", severity="error")
            return
        self.gh.repo = self.config.repo
        self.gh.dry_run = self.config.dry_run
        self.notify(f"config saved to {path.name}")
        self.refresh_all()

    def _reload_settings(self) -> None:
        if self._settings_dirty():
            self.push_screen(
                Confirm("Reload discards unsaved Settings edits. Continue?", "Reload"),
                self._do_reload,
            )
            return
        self._do_reload(True)

    def _do_reload(self, ok: bool | None) -> None:
        if not ok:
            return
        try:
            self.config = load_config(self.config.repo_root, self.config.config_path)
        except Exception as exc:  # noqa: BLE001
            self.notify(f"cannot reload config: {exc}", severity="error")
            return
        self.gh.repo = self.config.repo
        self.gh.dry_run = self.config.dry_run
        self.refresh_all()
        self.notify("config reloaded")

    # Files -----------------------------------------------------------------
    def refresh_files(self) -> None:
        self.files = editable_files(self.config)
        table = self._prepare("files-table", ["File", "Kind", "State"])
        table.clear()
        for entry in self.files:
            path = self.config.repo_root / entry.path
            table.add_row(
                entry.path,
                entry.kind,
                "present" if path.exists() else "missing",
                key=entry.path,
            )

    def _find_file(self, path: str) -> EditableFile | None:
        return next((entry for entry in self.files if entry.path == path), None)

    def _load_file(self, path: str) -> None:
        entry = self._find_file(path)
        if entry is None:
            return
        try:
            text = read_file(entry, self.config)
        except FileError as exc:
            self.notify(str(exc), severity="error")
            return
        self.current_file = entry
        self.query_one("#file-title", Static).update(f"{entry.title}  ({entry.path})")
        self.query_one("#file-editor", TextArea).text = text
        self.query_one("#file-editor", TextArea).focus()

    def _save_current_file(self) -> None:
        if self.current_file is None:
            self.notify("open a file first", severity="warning")
            return
        entry = self.current_file
        try:
            path = write_file(entry, self.query_one("#file-editor", TextArea).text, self.config)
        except FileError as exc:
            self.notify(str(exc), severity="error")
            return
        self.notify(f"saved {path.name}")
        self.refresh_files()
        if entry.kind == "labels":
            self.notify("saved the palette; use Repair live labels to update GitHub")

    def _reload_current_file(self) -> None:
        if self.current_file is None:
            self.notify("open a file first", severity="warning")
            return
        self._load_file(self.current_file.path)

    def _repair_labels(self) -> None:
        from .apply import apply_labels

        try:
            result = apply_labels(self.config, self.gh, repair=True)
        except Exception as exc:  # noqa: BLE001 - never kill the TUI
            self.notify(f"label repair failed: {exc}", severity="error")
            return
        self._log_result(result)
        self.notify("label repair finished")

    # OpenShare -------------------------------------------------------------
    def refresh_openshare(self) -> None:
        try:
            settings = load_settings(self.config)
        except OpenShareError as exc:
            self.openshare = None
            self.query_one("#os-status", Static).update(f"OpenShare config error: {exc}")
            return
        self.openshare = settings
        self.query_one("#os-worker", Input).value = settings.worker_url
        self.query_one("#os-login", Input).value = settings.auth_login
        token = self.query_one("#os-token", Input)
        token.value = ""
        token.placeholder = (
            "set (leave blank to keep)" if settings.token and settings.token != "osk_scoped_token_here" else "required"
        )
        password = self.query_one("#os-password", Input)
        password.value = ""
        password.placeholder = (
            "set (leave blank to keep)"
            if settings.auth_password and settings.auth_password != "choose-a-viewer-password"
            else "required"
        )
        self.query_one("#os-ttl", Input).value = str(settings.ttl_hours)
        self.query_one("#os-mode", Input).value = settings.share_mode
        self.query_one("#os-model-label", Input).value = settings.model_label
        self.query_one("#os-announce", Switch).value = settings.announce_stderr
        self.query_one("#os-meta-repo", Input).value = settings.meta.get("repo", "")
        self.query_one("#os-meta-run", Input).value = settings.meta.get("run", "")
        self.query_one("#os-meta-lane", Input).value = settings.meta.get("lane", "")
        bundle = self.variable_values.get("OPENSHARE_BUNDLE_URL", "")
        self.query_one("#os-bundle", Input).value = bundle
        secret_state = "set" if "OPENSHARE_CONFIG_JSON" in self.secret_names else "missing"
        status = (
            f"Config file: {self.config.resolve_path(self.config.paths.openshare)}\n"
            f"Source: {'live file' if settings.exists else 'committed example (not saved yet)'}\n"
            f"Secret: {secret_state}    Bundle: {describe_bundle(bundle or None)}"
        )
        self.query_one("#os-status", Static).update(status)
        self.query_one("#os-help", Static).update(
            "OpenShare streams every session to a worker. The scoped token (osk_) reaches only "
            "its own shares; the viewer login and password gate every page. The committed "
            ".github/plugins/openshare.ci.EXAMPLE.json is the template; the filled config is "
            "gitignored and sealed into OPENSHARE_CONFIG_JSON. Bundle: blank uses the released "
            "master line; the official dev URL tracks the dev branch. Passive archives and "
            "snapshots are controlled by OPENSHARE_PASSIVE and OPENSHARE_SNAPSHOT in Variables."
        )

    def _openshare_settings(self) -> OpenShareSettings:
        current = self.openshare or OpenShareSettings()
        try:
            ttl = int(self.query_one("#os-ttl", Input).value or "2160")
        except ValueError as exc:
            raise OpenShareError("ttlHours must be an integer") from exc
        token = self.query_one("#os-token", Input).value.strip() or current.token
        password = self.query_one("#os-password", Input).value.strip() or current.auth_password
        return OpenShareSettings(
            worker_url=self.query_one("#os-worker", Input).value.strip(),
            token=token,
            auth_login=self.query_one("#os-login", Input).value.strip() or current.auth_login,
            auth_password=password,
            ttl_hours=ttl,
            share_mode=self.query_one("#os-mode", Input).value.strip() or "all",
            model_label=self.query_one("#os-model-label", Input).value.strip() or "$Provider/$Model",
            announce_stderr=self.query_one("#os-announce", Switch).value,
            meta={
                "repo": self.query_one("#os-meta-repo", Input).value.strip(),
                "run": self.query_one("#os-meta-run", Input).value.strip(),
                "lane": self.query_one("#os-meta-lane", Input).value.strip(),
            },
            raw=current.raw,
            exists=current.exists,
        )

    def _save_openshare(self, with_secret: bool) -> None:
        try:
            settings = self._openshare_settings()
            path, minified = save_settings(self.config, settings)
        except (OpenShareError, ValueError) as exc:
            self.notify(str(exc), severity="error")
            return
        self.notify(f"saved {path.name}")
        self.refresh_openshare()
        if not with_secret:
            return
        if not self.gh.dry_run:
            self.push_screen(
                Confirm(
                    f"Set OPENSHARE_CONFIG_JSON on {self.config.repo} from the saved config?",
                    "Set secret",
                ),
                lambda ok: self._set_openshare_secret(minified) if ok else None,
            )
            return
        self._set_openshare_secret(minified)

    def _set_openshare_secret(self, minified: str) -> None:
        try:
            action = set_secret(self.gh, minified)
        except GhError as exc:
            self.notify(str(exc), severity="error")
            return
        self._log_result(ApplyResult(actions=[action]))
        self.notify("OPENSHARE_CONFIG_JSON set")
        self.refresh_secrets()

    def _starter_openshare(self) -> None:
        path = self.config.resolve_path(self.config.paths.openshare)
        if path.exists():
            self.push_screen(
                Confirm(f"Overwrite {path.name} with the example?", "Overwrite"),
                lambda ok: self._write_starter() if ok else None,
            )
            return
        self._write_starter()

    def _write_starter(self) -> None:
        try:
            path = write_starter(self.config)
        except OpenShareError as exc:
            self.notify(str(exc), severity="error")
            return
        self.notify(f"wrote starter config {path.name}")
        self.refresh_openshare()

    def _apply_bundle(self) -> None:
        value = self.query_one("#os-bundle", Input).value.strip()
        mode = (
            "master"
            if not value or value == BUNDLE_MASTER
            else "dev"
            if value == BUNDLE_DEV
            else "custom"
        )

        def run(ok: bool | None = None) -> None:
            if ok is False:
                return
            try:
                action = bundle_target(self.gh, mode, value)
            except (OpenShareError, GhError) as exc:
                self.notify(str(exc), severity="error")
                return
            if action is not None:
                self._log_result(ApplyResult(actions=[action]))
            self.refresh_variables()
            self.refresh_openshare()
            self.notify("bundle target updated" if action else "bundle target already at the released default")

        if self.gh.dry_run:
            run(True)
        else:
            self.push_screen(Confirm(f"Apply the OpenShare bundle target to {self.config.repo}?"), run)

    def _fix_doctor(self) -> None:
        if self.report is None:
            self.notify("run the doctor first", severity="warning")
            return
        key = self._selected_key("doctor-table")
        if not key:
            self.notify("select a doctor row", severity="warning")
            return
        try:
            index = int(key.split(":", 1)[0])
            check = self.report.checks[index]
        except (ValueError, IndexError):
            self.notify("select a doctor row", severity="warning")
            return
        if not check.action:
            self.notify(f"{check.name}: no automated fix", severity="warning")
            return

        def run(ok: bool | None = None) -> None:
            if ok is False:
                return
            self._run_doctor_fix(check.action)

        if self.gh.dry_run:
            run(True)
        else:
            self.push_screen(Confirm(f"Apply the {check.action} fix for {check.name}?"), run)

    def _run_doctor_fix(self, action: str) -> None:
        from .apply import apply_labels, apply_policy, apply_ruleset

        try:
            if action == "policy":
                result = apply_policy(self.config, self.gh)
            elif action == "ruleset":
                result = apply_ruleset(self.config, self.gh)
            elif action == "labels":
                result = apply_labels(self.config, self.gh, repair=True)
            else:
                self.notify(f"unknown fix {action}", severity="warning")
                return
        except Exception as exc:  # noqa: BLE001 - never kill the TUI
            self.notify(f"{action} fix failed: {exc}", severity="error")
            return
        self._log_result(result)
        self.action_doctor()

    # Events ---------------------------------------------------------------
    def _selected_key(self, table_id: str) -> str:
        table = self.query_one(f"#{table_id}", DataTable)
        if table.cursor_coordinate is None:
            return ""
        try:
            key = table.coordinate_to_cell_key(table.cursor_coordinate).row_key
        except Exception:  # noqa: BLE001 - an empty table has no key
            return ""
        return str(key.value or "")

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id == "secrets-table":
            self._prompt_secret(str(event.row_key.value or ""))
        elif event.data_table.id == "variables-table":
            self._edit_variable(str(event.row_key.value or ""))
        elif event.data_table.id == "files-table":
            self._load_file(str(event.row_key.value or ""))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button = event.button.id
        if button == "secret-source":
            self._set_secret(self._selected_key("secrets-table"))
        elif button == "secret-prompt":
            self._prompt_secret(self._selected_key("secrets-table"))
        elif button == "variable-edit":
            self._edit_variable(self._selected_key("variables-table"))
        elif button == "variable-reset":
            self._reset_variable(self._selected_key("variables-table"))
        elif button == "doctor-run" or button == "secret-doctor":
            self.action_doctor()
        elif button == "doctor-fix":
            self._fix_doctor()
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
            self.notify("a new state key is staged; apply the secret deliberately")
        elif button == "file-open":
            self._load_file(self._selected_key("files-table"))
        elif button == "file-save":
            self._save_current_file()
        elif button == "file-reload":
            self._reload_current_file()
        elif button == "file-repair-labels":
            self._repair_labels()
        elif button == "os-starter":
            self._starter_openshare()
        elif button == "os-save":
            self._save_openshare(False)
        elif button == "os-save-secret":
            self._save_openshare(True)
        elif button == "os-bundle-apply":
            self._apply_bundle()
        elif button == "os-refresh":
            self.refresh_openshare()
            self.notify("OpenShare config reloaded")

    def action_refresh(self) -> None:
        self.refresh_all()
        self.notify("refreshed")

    def action_doctor(self) -> None:
        self.run_doctor_worker()

    def action_apply(self) -> None:
        if self.gh.dry_run:
            self._apply_now()
            return
        self.push_screen(
            Confirm(
                f"Write the setup to {self.config.repo}? Secrets, variables, labels, "
                "the policy and the ruleset are applied. Existing live variables are preserved.",
            ),
            self._confirm_apply,
        )

    def _confirm_apply(self, ok: bool | None) -> None:
        if ok:
            self._apply_now()

    def _apply_now(self) -> None:
        try:
            result = apply_all(self.config, self.gh, prompt_values=self.prompt_values)
        except Exception as exc:  # noqa: BLE001 - never kill the TUI
            self.notify(f"apply failed: {exc}", severity="error")
            return
        self._log_result(result)
        self.refresh_all()

    def _set_secret(self, name: str) -> None:
        entry = catalog.BY_NAME.get(name)
        if not entry or entry.kind != "secret":
            return
        if entry.source == "prompt":
            self._prompt_secret(name)
            return
        existing = name in self.secret_names
        try:
            resolved = resolve(
                entry,
                self.config,
                prompt_value=self.prompt_values.get(name),
                gh=self.gh,
                allow_generate=not existing,
            )
        except SourceError as exc:
            self.notify(str(exc), severity="error")
            return
        if not resolved.value:
            if existing:
                self.notify(
                    f"{name} is already set; use Generate state key to rotate it",
                    severity="warning",
                )
            else:
                self.notify("empty source; nothing written", severity="warning")
            return
        try:
            action = self.gh.secret_set(name, resolved.value)
        except GhError as exc:
            self.notify(str(exc), severity="error")
            return
        action.detail = resolved.source
        self._log_result(ApplyResult(actions=[action]))
        self.refresh_secrets()

    def _prompt_secret(self, name: str) -> None:
        entry = catalog.BY_NAME.get(name)
        if not entry or entry.kind != "secret":
            return
        hint = entry.description
        if entry.source.startswith("file-"):
            hint += "\nThis sets the secret directly; Apply re-reads the file when it exists."

        def done(value: str | None) -> None:
            if value is None:
                return
            try:
                validate(entry, value, repo_root=self.config.repo_root)
            except SourceError as exc:
                self.notify(str(exc), severity="error")
                return
            self.prompt_values[name] = value
            try:
                action = self.gh.secret_set(name, value)
            except GhError as exc:
                self.notify(str(exc), severity="error")
                return
            self._log_result(ApplyResult(actions=[action]))
            self.notify(f"{name} staged" + (" (dry run)" if self.gh.dry_run else ""))
            self.refresh_secrets()

        if entry.validator in {"private-key", "public-key"}:
            self.push_screen(MultilinePrompt(name, hint), done)
        else:
            self.push_screen(SecretPrompt(name, hint), done)

    def _edit_variable(self, name: str) -> None:
        entry = catalog.BY_NAME.get(name)
        if not entry or entry.kind != "variable":
            return

        def done(value: str | None) -> None:
            if value is None:
                return
            if not value.strip():
                self._reset_variable(name)
                return
            try:
                validate(entry, value, repo_root=self.config.repo_root)
            except SourceError as exc:
                self.notify(str(exc), severity="error")
                return
            try:
                action = self.gh.variable_set(name, value)
            except GhError as exc:
                self.notify(str(exc), severity="error")
                return
            self._log_result(ApplyResult(actions=[action]))
            self.refresh_variables()

        self.push_screen(VariableEdit(name, self.variable_values.get(name, entry.default)), done)

    def _reset_variable(self, name: str) -> None:
        entry = catalog.BY_NAME.get(name)
        if not entry or entry.kind != "variable":
            return
        if entry.default:
            try:
                validate(entry, entry.default, repo_root=self.config.repo_root)
                action = self.gh.variable_set(name, entry.default)
            except (SourceError, GhError) as exc:
                self.notify(str(exc), severity="error")
                return
            self._log_result(ApplyResult(actions=[action]))
            self.refresh_variables()
            return
        if name not in self.variable_values:
            self.notify(f"{name} is already absent", severity="warning")
            return

        def done(ok: bool | None) -> None:
            if not ok:
                return
            try:
                action = self.gh.variable_delete(name)
            except GhError as exc:
                self.notify(str(exc), severity="error")
                return
            self._log_result(ApplyResult(actions=[action]))
            self.refresh_variables()

        if self.gh.dry_run:
            done(True)
        else:
            self.push_screen(Confirm(f"Delete the variable {name}?", "Delete"), done)

    def _run_repo(self, what: str) -> None:
        if self.gh.dry_run:
            self._run_repo_now(what)
            return
        labels = {
            "labels": "Seed missing labels and repair drift",
            "policy": "Replace the Actions policy",
            "ruleset": "Update the branch ruleset",
            "bootstrap": "Dispatch Agent Bootstrap",
        }
        self.push_screen(
            Confirm(f"{labels.get(what, what)} on {self.config.repo}?"),
            lambda ok: self._run_repo_now(what) if ok else None,
        )

    def _run_repo_now(self, what: str) -> None:
        from .apply import apply_bootstrap, apply_labels, apply_policy, apply_ruleset

        try:
            if what == "labels":
                result = apply_labels(self.config, self.gh, repair=True)
            elif what == "policy":
                result = apply_policy(self.config, self.gh)
            elif what == "ruleset":
                result = apply_ruleset(self.config, self.gh)
            else:
                result = apply_bootstrap(self.config, self.gh)
        except Exception as exc:  # noqa: BLE001 - never kill the TUI
            self.notify(f"{what} failed: {exc}", severity="error")
            return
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
        try:
            report = run_doctor(self.config, self.gh)
        except Exception as exc:  # noqa: BLE001 - never kill the TUI
            self.call_from_thread(self.notify, f"doctor failed: {exc}", severity="error")
            return
        self.call_from_thread(self._show_doctor, report)

    def _show_doctor(self, report: Report) -> None:
        self.report = report
        table = self._prepare("doctor-table", ["Check", "Status", "Detail", "Fix"])
        table.clear()
        for index, check in enumerate(report.checks):
            table.add_row(
                check.name, check.status, check.detail, check.fix, key=f"{index}:{check.name}"
            )
        summary = f"{report.ok} ok, {report.warn} warn, {report.fail} fail"
        self.query_one("#doctor-summary", Static).update(summary)
        self.notify(summary)


def run_tui(config: Config, gh: Gh) -> None:
    """Run the interactive app."""
    ControlCenterApp(config, gh).run()
