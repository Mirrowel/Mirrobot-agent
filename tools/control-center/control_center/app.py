"""The Textual control center.

Operate mode: one screen per surface, a status page that leads to the fix, and
a diff before every save or apply. Secrets are never rendered; the OpenCode and
OpenShare editors show masked values only.
"""

from __future__ import annotations

import json
import re
import secrets
from dataclasses import dataclass, field
from typing import Callable

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Center, Horizontal, HorizontalGroup, Vertical, VerticalGroup, VerticalScroll
from textual.screen import ModalScreen
from textual.theme import Theme
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    LoadingIndicator,
    RichLog,
    Select,
    Static,
    Switch,
    TabbedContent,
    TabPane,
    TextArea,
)

from . import catalog, files, opencode, openshare
from .apply import (
    plan_all,
    plan_bootstrap,
    plan_labels,
    plan_policy,
    plan_ruleset,
    plan_secret_delete,
    plan_secrets,
    plan_variable_delete,
    plan_variable_set,
    plan_variables,
    single,
)
from .config import PATH_KEYS, Config, ConfigError, load_config, render_profile, render_saved, save_config, save_profile
from .diff import ApplyResult, Change, Plan, colored, unified
from .doctor import Check, Report, run_doctor
from .files import EditableFile, FileError, editable_files, read_file, validate_file, write_file
from .gh import Gh, GhError
from .sources import SourceError, minify_json, resolve, validate

THEME = Theme(
    name="mirrobot",
    primary="#e0a458",
    secondary="#7aa2f7",
    accent="#9ece6a",
    foreground="#c9cdd6",
    background="#11141b",
    surface="#161a23",
    panel="#1c212c",
    success="#9ece6a",
    warning="#e0af68",
    error="#f7768e",
    dark=True,
)

ENFORCEMENT = {"active", "disabled", "evaluate"}
OPENCODE_SECRET = "OPENCODE_CONFIG_JSON"
MAGIC_SECRET = "MAGIC_CONTEXT_CONFIG_JSON"
OPENSHARE_SECRET = "OPENSHARE_CONFIG_JSON"

CSS = """
Screen { background: $background; }
Header { background: $panel; }
Footer { background: $panel; }
* { scrollbar-size-vertical: 1; scrollbar-size-horizontal: 1; }
.banner { padding: 0 1; height: auto; }
.hint { color: $text-muted; padding: 0 1; height: auto; }
.actions { height: auto; padding: 1 0; }
.card > Label { color: $text-muted; }
.cards { height: auto; }
.cards > Card { width: 1fr; }
.card DataTable { height: 6; }
TextArea { height: 6; }
#oc-permission { height: 14; }
#mc-text { height: 10; }
#repo-file-editor { height: 14; }
#cfg-variable-overrides { height: 8; }
DataTable { height: 1fr; }
#diff-box { width: 94%; height: 92%; border: solid $primary; background: $panel; padding: 1 1; }
#diff-title { color: $primary; text-style: bold; padding: 0 0 0 0; }
#diff-log { height: 1fr; border: none; }
#modal-box { width: 72%; max-height: 85%; height: auto; padding: 1 2; border: solid $primary; background: $panel; }
#modal-box TextArea { height: 10; }
#modal-error { color: $error; height: auto; }
#working-box { width: 44%; height: auto; padding: 1 2; border: solid $primary; background: $panel; }
Select { width: 100%; }
.toolbar { height: auto; padding: 0 0 1 0; background: $surface; }
.toolbar .actions { padding: 1 0 0 0; }
"""

TABS = [
    ("1", "dashboard", "Status"),
    ("2", "secrets", "Secrets"),
    ("3", "variables", "Variables"),
    ("4", "opencode", "OpenCode"),
    ("5", "openshare", "OpenShare"),
    ("6", "repo", "Repo"),
    ("7", "settings", "Settings"),
]


def _split_list(text: str) -> list[str]:
    return [item.strip() for item in text.split(",") if item.strip()]


def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


class Card(VerticalGroup):
    """A bordered section with a title: the one grouping device of the UI."""

    DEFAULT_CSS = """
    Card { border: solid $panel-lighten-2; border-title-align: left; border-title-color: $text;
           border-title-style: none; padding: 0 1; height: auto; margin: 0 0 1 0; }
    """

    def __init__(self, title: str, *children, **kwargs) -> None:
        super().__init__(*children, **kwargs)
        self.border_title = title


@dataclass
class Live:
    """The live GitHub state one refresh fetched."""

    secrets: dict[str, str] = field(default_factory=dict)
    variables: dict[str, str] = field(default_factory=dict)
    labels: list[dict] = field(default_factory=list)
    report: Report | None = None
    error: str = ""


