"""Control-center configuration.

The config lives in the repository root as control-center.toml. It holds only
repo names, file paths, public variable values and repo-settings values. Secret
values never live here.
"""

from __future__ import annotations

import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import tomlkit

CONFIG_NAME = "control-center.toml"
EXAMPLE_NAME = "control-center.example.toml"

EXAMPLE_FALLBACK = """\
# Mirrobot control center configuration.
# This file holds paths and public values only. Secret values stay in the files.

[repo]
# name = "owner/name"

[flags]
dry_run = true

[paths]
custom_providers = "custom_providers.json"
magic_context = "magic_context.config.jsonc"
openshare = ".github/plugins/openshare.ci.config.json"
bot_token = "token.txt"
bot_private_key = ""
artifact_pubkey = ""
state_key = ""

[policy]
name = "Allow pull_request_target for agent PR triggers"
workflows = [
  ".github/workflows/pr-review-trigger.yml",
  ".github/workflows/compliance-gate.yml",
]
allowed_events = ["pull_request_target"]
enforcement = "active"

[ruleset]
name = "Base branch protection"
branches = ["~DEFAULT_BRANCH", "refs/heads/main", "refs/heads/dev"]
required_status_checks = ["compliance-check"]
required_approvals = 0
bypass_role = 5
enforcement = "active"
"""


class ConfigError(RuntimeError):
    """Raised when the repo or the config cannot be resolved."""


@dataclass
class Paths:
    """Local file sources for the file-backed secrets."""

    custom_providers: str = "custom_providers.json"
    magic_context: str = "magic_context.config.jsonc"
    openshare: str = ".github/plugins/openshare.ci.config.json"
    bot_token: str = "token.txt"
    bot_private_key: str = ""
    artifact_pubkey: str = ""
    state_key: str = ""


@dataclass
class PolicyConfig:
    """The repository Actions event policy that allows pull_request_target."""

    name: str = "Allow pull_request_target for agent PR triggers"
    workflows: list[str] = field(
        default_factory=lambda: [
            ".github/workflows/pr-review-trigger.yml",
            ".github/workflows/compliance-gate.yml",
        ]
    )
    allowed_events: list[str] = field(default_factory=lambda: ["pull_request_target"])
    enforcement: str = "active"


@dataclass
class RulesetConfig:
    """The one repository ruleset that protects the default branch."""

    name: str = "Base branch protection"
    branches: list[str] = field(
        default_factory=lambda: ["~DEFAULT_BRANCH", "refs/heads/main", "refs/heads/dev"]
    )
    required_status_checks: list[str] = field(default_factory=lambda: ["compliance-check"])
    required_approvals: int = 0
    bypass_role: int = 5
    required_status_integration_id: int = 0
    enforcement: str = "active"


@dataclass
class Config:
    """Resolved control-center config."""

    repo_root: Path
    repo: str
    dry_run: bool = True
    paths: Paths = field(default_factory=Paths)
    policy: PolicyConfig = field(default_factory=PolicyConfig)
    ruleset: RulesetConfig = field(default_factory=RulesetConfig)
    variables: dict[str, str] = field(default_factory=dict)
    values: dict[str, str] = field(default_factory=dict)
    config_path: Path | None = None

    def resolve_path(self, value: str) -> Path:
        """Resolve a config-relative path against the repo root."""
        p = Path(value)
        return p if p.is_absolute() else self.repo_root / p

    def docs(self, entry: object) -> str:
        """Return the repository-relative docs path for a catalog entry."""
        docs = getattr(entry, "docs", "") or "configuration.md"
        return f"docs/{docs}"