# --- Modals -----------------------------------------------------------------
class Confirm(ModalScreen[bool]):
    """A yes/no question for actions that are not a save or an apply."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, message: str, confirm_label: str = "Continue") -> None:
        super().__init__()
        self.message = message
        self.confirm_label = confirm_label

    def compose(self) -> ComposeResult:
        with Vertical(id="modal-box"):
            yield Static(self.message)
            with Horizontal(classes="actions"):
                yield Button(self.confirm_label, variant="primary", id="ok")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "ok")

    def action_cancel(self) -> None:
        self.dismiss(False)


class DiffScreen(ModalScreen[bool]):
    """Show exactly what a save or apply changes before it happens."""

    BINDINGS = [("escape", "cancel", "Cancel"), ("y", "apply", "Apply")]

    def __init__(self, title: str, summary: str, lines: list[str], apply_label: str) -> None:
        super().__init__()
        self.title_text = title
        self.summary = summary
        self.lines = lines
        self.apply_label = apply_label

    def compose(self) -> ComposeResult:
        with Vertical(id="diff-box"):
            yield Label(self.title_text, id="diff-title")
            yield Static(self.summary, classes="hint")
            yield RichLog(id="diff-log", markup=False, highlight=False, wrap=True)
            with Horizontal(classes="actions"):
                yield Button(self.apply_label, variant="primary", id="ok")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        log = self.query_one("#diff-log", RichLog)
        for line in colored(self.lines or ["No changes."]):
            log.write(line)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "ok")

    def action_cancel(self) -> None:
        self.dismiss(False)

    def action_apply(self) -> None:
        self.dismiss(True)


class PromptScreen(ModalScreen[str | None]):
    """Ask for one value: a secret, a token, or a long variable value."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(
        self,
        title: str,
        hint: str,
        *,
        password: bool = False,
        multiline: bool = False,
        value: str = "",
        validator: Callable[[str], list[str]] | None = None,
    ) -> None:
        super().__init__()
        self.title_text = title
        self.hint = hint
        self.password = password
        self.multiline = multiline
        self.initial = value
        self.validator = validator

    def compose(self) -> ComposeResult:
        with Vertical(id="modal-box"):
            yield Label(self.title_text)
            yield Static(self.hint, classes="hint")
            if self.multiline:
                yield TextArea(self.initial, id="value")
            else:
                yield Input(self.initial, password=self.password, id="value")
            yield Static("", id="modal-error")
            with Horizontal(classes="actions"):
                yield Button("Save", variant="primary", id="ok")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.query_one("#value").focus()

    def _read(self) -> str:
        widget = self.query_one("#value")
        return widget.text if isinstance(widget, TextArea) else widget.value

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        value = self._read().strip()
        if self.validator:
            try:
                self.validator(value)
            except (SourceError, FileError, ValueError) as exc:
                self.query_one("#modal-error", Static).update(str(exc))
                return
        self.dismiss(value or None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ProviderScreen(ModalScreen[tuple[str, str, str, list[str]] | None]):
    """Add a provider: id, base URL, API key and model ids."""

    BINDINGS = [("escape", "cancel", "Cancel")]

    def compose(self) -> ComposeResult:
        with Vertical(id="modal-box"):
            yield Label("Add provider")
            yield Static("The API key is written into the config file and never displayed.", classes="hint")
            yield Label("Provider id (used in provider/model)")
            yield Input(placeholder="my-provider", id="pid")
            yield Label("Base URL (optional for built-in providers)")
            yield Input(placeholder="https://api.example.com/v1", id="base")
            yield Label("API key (hidden)")
            yield Input(password=True, id="key")
            yield Label("Models (comma-separated ids)")
            yield Input(placeholder="model-a, model-b", id="models")
            yield Static("", id="modal-error")
            with Horizontal(classes="actions"):
                yield Button("Add", variant="primary", id="ok")
                yield Button("Cancel", id="cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "cancel":
            self.dismiss(None)
            return
        pid = self.query_one("#pid", Input).value.strip()
        if not pid or "/" in pid:
            self.query_one("#modal-error", Static).update("provider id is required and cannot contain '/'")
            return
        self.dismiss(
            (
                pid,
                self.query_one("#base", Input).value.strip(),
                self.query_one("#key", Input).value.strip(),
                _split_list(self.query_one("#models", Input).value),
            )
        )

    def action_cancel(self) -> None:
        self.dismiss(None)


class Working(ModalScreen[None]):
    """Shown while gh calls run so the UI never looks frozen."""

    def __init__(self, message: str) -> None:
        super().__init__()
        self.message = message

    def compose(self) -> ComposeResult:
        with Center():
            with Vertical(id="working-box"):
                yield LoadingIndicator()
                yield Label(self.message)


class HelpScreen(ModalScreen[None]):
    """Keys and where the docs live."""

    BINDINGS = [("escape", "close", "Close")]

    def compose(self) -> ComposeResult:
        with Vertical(id="modal-box"):
            yield Label("Keys")
            yield Static(
                "1-7  switch screens          r  refresh live state\n"
                "a    review the full setup   ctrl+d  run the doctor\n"
                "?    this help               q  quit\n"
                "enter opens the selected row; every save or apply shows a diff first (y applies, esc cancels).",
                classes="hint",
            )
            yield Label("Docs")
            yield Static(
                "docs/getting-started.md  setup in order\n"
                "docs/configuration.md    every secret and variable\n"
                "docs/security.md         the trust model\n"
                "docs/customization.md    labels, prompts, packs\n"
                "tools/control-center/README.md  this tool",
                classes="hint",
            )
            with Horizontal(classes="actions"):
                yield Button("Close", variant="primary", id="close")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)

    def action_close(self) -> None:
        self.dismiss(None)


# --- App --------------------------------------------------------------------
class ControlCenterApp(App[None]):
    """Operate the repository setup from one place."""

    TITLE = "Mirrobot Control Center"
    CSS = CSS
    BINDINGS = [
        Binding("r", "refresh", "Refresh"),
        Binding("a", "apply_all", "Apply all"),
        Binding("ctrl+d", "doctor", "Doctor"),
        Binding("question_mark", "help", "Help"),
        Binding("q", "quit", "Quit"),
        *(Binding(key, f"tab('{tab_id}')", name, show=False) for key, tab_id, name in TABS),
    ]

    def __init__(self, config: Config, gh: Gh) -> None:
        super().__init__()
        self.register_theme(THEME)
        self.theme = "mirrobot"
        self.config = config
        self.gh = gh
        self.live = Live()
        self.prompt_values: dict[str, str] = {}
        self.oc: opencode.OpenCodeConfig | None = None
        self.os: openshare.OpenShareSettings | None = None
        self.file_entries = editable_files(config)
        self.current_file: EditableFile | None = None
        self._snapshots: dict[str, str] = {}
        self._oc_masked: str = ""
        self._os_masked: str = ""
        self._mc_text: str = ""
        self._last: str = ""
        self.show_ok = False
        self._doctor_rows: list[Check] = []

    # Layout ----------------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent(initial="dashboard"):
            with TabPane("Status", id="dashboard"):
                with Vertical():
                    yield Static(id="summary", classes="banner")
                    with Horizontal(classes="actions"):
                        yield Button("Run doctor", id="doctor-run", variant="primary")
                        yield Button("Review full setup", id="preview-all", variant="success")
                        yield Button("Fix selected", id="doctor-fix")
                        yield Button("Show passing", id="doctor-show-ok")
                    yield DataTable(id="doctor-table")
                    yield Static(id="dashboard-hint", classes="hint")
            with TabPane("Secrets", id="secrets"):
                with Vertical():
                    yield Static(
                        "Values come from files or prompts and are never displayed. A plain apply preserves secrets that are already set.",
                        classes="hint",
                    )
                    yield DataTable(id="secrets-table")
                    yield Static(id="secret-detail", classes="hint")
                    with Horizontal(classes="actions"):
                        yield Button("Set from source", id="secret-source", variant="primary")
                        yield Button("Set from prompt", id="secret-prompt")
                        yield Button("Delete", id="secret-delete", variant="error")
            with TabPane("Variables", id="variables"):
                with Vertical():
                    yield Static(
                        "Public values. Apply preserves a live value unless the name is listed under variable overrides in Settings.",
                        classes="hint",
                    )
                    yield DataTable(id="variables-table")
                    yield Static(id="variable-detail", classes="hint")
                    with Horizontal(classes="actions"):
                        yield Button("Edit", id="variable-edit", variant="primary")
                        yield Button("Reset to default", id="variable-reset")
                        yield Button("Delete", id="variable-delete", variant="error")
            with TabPane("OpenCode", id="opencode"):
                with Vertical():
                    with Horizontal(classes="toolbar"):
                        yield Static("OPENCODE_CONFIG_JSON comes from this file. Keys stay hidden.", classes="hint")
                    with Horizontal(classes="actions"):
                        yield Button("Save config", id="oc-save", variant="primary")
                        yield Button("Save + set secrets", id="oc-save-secret", variant="success")
                        yield Button("Reload", id="oc-reload")
                    with VerticalScroll():
                        yield Static(id="oc-status", classes="banner")
                        with Card("Config file"):
                            yield Static(id="oc-file-hint", classes="hint")
                            yield Button("Create from the permissions example", id="oc-create", variant="primary")
                        with Card("Models"):
                            yield Label("Main model (provider/model)")
                            yield Input(id="oc-model", placeholder="provider/model")
                            yield Label("Small model (provider/model)")
                            yield Input(id="oc-small", placeholder="provider/model")
                        with Card("Plugins (one per line)"):
                            yield TextArea(id="oc-plugins")
                        with Card("Instructions (one per line)"):
                            yield TextArea(id="oc-instructions")
                        with Card("Providers"):
                            yield DataTable(id="oc-providers")
                            yield Label("API key for the selected provider (hidden; blank keeps it)")
                            yield Input(id="oc-key", password=True)
                            with Horizontal(classes="actions"):
                                yield Button("Set API key", id="oc-key-set")
                                yield Button("Add provider", id="oc-provider-add")
                        with Card("Permission profile"):
                            yield TextArea(id="oc-permission")
                            yield Static(id="oc-drift", classes="hint")
                            with Horizontal(classes="actions"):
                                yield Button("Use example permissions", id="oc-perm-example")
                                yield Button("Add missing example rules", id="oc-perm-merge")
                                yield Button("Check against the example", id="oc-perm-check")
                        with Card("Magic Context"):
                            yield Static(id="mc-status", classes="hint")
                            yield TextArea(id="mc-text")
                            with Horizontal(classes="actions"):
                                yield Button("Create from the example", id="mc-create")
            with TabPane("OpenShare", id="openshare"):
                with Vertical():
                    with Horizontal(classes="actions"):
                        yield Button("Create from the example", id="os-starter")
                        yield Button("Save config", id="os-save", variant="primary")
                        yield Button("Save + set secret", id="os-save-secret", variant="success")
                        yield Button("Disable live sharing", id="os-disable", variant="error")
                        yield Button("Reload", id="os-refresh")
                    with VerticalScroll():
                        yield Static(id="os-status", classes="banner")
                        with Card("Worker"):
                            yield Label("Worker URL")
                            yield Input(id="os-worker", placeholder="https://openshare.example.com")
                            with Horizontal(classes="actions"):
                                yield Button("Test connection", id="os-test")
                            yield Static(id="os-health", classes="hint")
                        with Card("Credentials"):
                            yield Label("Scoped token (hidden; blank keeps it)")
                            yield Input(id="os-token", password=True)
                            yield Label("Viewer login")
                            yield Input(id="os-login")
                            yield Label("Viewer password (hidden; blank keeps it)")
                            yield Input(id="os-password", password=True)
                            with Horizontal(classes="actions"):
                                yield Button("Mint a scoped token", id="os-mint")
                        with Card("Sharing"):
                            yield Label("TTL hours")
                            yield Input(id="os-ttl", type="integer")
                            yield Label("Share mode")
                            yield Select(
                                [("all: every session shares", "all"), ("manual: only designated sessions", "manual")],
                                value="all",
                                allow_blank=False,
                                id="os-mode",
                            )
                            yield Label("Model label")
                            yield Input(id="os-model-label")
                            yield Label("Announce on stderr")
                            yield Switch(id="os-announce")
                        with Card("Labels sent to the worker"):
                            yield Label("Repository")
                            yield Input(id="os-meta-repo")
                            yield Label("Run")
                            yield Input(id="os-meta-run")
                            yield Label("Lane")
                            yield Input(id="os-meta-lane")
                        with Card("Plugin bundle"):
                            yield Select(
                                [
                                    ("Released master (default)", "master"),
                                    ("Official dev branch", "dev"),
                                    ("Custom URL", "custom"),
                                ],
                                value="master",
                                allow_blank=False,
                                id="os-bundle",
                            )
                            yield Input(id="os-bundle-custom", placeholder="https://.../openshare.js")
                            with Horizontal(classes="actions"):
                                yield Button("Apply bundle target", id="os-bundle-apply")
            with TabPane("Repo", id="repo"):
                with VerticalScroll():
                    with HorizontalGroup(classes="cards"):
                        with Card("Labels"):
                            yield Static(id="repo-labels", classes="hint")
                            yield Button("Seed / repair", id="run-labels")
                        with Card("Actions policy"):
                            yield Static(id="repo-policy", classes="hint")
                            yield Button("Apply", id="run-policy")
                        with Card("Ruleset"):
                            yield Static(id="repo-ruleset", classes="hint")
                            yield Button("Apply", id="run-ruleset")
                        with Card("Bootstrap"):
                            yield Static("Seeds the default variables and labels; never overwrites.", classes="hint")
                            yield Button("Dispatch", id="run-bootstrap")
                    with Card("Repository settings files"):
                        yield Static(
                            "Saving shows a diff and writes this checkout; commit and push to deploy. Prompts, workflows and scripts are edited in an IDE.",
                            classes="hint",
                        )
                        yield Select(
                            [(entry.title, entry.path) for entry in self.file_entries],
                            value=self.file_entries[0].path,
                            allow_blank=False,
                            id="repo-file",
                        )
                        yield TextArea(id="repo-file-editor")
                        yield Static(id="repo-file-error", classes="hint")
                        with Horizontal(classes="actions"):
                            yield Button("Save file", id="file-save", variant="primary")
                            yield Button("Reload file", id="file-reload")
            with TabPane("Settings", id="settings"):
                with Vertical():
                    with Horizontal(classes="actions"):
                        yield Button("Save settings", id="save-settings", variant="primary")
                        yield Button("Reload", id="cfg-reload")
                        yield Button("Generate state key", id="cfg-gen-state")
                        yield Button("Save as profile for this repository", id="cfg-profile-save")
                    with VerticalScroll():
                        yield Static("The control center's own config: control-center.toml. Paths and public values only.", classes="hint")
                        with Card("Repository"):
                            yield Label("Repository (owner/name)")
                            yield Input(id="cfg-repo", placeholder="owner/repo")
                            yield Static(id="cfg-profile", classes="hint")
                            yield Label("Dry run (on: every apply is a preview)")
                            yield Switch(value=True, id="cfg-dry")
                            yield Label("Also re-set existing secrets from their files on apply")
                            yield Switch(value=False, id="cfg-reset")
                        with Card("File paths"):
                            for key, label in (
                                ("custom", "OpenCode config"),
                                ("magic", "Magic Context config"),
                                ("openshare", "OpenShare config"),
                                ("token", "Bot token file"),
                                ("bot_private", "App private key (PEM)"),
                                ("artifact_pub", "Artifact public key (PEM)"),
                                ("state_key", "State key file"),
                            ):
                                yield Label(label)
                                yield Input(id=f"cfg-{key}")
                        with Card("Actions policy"):
                            yield Label("Name")
                            yield Input(id="cfg-policy-name")
                            yield Label("Workflows (comma-separated)")
                            yield Input(id="cfg-policy-workflows")
                            yield Label("Allowed events (comma-separated)")
                            yield Input(id="cfg-policy-events")
                            yield Label("Enforcement (active, disabled, evaluate)")
                            yield Input(id="cfg-policy-enforcement")
                        with Card("Ruleset"):
                            yield Label("Name")
                            yield Input(id="cfg-ruleset-name")
                            yield Label("Branches (comma-separated)")
                            yield Input(id="cfg-ruleset-branches")
                            yield Label("Required status checks (comma-separated)")
                            yield Input(id="cfg-ruleset-checks")
                            yield Label("Required approvals (0 lets the bot merge)")
                            yield Input(id="cfg-ruleset-approvals", type="integer")
                            yield Label("Bypass role id (5 is Repository Admin)")
                            yield Input(id="cfg-ruleset-bypass", type="integer")
                            yield Label("Required status integration id (0 = any source; the App ID pins it)")
                            yield Input(id="cfg-ruleset-integration", type="integer")
                            yield Label("Enforcement (active, disabled, evaluate)")
                            yield Input(id="cfg-ruleset-enforcement")
                        with Card("Variable overrides"):
                            yield Static("One NAME=value per line. A listed name is written on apply even when it already exists.", classes="hint")
                            yield TextArea(id="cfg-variable-overrides")
        yield Footer()

    # Lifecycle -------------------------------------------------------------
    def on_mount(self) -> None:
        self._update_sub_title()
        self.action_refresh(silent=True)

    def _update_sub_title(self) -> None:
        mode = "dry run" if self.gh.dry_run else "APPLY"
        self.sub_title = f"{self.config.repo}  ·  {mode}" + (
            f"  ·  profile {self.config.profile}" if self.config.profile else ""
        )

    def action_refresh(self, silent: bool = False) -> None:
        self.query_one("#summary", Static).update("Loading live state…")
        self.load_state(silent)

    @work(thread=True, exclusive=True, group="load")
    def load_state(self, silent: bool = False) -> None:
        live = Live()
        try:
            live.secrets = self.gh.secret_list()
            live.variables = self.gh.variable_list()
            live.labels = self.gh.label_list()
            live.report = run_doctor(self.config, self.gh)
        except GhError as exc:
            live.error = str(exc)
        except Exception as exc:  # noqa: BLE001 - the UI must survive a bad state
            live.error = f"{type(exc).__name__}: {exc}"
        self.call_from_thread(self._render, live, silent)

    def action_tab(self, tab_id: str) -> None:
        self.query_one(TabbedContent).active = tab_id

    def action_doctor(self) -> None:
        self.action_tab("dashboard")
        self.action_refresh()

    def action_apply_all(self) -> None:
        plan = plan_all(self.config, self.gh, prompt_values=self.prompt_values, reset_secrets=self.config.reset_secrets)
        self.review(plan)

    def action_help(self) -> None:
        self.push_screen(HelpScreen())

    # Rendering -------------------------------------------------------------
    def _render(self, live: Live, silent: bool = False) -> None:
        self.live = live
        self._update_sub_title()
        self._render_dashboard()
        self._render_secrets()
        self._render_variables()
        if not self._dirty("opencode"):
            self.fill_opencode()
        if not self._dirty("openshare"):
            self.fill_openshare()
        self.render_repo_cards()
        self.load_repo_file()
        if not self._dirty("settings"):
            self.fill_settings()
        if live.error:
            self.notify(f"live state incomplete: {live.error}", severity="error")
        elif not silent:
            self.notify("refreshed")

    def _table(self, table_id: str, columns: list[str]) -> DataTable:
        table = self.query_one(f"#{table_id}", DataTable)
        if len(table.columns) != len(columns):
            table.clear(columns=True)
        if not table.columns:
            table.add_columns(*columns)
        table.cursor_type = "row"
        return table

    def _selected(self, table_id: str) -> str:
        table = self.query_one(f"#{table_id}", DataTable)
        try:
            key = table.coordinate_to_cell_key(table.cursor_coordinate).row_key
        except Exception:  # noqa: BLE001 - an empty table has no row
            return ""
        return str(key.value or "")

    def _snapshot(self, key: str, value: str) -> None:
        self._snapshots[key] = value

    def _dirty(self, key: str) -> bool:
        if key not in self._snapshots:
            return False
        return self._form_snapshot(key) != self._snapshots[key]

    def _form_snapshot(self, key: str) -> str:
        ids = {
            "opencode": ["oc-model", "oc-small", "oc-plugins", "oc-instructions", "oc-permission", "mc-text", "oc-key"],
            "openshare": [
                "os-worker", "os-token", "os-login", "os-password", "os-ttl", "os-model-label",
                "os-meta-repo", "os-meta-run", "os-meta-lane", "os-bundle-custom",
            ],
            "settings": [
                "cfg-repo", "cfg-custom", "cfg-magic", "cfg-openshare", "cfg-token", "cfg-bot_private",
                "cfg-artifact_pub", "cfg-state_key", "cfg-policy-name", "cfg-policy-workflows",
                "cfg-policy-events", "cfg-policy-enforcement", "cfg-ruleset-name", "cfg-ruleset-branches",
                "cfg-ruleset-checks", "cfg-ruleset-approvals", "cfg-ruleset-bypass", "cfg-ruleset-integration",
                "cfg-ruleset-enforcement", "cfg-variable-overrides",
            ],
        }[key]
        parts = []
        for widget_id in ids:
            widget = self.query_one(f"#{widget_id}")
            parts.append(widget.text if isinstance(widget, TextArea) else widget.value)
        if key == "opencode":
            parts.append(json.dumps(self.oc.masked(), sort_keys=True) if self.oc else "")
        if key == "openshare":
            parts.append(str(self.query_one("#os-mode", Select).value))
            parts.append(str(self.query_one("#os-announce", Switch).value))
            parts.append(str(self.query_one("#os-bundle", Select).value))
        if key == "settings":
            parts.append(str(self.query_one("#cfg-dry", Switch).value))
            parts.append(str(self.query_one("#cfg-reset", Switch).value))
        return "\x1f".join(parts)

    def _mark(self, key: str) -> None:
        self._snapshot(key, self._form_snapshot(key))

    def _render_dashboard(self) -> None:
        report = self.live.report
        secrets_set = sum(1 for e in catalog.SECRETS if e.name in self.live.secrets)
        variables_set = sum(1 for e in catalog.VARIABLES if e.name in self.live.variables)
        summary = Text()
        if report is None:
            summary.append("Doctor unavailable", style="red")
        else:
            summary.append(f"{report.fail} fail", style="red")
            summary.append("   ")
            summary.append(f"{report.warn} warn", style="yellow")
            summary.append("   ")
            summary.append(f"{report.ok} ok", style="green")
        summary.append(
            f"      secrets {secrets_set}/{len(catalog.SECRETS)} set   variables {variables_set}/{len(catalog.VARIABLES)} set",
            style="dim",
        )
        self.query_one("#summary", Static).update(summary)
        table = self._table("doctor-table", ["Status", "Check", "Detail", "Fix"])
        table.clear()
        if report is None:
            return
        rows = report.ordered()
        problems = [check for check in rows if check.status != "ok"]
        if not self.show_ok and problems:
            rows = problems
        for index, check in enumerate(rows):
            table.add_row(
                check.status, check.name, check.detail[:220], check.fix or "", key=f"{index}:{check.name}"
            )
        toggle = self.query_one("#doctor-show-ok", Button)
        toggle.disabled = not problems
        toggle.label = "Show passing" if rows is problems else "Hide passing"
        self._doctor_rows = rows
        hint = "Fix applies a mechanical fix after a diff. Enter opens the screen that owns the check."
        if self._last:
            hint = f"{self._last}\n{hint}"
        self.query_one("#dashboard-hint", Static).update(hint)

    def _toggle_passing(self) -> None:
        self.show_ok = not self.show_ok
        self._render_dashboard()

    def _render_secrets(self) -> None:
        table = self._table("secrets-table", ["Secret", "State", "Source", "Updated"])
        table.clear()
        for entry in catalog.SECRETS:
            updated = self.live.secrets.get(entry.name)
            state = "set" if updated else ("missing" if entry.required else "optional")
            table.add_row(entry.name, state, self._source_label(entry), updated or "", key=entry.name)
        self._show_secret_detail(self._selected("secrets-table"))

    def _render_variables(self) -> None:
        table = self._table("variables-table", ["Variable", "State", "Value"])
        table.clear()
        for entry in catalog.VARIABLES:
            value = self.live.variables.get(entry.name)
            shown = (value if value is not None else f"(absent; default {entry.default or 'empty'})")[:60]
            table.add_row(entry.name, "set" if value is not None else "absent", shown, key=entry.name)
        self._show_variable_detail(self._selected("variables-table"))

    def _source_label(self, entry: catalog.Entry) -> str:
        mapping = {
            OPENCODE_SECRET: self.config.paths.custom_providers,
            MAGIC_SECRET: self.config.paths.magic_context,
            OPENSHARE_SECRET: self.config.paths.openshare,
            "ACCOUNT_GH_TOKEN": self.config.paths.bot_token,
            "BOT_PRIVATE_KEY": self.config.paths.bot_private_key,
            "SESSION_ARTIFACT_PUBKEY": self.config.paths.artifact_pubkey,
            "SESSION_STATE_KEY": self.config.paths.state_key,
        }
        if entry.source == "prompt":
            return "prompt"
        if entry.source == "generate":
            return self.config.paths.state_key or "generate when set"
        return mapping.get(entry.name) or entry.path

    def _show_secret_detail(self, name: str) -> None:
        entry = catalog.BY_NAME.get(name)
        if entry is None:
            self.query_one("#secret-detail", Static).update("Select a secret to see what it is for.")
            return
        docs = f"docs/{entry.docs}" if entry.docs else "docs/configuration.md"
        self.query_one("#secret-detail", Static).update(f"{entry.description}  ({docs})")

    def _show_variable_detail(self, name: str) -> None:
        entry = catalog.BY_NAME.get(name)
        if entry is None:
            self.query_one("#variable-detail", Static).update("Select a variable to see what it is for.")
            return
        docs = f"docs/{entry.docs}" if entry.docs else "docs/configuration.md"
        self.query_one("#variable-detail", Static).update(f"{entry.description}  ({docs})")

    # Review and execute ----------------------------------------------------
    def review(self, plan: Plan, after: Callable[[], None] | None = None) -> None:
        """Show the diff; apply only after confirmation."""
        if not plan.changes and not plan.errors:
            self.notify(f"{plan.title}: nothing to change", severity="information")
            return
        mode = "dry run: nothing will be written" if self.gh.dry_run else f"writes to {self.config.repo}"
        summary = f"{len(plan.changes)} change(s)  ·  {mode}"
        if plan.errors:
            summary += f"  ·  {len(plan.errors)} error(s) block the apply"
        label = "Apply (dry run)" if self.gh.dry_run else "Apply"
        self.push_screen(DiffScreen(plan.title, summary, plan.lines(), label), lambda ok: self.execute(plan, after) if ok else None)

    def execute(self, plan: Plan, after: Callable[[], None] | None = None) -> None:
        self.push_screen(Working("Applying…"))
        self.run_plan(plan, after)

    @work(thread=True, exclusive=True, group="apply")
    def run_plan(self, plan: Plan, after: Callable[[], None] | None = None) -> None:
        result = plan.execute()
        self.call_from_thread(self._applied, result, after)

    def _applied(self, result: ApplyResult, after: Callable[[], None] | None = None) -> None:
        if isinstance(self.screen, Working):
            self.pop_screen()
        verb = "Preview" if self.gh.dry_run else "Applied"
        self._last = f"{verb}: {len(result.actions)} write(s), {len(result.skipped)} unchanged, {len(result.errors)} error(s)"
        self.notify(self._last, severity="error" if result.errors else "information")
        if after:
            after()
        self.action_refresh(silent=True)

    # Doctor fixes ----------------------------------------------------------
    def _doctor_check(self, key: str) -> Check | None:
        try:
            return self._doctor_rows[int(key.split(":", 1)[0])]
        except (ValueError, IndexError, AttributeError):
            return None

    def _fix_selected(self) -> None:
        check = self._doctor_check(self._selected("doctor-table"))
        if check is None:
            return
        if check.action == "policy":
            self.review(plan_policy(self.config, self.gh))
        elif check.action == "ruleset":
            self.review(plan_ruleset(self.config, self.gh))
        elif check.action == "labels":
            self.review(plan_labels(self.config, self.gh))
        elif check.screen:
            self.action_tab(check.screen)
            self.notify(f"{check.name}: fix it on the {check.screen} screen", severity="warning")

    # Secrets ---------------------------------------------------------------
    def _set_secret_from_source(self, name: str) -> None:
        entry = catalog.BY_NAME.get(name)
        if entry is None or entry.kind != "secret":
            return
        if entry.source == "prompt":
            self._prompt_secret(name)
            return
        self.review(plan_secrets(self.config, self.gh, only={name}, prompt_values=self.prompt_values))

    def _prompt_secret(self, name: str, value: str | None = None) -> None:
        entry = catalog.BY_NAME.get(name)
        if entry is None or entry.kind != "secret":
            return
        if value is not None:
            self._finish_secret(name, value)
            return
        hint = entry.description
        if entry.source.startswith("file-"):
            hint += "\nThis sets the secret directly; the file source is not changed."
        multiline = entry.validator in {"private-key", "public-key"}

        def check(text: str) -> None:
            validate(entry, text, repo_root=self.config.repo_root)

        self.push_screen(
            PromptScreen(f"Set {name}", hint, password=not multiline, multiline=multiline, validator=check),
            lambda result: self._finish_secret(name, result) if result else None,
        )

    def _finish_secret(self, name: str, value: str) -> None:
        entry = catalog.BY_NAME[name]
        try:
            validate(entry, value, repo_root=self.config.repo_root)
        except SourceError as exc:
            self.notify(str(exc), severity="error")
            return
        self.prompt_values[name] = value
        self.review(plan_secrets(self.config, self.gh, only={name}, prompt_values=self.prompt_values))

    def _delete_secret(self, name: str) -> None:
        if name:
            self.review(plan_secret_delete(self.gh, name))

    # Variables -------------------------------------------------------------
    def _edit_variable(self, name: str) -> None:
        entry = catalog.BY_NAME.get(name)
        if entry is None or entry.kind != "variable":
            return
        current = self.live.variables.get(name, "")

        def check(text: str) -> None:
            if not text:
                return
            validate(entry, text, repo_root=self.config.repo_root)

        self.push_screen(
            PromptScreen(f"Edit {name}", entry.description, multiline=True, value=current, validator=check),
            lambda result: self._set_variable(name, result),
        )

    def _set_variable(self, name: str, value: str | None) -> None:
        if value is None:
            return
        if not value.strip():
            self._reset_variable(name)
            return
        self.review(plan_variable_set(self.gh, name, value, self.live.variables.get(name)))

    def _reset_variable(self, name: str) -> None:
        entry = catalog.BY_NAME.get(name)
        if entry is None:
            return
        old = self.live.variables.get(name)
        if entry.default:
            self.review(plan_variable_set(self.gh, name, entry.default, old), f"Reset {name}")
        else:
            self.review(plan_variable_delete(self.gh, name, old))

    def _delete_variable(self, name: str) -> None:
        if name:
            self.review(plan_variable_delete(self.gh, name, self.live.variables.get(name)))

    # OpenCode --------------------------------------------------------------
    def fill_opencode(self) -> None:
        try:
            self.oc = opencode.load(self.config)
        except opencode.OpenCodeError as exc:
            self.oc = None
            self.query_one("#oc-status", Static).update(f"OpenCode config error: {exc}")
        oc = self.oc
        self._oc_masked = oc.masked_pretty() if oc else ""
        self.query_one("#oc-model", Input).value = oc.model if oc else ""
        self.query_one("#oc-small", Input).value = oc.small_model if oc else ""
        self.query_one("#oc-plugins", TextArea).text = "\n".join(oc.plugins) if oc else ""
        self.query_one("#oc-instructions", TextArea).text = "\n".join(oc.instructions) if oc else ""
        self.query_one("#oc-permission", TextArea).text = json.dumps(oc.permission, indent=2) if oc and oc.permission else ""
        self.query_one("#oc-key", Input).value = ""
        self._render_providers()
        self._render_oc_status()
        self.fill_magic()
        self._mark("opencode")

    def _render_oc_status(self) -> None:
        oc = self.oc
        path = opencode.path_for(self.config)
        if oc is None:
            self.query_one("#oc-status", Static).update(
                Text("No OpenCode config yet. ", style="yellow")
                + Text(f"Create it from the committed example at {path.name}, then set the provider key and model.", style="dim")
            )
            self.query_one("#oc-file-hint", Static).update(f"{path}  ·  template: {opencode.EXAMPLE_PATH}")
        else:
            count, described, error = opencode.drift(self.config, oc.permission) if oc.permission else (0, [], "")
            state = "no permission block" if not oc.permission else (f"{count} looser than the example" if count else "matches the example's verdicts")
            self.query_one("#oc-status", Static).update(
                Text(f"{path.name}  ", style="bold")
                + Text(f"{oc.size_bytes()} bytes minified  ·  {len(oc.providers)} provider(s)  ·  permission {state}", style="dim")
            )
            self.query_one("#oc-file-hint", Static).update(
                f"Saving writes {path.name} minified. Provider keys are hidden; edits to the key fields stage until Save."
            )
            self._show_drift(count, described, error)
        self.query_one("#oc-create", Button).disabled = oc is not None

    def _show_drift(self, count: int, described: list[str], error: str) -> None:
        if error:
            self.query_one("#oc-drift", Static).update(Text(error, style="yellow"))
            return
        if not count:
            self.query_one("#oc-drift", Static).update(Text("No rule is looser than permissions.example.json.", style="green"))
            return
        text = Text(f"{count} rule(s) looser than the example:\n", style="yellow")
        for line in described[:12]:
            text.append(Text(f"  {line}\n", style="dim"))
        if len(described) > 12:
            text.append(f"  … {len(described) - 12} more")
        self.query_one("#oc-drift", Static).update(text)

    def _render_providers(self) -> None:
        table = self._table("oc-providers", ["Provider", "Base URL", "Models", "API key"])
        table.clear()
        for provider in self.oc.providers if self.oc else []:
            table.add_row(
                provider.id,
                provider.base_url or "(built-in)",
                ", ".join(provider.models)[:50] or "(none)",
                provider.key_label,
                key=provider.id,
            )

    def _oc_draft(self) -> opencode.OpenCodeConfig:
        """Apply the form to the working copy; raises OpenCodeError on a bad field."""
        if self.oc is None:
            raise opencode.OpenCodeError("create the config from the example first")
        self.oc.set_model(self.query_one("#oc-model", Input).value)
        self.oc.set_small_model(self.query_one("#oc-small", Input).value)
        self.oc.set_plugins(_lines(self.query_one("#oc-plugins", TextArea).text))
        self.oc.set_instructions(_lines(self.query_one("#oc-instructions", TextArea).text))
        permission_text = self.query_one("#oc-permission", TextArea).text.strip()
        if permission_text:
            self.oc.set_permission(opencode.permission_from_text(permission_text))
        elif "permission" in self.oc.raw:
            del self.oc.raw["permission"]
        return self.oc

    def _create_opencode(self) -> None:
        try:
            text = opencode.create_from_example(self.config)
        except opencode.OpenCodeError as exc:
            self.notify(str(exc), severity="error")
            return
        path = opencode.path_for(self.config)
        self.review_lines(
            "Create OpenCode config",
            f"new file {path.name} from {opencode.EXAMPLE_PATH}",
            unified(None, text, path.name),
            "Create",
            lambda: self._write_text(path, minify_json(text, path.name) + "\n"),
        )

    def _save_opencode(self, with_secret: bool) -> None:
        try:
            oc = self._oc_draft()
            new_masked = oc.masked_pretty()
            oc.minified()
        except (opencode.OpenCodeError, SourceError) as exc:
            self.notify(str(exc), severity="error")
            return
        magic_text = self.query_one("#mc-text", TextArea).text
        magic_changed = magic_text.strip() != self._mc_text.strip()
        if magic_changed:
            try:
                opencode.validate_magic(magic_text)
            except opencode.OpenCodeError as exc:
                self.notify(f"Magic Context: {exc}", severity="error")
                return
        lines = unified(self._oc_masked, new_masked, opencode.path_for(self.config).name)
        if magic_changed:
            lines += [""] + unified(self._mc_text or None, magic_text, opencode.magic_path(self.config).name)
        if not lines and not with_secret:
            self.notify("nothing changed")
            return
        secret_size = len(oc.minified().encode("utf-8")) + 1
        secret_lines = []
        if with_secret:
            secret_lines.append(
                f"secret {'update' if OPENCODE_SECRET in self.live.secrets else 'create'}: {OPENCODE_SECRET}  (set from {oc.path.name}, {secret_size} bytes)"
            )
            if magic_text.strip():
                secret_lines.append(
                    f"secret {'update' if MAGIC_SECRET in self.live.secrets else 'create'}: {MAGIC_SECRET}  (set from {opencode.magic_path(self.config).name}, {len(magic_text.strip().encode('utf-8')) + 1} bytes)"
                )
        plan_changes = []
        if with_secret:
            payload = oc.minified() + "\n"
            plan_changes.append(
                Change(
                    "secret",
                    "update" if OPENCODE_SECRET in self.live.secrets else "create",
                    OPENCODE_SECRET,
                    old="set" if OPENCODE_SECRET in self.live.secrets else None,
                    new=f"set from {oc.path.name}",
                    run=lambda: self.gh.secret_set(OPENCODE_SECRET, payload),
                )
            )
            if magic_text.strip():
                plan_changes.append(
                    Change(
                        "secret",
                        "update" if MAGIC_SECRET in self.live.secrets else "create",
                        MAGIC_SECRET,
                        old="set" if MAGIC_SECRET in self.live.secrets else None,
                        new=f"set from {opencode.magic_path(self.config).name}",
                        run=lambda: self.gh.secret_set(MAGIC_SECRET, magic_text.strip() + "\n"),
                    )
                )
        self.review_lines(
            "Save OpenCode config",
            f"writes {oc.path.name}" + (" and seals the secrets" if with_secret else ""),
            lines + secret_lines,
            "Save",
            lambda: self._write_opencode(oc, magic_text if magic_changed else None, plan_changes),
        )

    def _write_opencode(self, oc, magic_text, plan_changes) -> None:
        try:
            oc.save()
            if magic_text is not None:
                opencode.save_magic(self.config, magic_text)
        except (opencode.OpenCodeError, OSError) as exc:
            self.notify(str(exc), severity="error")
            return
        if plan_changes:
            self.execute(Plan(title="Seal secrets", changes=plan_changes))
        else:
            self.notify("saved")
            self.action_refresh(silent=True)

    def fill_magic(self) -> None:
        path = opencode.magic_path(self.config)
        listed = opencode.magic_plugin_listed(self.oc)
        if path.exists():
            try:
                text = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                text = ""
            state = "configured"
        else:
            text = ""
            state = "not created" + ("; the plugin is listed and needs it" if listed else "")
        self._mc_text = text
        self.query_one("#mc-text", TextArea).text = text
        self.query_one("#mc-status", Static).update(
            f"{path.name}  ·  {state}  ·  {opencode.MAGIC_EXAMPLE_PATH} is the template"
        )
        self.query_one("#mc-create", Button).disabled = path.exists()

    def _create_magic(self) -> None:
        try:
            text = opencode.magic_create_from_example(self.config)
        except opencode.OpenCodeError as exc:
            self.notify(str(exc), severity="error")
            return
        path = opencode.magic_path(self.config)

        def write() -> None:
            try:
                opencode.save_magic(self.config, text)
            except opencode.OpenCodeError as exc:
                self.notify(str(exc), severity="error")
                return
            self.fill_magic()
            self._mark("opencode")
            self.notify(f"created {path.name}")

        self.review_lines("Create Magic Context config", f"new file {path.name}", unified(None, text, path.name), "Create", write)

    def _set_provider_key(self) -> None:
        if self.oc is None:
            return
        pid = self._selected("oc-providers")
        key = self.query_one("#oc-key", Input).value.strip()
        if not pid or not key:
            self.notify("select a provider and type a key", severity="warning")
            return
        self.oc.set_api_key(pid, key)
        self.query_one("#oc-key", Input).value = ""
        self._render_providers()
        self.notify(f"key staged for {pid}; Save writes it")

    def _add_provider(self) -> None:
        if self.oc is None:
            self.notify("create the config first", severity="warning")
            return

        def done(result) -> None:
            if result is None:
                return
            try:
                self.oc.add_provider(*result)
            except opencode.OpenCodeError as exc:
                self.notify(str(exc), severity="error")
                return
            self._render_providers()
            self.notify(f"provider {result[0]} staged; Save writes it")

        self.push_screen(ProviderScreen(), done)

    def _permission_action(self, what: str) -> None:
        try:
            text = self.query_one("#oc-permission", TextArea).text.strip()
            current = opencode.permission_from_text(text) if text else {}
            if what == "example":
                block = opencode.example_permission(self.config)
            elif what == "merge":
                block = opencode.merged_permission(self.config, current)
                missing = len(opencode.missing_rules(self.config, current))
                self.notify(f"added {missing} example rule(s)")
            else:
                count, described, error = opencode.drift(self.config, current)
                self._show_drift(count, described, error)
                return
            self.query_one("#oc-permission", TextArea).text = json.dumps(block, indent=2)
            count, described, error = opencode.drift(self.config, block)
            self._show_drift(count, described, error)
        except (opencode.OpenCodeError, ValueError) as exc:
            self.notify(str(exc), severity="error")

    # OpenShare -------------------------------------------------------------
    def fill_openshare(self) -> None:
        try:
            self.os = openshare.load_settings(self.config)
            self._os_masked = openshare.masked_pretty(self.os) if self.os.exists else ""
        except openshare.OpenShareError as exc:
            self.os = None
            self.query_one("#os-status", Static).update(f"OpenShare config error: {exc}")
            return
        s = self.os
        self.query_one("#os-worker", Input).value = s.worker_url
        self.query_one("#os-login", Input).value = s.auth_login
        token = self.query_one("#os-token", Input)
        token.value = ""
        token.placeholder = "set (leave blank to keep)" if s.token_is_real else "required"
        password = self.query_one("#os-password", Input)
        password.value = ""
        password.placeholder = "set (leave blank to keep)" if s.password_is_real else "required"
        self.query_one("#os-ttl", Input).value = str(s.ttl_hours)
        self.query_one("#os-mode", Select).value = s.share_mode if s.share_mode in {"all", "manual"} else "all"
        self.query_one("#os-model-label", Input).value = s.model_label
        self.query_one("#os-announce", Switch).value = s.announce_stderr
        self.query_one("#os-meta-repo", Input).value = s.meta.get("repo", "")
        self.query_one("#os-meta-run", Input).value = s.meta.get("run", "")
        self.query_one("#os-meta-lane", Input).value = s.meta.get("lane", "")
        bundle = self.live.variables.get("OPENSHARE_BUNDLE_URL", "")
        mode = "master" if not bundle or bundle == openshare.BUNDLE_MASTER else "dev" if bundle == openshare.BUNDLE_DEV else "custom"
        self.query_one("#os-bundle", Select).value = mode
        self.query_one("#os-bundle-custom", Input).value = bundle if mode == "custom" else ""
        self._render_os_status()
        self._mark("openshare")

    def _render_os_status(self) -> None:
        s = self.os
        path = self.config.resolve_path(self.config.paths.openshare)
        secret_state = "set" if OPENSHARE_SECRET in self.live.secrets else "not set"
        source = "live file" if s and s.exists else "committed example (not saved yet)"
        health = self.live.report.find("OpenShare") if self.live.report else None
        self.query_one("#os-status", Static).update(
            Text(f"{path.name}  ", style="bold")
            + Text(f"{source}  ·  secret {secret_state}  ·  bundle {openshare.describe_bundle(self.live.variables.get('OPENSHARE_BUNDLE_URL') or None)}", style="dim")
        )
        self.query_one("#os-health", Static).update(
            Text(health.detail, style="green" if health and health.status == "ok" else "yellow") if health else ""
        )

    def _collect_openshare(self) -> openshare.OpenShareSettings:
        s = self.os or openshare.OpenShareSettings()
        try:
            ttl = int(self.query_one("#os-ttl", Input).value or "2160")
        except ValueError as exc:
            raise openshare.OpenShareError("ttlHours must be an integer") from exc
        return openshare.OpenShareSettings(
            worker_url=self.query_one("#os-worker", Input).value.strip(),
            token=self.query_one("#os-token", Input).value.strip() or s.token,
            auth_login=self.query_one("#os-login", Input).value.strip() or s.auth_login,
            auth_password=self.query_one("#os-password", Input).value.strip() or s.auth_password,
            ttl_hours=ttl,
            share_mode=str(self.query_one("#os-mode", Select).value),
            model_label=self.query_one("#os-model-label", Input).value.strip() or "$Provider/$Model",
            announce_stderr=self.query_one("#os-announce", Switch).value,
            meta={
                **{k: v for k, v in s.meta.items() if k not in openshare.META_KEYS},
                "repo": self.query_one("#os-meta-repo", Input).value.strip(),
                "run": self.query_one("#os-meta-run", Input).value.strip(),
                "lane": self.query_one("#os-meta-lane", Input).value.strip(),
            },
            servers=s.servers,
            original_url=s.original_url,
            raw=s.raw,
            exists=s.exists,
        )

    def _save_openshare(self, with_secret: bool) -> None:
        try:
            settings = self._collect_openshare()
            openshare.validate_settings(settings)
            new_masked = openshare.masked_pretty(settings)
        except openshare.OpenShareError as exc:
            self.notify(str(exc), severity="error")
            return
        path = self.config.resolve_path(self.config.paths.openshare)
        lines = unified(self._os_masked or None, new_masked, path.name)
        changes: list[Change] = []
        if with_secret:
            payload = openshare.minified(settings)
            size = len(payload.encode("utf-8"))
            changes.append(
                Change(
                    "secret",
                    "update" if OPENSHARE_SECRET in self.live.secrets else "create",
                    OPENSHARE_SECRET,
                    old="set" if OPENSHARE_SECRET in self.live.secrets else None,
                    new=f"set from {path.name} ({size} bytes)",
                    run=lambda: self.gh.secret_set(OPENSHARE_SECRET, payload),
                )
            )
            lines += [""] + changes[0].lines()
        self.review_lines(
            "Save OpenShare config",
            f"writes {path.name}" + (" and seals the secret" if with_secret else ""),
            lines,
            "Save",
            lambda: self._write_openshare(settings, changes),
        )

    def _write_openshare(self, settings, changes) -> None:
        try:
            openshare.save_settings(self.config, settings)
        except openshare.OpenShareError as exc:
            self.notify(str(exc), severity="error")
            return
        if changes:
            self.execute(Plan(title="Seal OpenShare secret", changes=changes), self.fill_openshare)
        else:
            self.notify("saved")
            self.fill_openshare()
            self.action_refresh(silent=True)

    def _starter_openshare(self) -> None:
        try:
            text = openshare.starter_text(self.config)
        except openshare.OpenShareError as exc:
            self.notify(str(exc), severity="error")
            return
        path = self.config.resolve_path(self.config.paths.openshare)
        self.review_lines(
            "Create OpenShare config",
            f"new file {path.name} from {openshare.EXAMPLE_PATH}",
            unified(None, text, path.name),
            "Create",
            self._write_starter_openshare,
        )

    def _write_starter_openshare(self) -> None:
        try:
            openshare.write_starter(self.config)
        except openshare.OpenShareError as exc:
            self.notify(str(exc), severity="error")
            return
        self.fill_openshare()
        self.notify("starter written; fill in the worker, token and viewer credentials")

    def _test_worker(self) -> None:
        url = self.query_one("#os-worker", Input).value.strip()
        self.query_one("#os-health", Static).update("checking…")
        self.check_worker(url)

    @work(thread=True, exclusive=True, group="health")
    def check_worker(self, url: str) -> None:
        ok, detail, _ = openshare.worker_health(url)
        self.call_from_thread(self._show_health, ok, detail)

    def _show_health(self, ok: bool, detail: str) -> None:
        self.query_one("#os-health", Static).update(Text(detail, style="green" if ok else "red"))

    def _mint_token(self) -> None:
        url = self.query_one("#os-worker", Input).value.strip()
        self.push_screen(
            PromptScreen(
                "Mint a scoped token",
                "Paste your full OpenShare user token. It is sent once to the worker and never stored; "
                "the scoped token it returns lands in the hidden token field.",
                password=True,
            ),
            lambda full: self._do_mint(url, full) if full else None,
        )

    def _do_mint(self, url: str, full: str) -> None:
        try:
            token = openshare.mint_scoped_token(url, full, "control-center")
        except openshare.OpenShareError as exc:
            self.notify(str(exc), severity="error")
            return
        token_input = self.query_one("#os-token", Input)
        token_input.value = token
        token_input.placeholder = "set (leave blank to keep)"
        self.notify("scoped token minted and staged; Save writes it")

    def _disable_openshare(self) -> None:
        self.review(plan_secret_delete(self.gh, OPENSHARE_SECRET))

    def _apply_bundle(self) -> None:
        mode = str(self.query_one("#os-bundle", Select).value)
        custom = self.query_one("#os-bundle-custom", Input).value.strip()
        if mode == "master":
            url = None
        elif mode == "dev":
            url = openshare.BUNDLE_DEV
        else:
            url = custom
            if not re.match(r"^https?://", url):
                self.notify("the custom bundle URL must be an http(s) URL", severity="error")
                return
        old = self.live.variables.get("OPENSHARE_BUNDLE_URL")
        if url == old or (url is None and old is None):
            self.notify("bundle target unchanged")
            return
        if url is None:
            change = Change("variable", "delete", "OPENSHARE_BUNDLE_URL", old=old, run=lambda: self.gh.variable_delete("OPENSHARE_BUNDLE_URL"))
        else:
            change = Change("variable", "update" if old else "create", "OPENSHARE_BUNDLE_URL", old=old, new=url, run=lambda: self.gh.variable_set("OPENSHARE_BUNDLE_URL", url))
        self.review(single(change, "OpenShare bundle target"))

    # Repo ------------------------------------------------------------------
    def render_repo_cards(self) -> None:
        report = self.live.report
        for widget_id, name in (("repo-labels", "Label palette"), ("repo-policy", "Actions policy"), ("repo-ruleset", "Ruleset")):
            check = report.find(name) if report else None
            if check is None:
                text = Text("unknown", style="dim")
            else:
                style = {"ok": "green", "warn": "yellow", "fail": "red"}[check.status]
                text = Text(f"{check.status}: ", style=style) + Text(check.detail, style="dim")
            self.query_one(f"#{widget_id}", Static).update(text)
    def _run_repo(self, what: str) -> None:
        if what == "labels":
            self.review(plan_labels(self.config, self.gh))
        elif what == "policy":
            self.review(plan_policy(self.config, self.gh))
        elif what == "ruleset":
            self.review(plan_ruleset(self.config, self.gh))
        elif what == "bootstrap":
            self.review(plan_bootstrap(self.gh))

    def load_repo_file(self) -> None:
        path = str(self.query_one("#repo-file", Select).value)
        entry = next((e for e in self.file_entries if e.path == path), None)
        if entry is None:
            return
        self.current_file = entry
        try:
            self.query_one("#repo-file-editor", TextArea).text = read_file(entry, self.config)
        except FileError as exc:
            self.notify(str(exc), severity="error")
        self.query_one("#repo-file-error", Static).update(f"{entry.path}  ·  {entry.description}")

    def _save_repo_file(self) -> None:
        entry = self.current_file
        if entry is None:
            return
        text = self.query_one("#repo-file-editor", TextArea).text
        try:
            old = read_file(entry, self.config)
            validate_file(entry, text, self.config)
        except FileError as exc:
            self.query_one("#repo-file-error", Static).update(Text(str(exc), style="red"))
            return
        if text == old:
            self.notify("nothing changed")
            return
        self.review_lines(
            f"Save {entry.path}",
            "writes this checkout; commit and push to deploy" + ("  ·  then Seed / repair labels to update GitHub" if entry.kind == "labels" else ""),
            unified(old, text, entry.path),
            "Save",
            lambda: self._write_repo_file(entry, text),
        )

    def _write_repo_file(self, entry: EditableFile, text: str) -> None:
        try:
            write_file(entry, text, self.config)
        except FileError as exc:
            self.notify(str(exc), severity="error")
            return
        self.notify(f"saved {entry.path}")
        self.action_refresh(silent=True)

    # Settings --------------------------------------------------------------
    def fill_settings(self) -> None:
        c = self.config
        self.query_one("#cfg-repo", Input).value = c.repo
        self.query_one("#cfg-dry", Switch).value = c.dry_run
        self.query_one("#cfg-reset", Switch).value = c.reset_secrets
        self.query_one(
            "#cfg-profile",
            Static,
        ).update(
            f"checkout: {c.origin_repo or 'unknown'}"
            + (f"  ·  profile {c.profile} loaded" if c.profile else "")
            + ("" if c.origin_repo and c.repo.lower() == c.origin_repo.lower() else "  ·  this repository needs a profile")
        )
        for key, attr in (
            ("custom", "custom_providers"),
            ("magic", "magic_context"),
            ("openshare", "openshare"),
            ("token", "bot_token"),
            ("bot_private", "bot_private_key"),
            ("artifact_pub", "artifact_pubkey"),
            ("state_key", "state_key"),
        ):
            self.query_one(f"#cfg-{key}", Input).value = getattr(c.paths, attr)
        self.query_one("#cfg-policy-name", Input).value = c.policy.name
        self.query_one("#cfg-policy-workflows", Input).value = ", ".join(c.policy.workflows)
        self.query_one("#cfg-policy-events", Input).value = ", ".join(c.policy.allowed_events)
        self.query_one("#cfg-policy-enforcement", Input).value = c.policy.enforcement
        self.query_one("#cfg-ruleset-name", Input).value = c.ruleset.name
        self.query_one("#cfg-ruleset-branches", Input).value = ", ".join(c.ruleset.branches)
        self.query_one("#cfg-ruleset-checks", Input).value = ", ".join(c.ruleset.required_status_checks)
        self.query_one("#cfg-ruleset-approvals", Input).value = str(c.ruleset.required_approvals)
        self.query_one("#cfg-ruleset-bypass", Input).value = str(c.ruleset.bypass_role)
        self.query_one("#cfg-ruleset-integration", Input).value = str(c.ruleset.required_status_integration_id)
        self.query_one("#cfg-ruleset-enforcement", Input).value = c.ruleset.enforcement
        self.query_one("#cfg-variable-overrides", TextArea).text = "\n".join(
            f"{name}={value}" for name, value in c.variables.items()
        )
        self._mark("settings")

    def _settings_from_form(self) -> Config:
        q = lambda widget_id: self.query_one(f"#{widget_id}", Input).value  # noqa: E731
        new = self.config.copy()
        repo = q("cfg-repo").strip()
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) or ".." in repo.split("/"):
            raise ValueError("repository must be owner/name")
        if not q("cfg-custom").strip():
            raise ValueError("the OpenCode config path cannot be empty")
        if not q("cfg-policy-name").strip() or not q("cfg-ruleset-name").strip():
            raise ValueError("policy and ruleset names cannot be empty")
        if q("cfg-policy-enforcement") not in ENFORCEMENT or q("cfg-ruleset-enforcement") not in ENFORCEMENT:
            raise ValueError("enforcement must be active, disabled or evaluate")
        try:
            approvals = int(q("cfg-ruleset-approvals") or "0")
            bypass = int(q("cfg-ruleset-bypass") or "5")
            integration = int(q("cfg-ruleset-integration") or "0")
        except ValueError as exc:
            raise ValueError("approvals, bypass role and integration id must be integers") from exc
        if min(approvals, bypass, integration) < 0:
            raise ValueError("approvals, bypass role and integration id cannot be negative")
        workflows = _split_list(q("cfg-policy-workflows"))
        events = _split_list(q("cfg-policy-events"))
        branches = _split_list(q("cfg-ruleset-branches"))
        checks = _split_list(q("cfg-ruleset-checks"))
        if not workflows or not events or not branches or not checks:
            raise ValueError("policy and ruleset lists cannot be empty")
        if any(not item.endswith((".yml", ".yaml")) for item in workflows):
            raise ValueError("policy workflows must be .yml or .yaml paths")
        overrides: dict[str, str] = {}
        for line in self.query_one("#cfg-variable-overrides", TextArea).text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                raise ValueError(f"variable override must be NAME=value: {line}")
            name, value = line.split("=", 1)
            name = name.strip()
            entry = catalog.BY_NAME.get(name)
            if entry is not None:
                if entry.kind != "variable":
                    raise ValueError(f"{name} is a secret and is not stored in the config")
                validate(entry, value.strip(), repo_root=self.config.repo_root)
            overrides[name] = value.strip()
        new.repo = repo
        new.dry_run = self.query_one("#cfg-dry", Switch).value
        new.reset_secrets = self.query_one("#cfg-reset", Switch).value
        new.paths.custom_providers = q("cfg-custom").strip()
        new.paths.magic_context = q("cfg-magic").strip()
        new.paths.openshare = q("cfg-openshare").strip()
        new.paths.bot_token = q("cfg-token").strip()
        new.paths.bot_private_key = q("cfg-bot_private").strip()
        new.paths.artifact_pubkey = q("cfg-artifact_pub").strip()
        new.paths.state_key = q("cfg-state_key").strip()
        new.policy.name = q("cfg-policy-name").strip()
        new.policy.workflows = workflows
        new.policy.allowed_events = events
        new.policy.enforcement = q("cfg-policy-enforcement")
        new.ruleset.name = q("cfg-ruleset-name").strip()
        new.ruleset.branches = branches
        new.ruleset.required_status_checks = checks
        new.ruleset.required_approvals = approvals
        new.ruleset.bypass_role = bypass
        new.ruleset.required_status_integration_id = integration
        new.ruleset.enforcement = q("cfg-ruleset-enforcement")
        new.variables = overrides
        new.values = {}
        return new

    def _save_settings(self) -> None:
        try:
            new = self._settings_from_form()
            path, text = render_saved(new)
        except (ValueError, SourceError, ConfigError, OSError) as exc:
            self.notify(str(exc), severity="error")
            return
        old = path.read_text(encoding="utf-8") if path.exists() else None
        if old == text:
            self.notify("nothing changed")
            return
        self.review_lines(
            "Save control-center settings",
            f"writes {path.name}",
            unified(old, text, path.name),
            "Save",
            lambda: self._write_settings(new, path, text),
        )

    def _write_settings(self, new: Config, path, text: str) -> None:
        try:
            path.write_text(text, encoding="utf-8")
        except OSError as exc:
            self.notify(f"cannot save config: {exc}", severity="error")
            return
        new.config_path = path
        self.config = new
        self.gh.repo = new.repo
        self.gh.dry_run = new.dry_run
        self.notify(f"settings saved to {path.name}")
        self.action_refresh(silent=True)
        self.fill_settings()

    def _reload_settings(self) -> None:
        if self._dirty("settings"):
            self.push_screen(
                Confirm("Reload discards unsaved Settings edits. Continue?", "Reload"),
                lambda ok: self._do_reload() if ok else None,
            )
            return
        self._do_reload()

    def _do_reload(self) -> None:
        try:
            self.config = load_config(self.config.repo_root, self.config.config_path)
        except ConfigError as exc:
            self.notify(str(exc), severity="error")
            return
        self.gh.repo = self.config.repo
        self.gh.dry_run = self.config.dry_run
        self.file_entries = editable_files(self.config)
        self.action_refresh(silent=True)
        self.notify("config reloaded")

    def _save_profile(self) -> None:
        try:
            new = self._settings_from_form()
            path, text = render_profile(new)
        except (ValueError, SourceError, ConfigError, OSError) as exc:
            self.notify(str(exc), severity="error")
            return
        old = path.read_text(encoding="utf-8") if path.exists() else None
        self.review_lines(
            f"Save profile for {new.repo}",
            f"writes [profiles.\"{new.repo}\"] into {path.name}",
            unified(old, text, path.name),
            "Save",
            lambda: self._write_profile(new, path, text),
        )

    def _write_profile(self, new: Config, path, text: str) -> None:
        try:
            path.write_text(text, encoding="utf-8")
        except OSError as exc:
            self.notify(f"cannot save profile: {exc}", severity="error")
            return
        new.config_path = path
        self.config = new
        self.notify(f"profile saved for {new.repo}")
        self.fill_settings()

    def _generate_state_key(self) -> None:
        self.prompt_values["SESSION_STATE_KEY"] = secrets.token_hex(64)
        self.notify("a new state key is staged; the diff asks before it replaces the live one")
        self.review(plan_secrets(self.config, self.gh, only={"SESSION_STATE_KEY"}, prompt_values=self.prompt_values))

    # Generic review --------------------------------------------------------
    def review_lines(self, title: str, summary: str, lines: list[str], label: str, write: Callable[[], None]) -> None:
        self.push_screen(DiffScreen(title, summary, lines, label), lambda ok: write() if ok else None)

    def _write_text(self, path, text: str) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        except OSError as exc:
            self.notify(f"cannot write {path.name}: {exc}", severity="error")
            return
        self.notify(f"created {path.name}")
        self.action_refresh(silent=True)

    # Events ----------------------------------------------------------------
    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        name = str(event.row_key.value or "")
        if event.data_table.id == "secrets-table":
            self._show_secret_detail(name)
            self._set_secret_from_source(name)
        elif event.data_table.id == "variables-table":
            self._show_variable_detail(name)
            self._edit_variable(name)
        elif event.data_table.id == "doctor-table":
            check = self._doctor_check(name)
            if check is None:
                return
            if check.action:
                self._fix_selected()
            else:
                self.action_tab(check.screen)

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        name = str(event.row_key.value or "")
        if event.data_table.id == "secrets-table":
            self._show_secret_detail(name)
        elif event.data_table.id == "variables-table":
            self._show_variable_detail(name)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        button = event.button.id
        if button == "doctor-run":
            self.action_refresh()
        elif button == "preview-all":
            self.action_apply_all()
        elif button == "doctor-fix":
            self._fix_selected()
        elif button == "doctor-show-ok":
            self._toggle_passing()
        elif button == "secret-source":
            self._set_secret_from_source(self._selected("secrets-table"))
        elif button == "secret-prompt":
            self._prompt_secret(self._selected("secrets-table"))
        elif button == "secret-delete":
            self._delete_secret(self._selected("secrets-table"))
        elif button == "variable-edit":
            self._edit_variable(self._selected("variables-table"))
        elif button == "variable-reset":
            self._reset_variable(self._selected("variables-table"))
        elif button == "variable-delete":
            self._delete_variable(self._selected("variables-table"))
        elif button == "oc-create":
            self._create_opencode()
        elif button == "oc-save":
            self._save_opencode(False)
        elif button == "oc-save-secret":
            self._save_opencode(True)
        elif button == "oc-reload":
            self.fill_opencode()
        elif button == "oc-key-set":
            self._set_provider_key()
        elif button == "oc-provider-add":
            self._add_provider()
        elif button == "oc-perm-example":
            self._permission_action("example")
        elif button == "oc-perm-merge":
            self._permission_action("merge")
        elif button == "oc-perm-check":
            self._permission_action("check")
        elif button == "mc-create":
            self._create_magic()
        elif button == "os-starter":
            self._starter_openshare()
        elif button == "os-save":
            self._save_openshare(False)
        elif button == "os-save-secret":
            self._save_openshare(True)
        elif button == "os-refresh":
            self.fill_openshare()
        elif button == "os-test":
            self._test_worker()
        elif button == "os-mint":
            self._mint_token()
        elif button == "os-disable":
            self._disable_openshare()
        elif button == "os-bundle-apply":
            self._apply_bundle()
        elif button == "run-labels":
            self._run_repo("labels")
        elif button == "run-policy":
            self._run_repo("policy")
        elif button == "run-ruleset":
            self._run_repo("ruleset")
        elif button == "run-bootstrap":
            self._run_repo("bootstrap")
        elif button == "file-save":
            self._save_repo_file()
        elif button == "file-reload":
            self.load_repo_file()
        elif button == "save-settings":
            self._save_settings()
        elif button == "cfg-reload":
            self._reload_settings()
        elif button == "cfg-gen-state":
            self._generate_state_key()
        elif button == "cfg-profile-save":
            self._save_profile()

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "repo-file" and event.value is not Select.BLANK:
            self.load_repo_file()
        elif event.select.id == "os-bundle":
            self.query_one("#os-bundle-custom", Input).display = event.value == "custom"


def run_tui(config: Config, gh: Gh) -> None:
    """Run the interactive app."""
    ControlCenterApp(config, gh).run()