def find_repo_root(start: Path | None = None) -> Path:
    """Return the git root of the current checkout."""
    start = start or Path.cwd()
    try:
        out = subprocess.run(
            ["git", "-C", str(start), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ConfigError("Not inside a git checkout. Run this from the repository root.") from exc
    return Path(out.stdout.strip())


def detect_repo(root: Path) -> str:
    """Return OWNER/REPO from the origin remote, falling back to gh."""
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        out = None
    if out and out.stdout.strip():
        url = out.stdout.strip()
        slug = url.rstrip("/").removesuffix(".git")
        if "github.com" in slug:
            parts = slug.split("github.com", 1)[1].lstrip(":/").split("/")
            if len(parts) >= 2:
                return f"{parts[0]}/{parts[1]}"
    try:
        gh = subprocess.run(
            ["gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner"],
            capture_output=True,
            text=True,
            check=True,
        )
        if gh.stdout.strip():
            return gh.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        pass
    raise ConfigError("Cannot detect the repository. Set repo = \"owner/name\" in control-center.toml.")


def _table_in(data: dict, name: str) -> dict:
    value = data.get(name, {})
    if not isinstance(value, dict):
        raise ConfigError(f"[{name}] must be a table")
    return value


def _list_in(table: dict, key: str, default: list[str], label: str) -> list[str]:
    value = table.get(key, default)
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ConfigError(f"{label} must be a list of strings")
    return list(value)


def _string(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise ConfigError(f"{label} must be a string")
    return value


def _integer(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConfigError(f"{label} must be an integer")
    return value


def _scalar(value: Any, label: str) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float, str)):
        return str(value)
    raise ConfigError(f"{label} must be a scalar value")


def load_config(root: Path | None = None, config_path: Path | None = None) -> Config:
    """Load control-center.toml, filling defaults when absent."""
    repo_root = root or find_repo_root()
    path = config_path or (repo_root / CONFIG_NAME)
    data: dict = {}
    if path.exists():
        try:
            with path.open("rb") as fh:
                data = tomllib.load(fh)
        except (tomllib.TOMLDecodeError, OSError, UnicodeError) as exc:
            raise ConfigError(f"cannot read {path}: {exc}") from exc
    elif config_path is not None:
        raise ConfigError(f"Config not found: {path}")
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a TOML table")

    repo_section = _table_in(data, "repo")
    repo_value = repo_section.get("name")
    repo = _string(repo_value, "repo.name") if repo_value is not None else detect_repo(repo_root)

    paths_data = _table_in(data, "paths")
    path_values: dict[str, str] = {}
    for key in (
        "custom_providers",
        "magic_context",
        "openshare",
        "bot_token",
        "bot_private_key",
        "artifact_pubkey",
        "state_key",
    ):
        if key in paths_data:
            path_values[key] = _string(paths_data[key], f"paths.{key}")
    paths = Paths(**path_values)

    policy_default = PolicyConfig()
    policy_data = _table_in(data, "policy")
    policy = PolicyConfig(
        name=_string(policy_data.get("name", policy_default.name), "policy.name"),
        workflows=_list_in(policy_data, "workflows", policy_default.workflows, "policy.workflows"),
        allowed_events=_list_in(
            policy_data, "allowed_events", policy_default.allowed_events, "policy.allowed_events"
        ),
        enforcement=_string(
            policy_data.get("enforcement", policy_default.enforcement), "policy.enforcement"
        ),
    )
    ruleset_default = RulesetConfig()
    ruleset_data = _table_in(data, "ruleset")
    ruleset = RulesetConfig(
        name=_string(ruleset_data.get("name", ruleset_default.name), "ruleset.name"),
        branches=_list_in(ruleset_data, "branches", ruleset_default.branches, "ruleset.branches"),
        required_status_checks=_list_in(
            ruleset_data,
            "required_status_checks",
            ruleset_default.required_status_checks,
            "ruleset.required_status_checks",
        ),
        required_approvals=_integer(
            ruleset_data.get("required_approvals", 0), "ruleset.required_approvals"
        ),
        bypass_role=_integer(ruleset_data.get("bypass_role", 5), "ruleset.bypass_role"),
        required_status_integration_id=_integer(
            ruleset_data.get("required_status_integration_id", 0),
            "ruleset.required_status_integration_id",
        ),
        enforcement=_string(
            ruleset_data.get("enforcement", ruleset_default.enforcement), "ruleset.enforcement"
        ),
    )
    flags = _table_in(data, "flags")
    dry_run = flags.get("dry_run", True)
    if not isinstance(dry_run, bool):
        raise ConfigError("flags.dry_run must be true or false")
    variables_data = _table_in(data, "variables")
    variables = {
        str(key): _scalar(value, f"variables.{key}") for key, value in variables_data.items()
    }
    values_data = _table_in(data, "values")
    values = {str(key): _scalar(value, f"values.{key}") for key, value in values_data.items()}

    return Config(
        repo_root=repo_root,
        repo=repo,
        dry_run=dry_run,
        paths=paths,
        policy=policy,
        ruleset=ruleset,
        variables=variables,
        values=values,
        config_path=path if path.exists() else None,
    )


def _table(doc, name: str):
    """Return a table in the document, creating it when absent."""
    table = doc.get(name)
    if table is None or not isinstance(table, dict):
        table = tomlkit.table()
        doc[name] = table
    return table


def _apply_to_doc(doc, config: Config) -> None:
    """Overlay the typed config on a TOML document, preserving unknown keys."""
    repo = _table(doc, "repo")
    repo["name"] = config.repo
    flags = _table(doc, "flags")
    flags["dry_run"] = config.dry_run
    paths = _table(doc, "paths")
    for key in (
        "custom_providers",
        "magic_context",
        "openshare",
        "bot_token",
        "bot_private_key",
        "artifact_pubkey",
        "state_key",
    ):
        paths[key] = getattr(config.paths, key)
    policy = _table(doc, "policy")
    policy["name"] = config.policy.name
    policy["workflows"] = list(config.policy.workflows)
    policy["allowed_events"] = list(config.policy.allowed_events)
    policy["enforcement"] = config.policy.enforcement
    ruleset = _table(doc, "ruleset")
    ruleset["name"] = config.ruleset.name
    ruleset["branches"] = list(config.ruleset.branches)
    ruleset["required_status_checks"] = list(config.ruleset.required_status_checks)
    ruleset["required_approvals"] = config.ruleset.required_approvals
    ruleset["bypass_role"] = config.ruleset.bypass_role
    ruleset["required_status_integration_id"] = config.ruleset.required_status_integration_id
    ruleset["enforcement"] = config.ruleset.enforcement
    doc.pop("values", None)
    if config.variables:
        table = doc.get("variables")
        if not isinstance(table, dict):
            table = tomlkit.table()
            doc["variables"] = table
        for key in list(table.keys()):
            if key not in config.variables:
                del table[key]
        for key, value in config.variables.items():
            table[key] = value
    else:
        doc.pop("variables", None)


def _example_text() -> str:
    for candidate in (
        Path(__file__).with_name(EXAMPLE_NAME),
        Path(__file__).resolve().parent.parent / EXAMPLE_NAME,
    ):
        if candidate.exists():
            return candidate.read_text(encoding="utf-8")
    return EXAMPLE_FALLBACK


def render_config(config: Config) -> str:
    """Render the config as TOML, preserving the example's comments."""
    doc = tomlkit.parse(EXAMPLE_FALLBACK)
    _apply_to_doc(doc, config)
    return tomlkit.dumps(doc)


def save_config(config: Config, path: Path | None = None) -> Path:
    """Write control-center.toml, preserving unknown keys and comments."""
    target = path or config.config_path or (config.repo_root / CONFIG_NAME)
    if target.exists():
        doc = tomlkit.parse(target.read_text(encoding="utf-8"))
    else:
        doc = tomlkit.parse(_example_text())
    _apply_to_doc(doc, config)
    target.write_text(tomlkit.dumps(doc), encoding="utf-8")
    config.config_path = target
    return target


def ensure_config(root: Path | None = None) -> Path:
    """Create control-center.toml from the example if missing; return its path."""
    repo_root = root or find_repo_root()
    target = repo_root / CONFIG_NAME
    if target.exists():
        return target
    target.write_text(_example_text(), encoding="utf-8")
    print(f"created {target} from {EXAMPLE_NAME}", file=sys.stderr)
    return target
