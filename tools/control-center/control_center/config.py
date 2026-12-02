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
# reset_secrets = true re-sets every file-backed secret from its file on apply.
# A plain apply preserves secrets that are already set.
reset_secrets = false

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
required_status_integration_id = 0
enforcement = "active"

# A profile lets this checkout's files target another repository on purpose:
#   [profiles."owner/other-repo"]
#   [profiles."owner/other-repo".paths]
#   custom_providers = "other-config.json"
# Without a profile, --repo refuses a repository that is not this checkout.
"""

PATH_KEYS = (
    "custom_providers",
    "magic_context",
    "openshare",
    "bot_token",
    "bot_private_key",
    "artifact_pubkey",
    "state_key",
)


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
    reset_secrets: bool = False
    paths: Paths = field(default_factory=Paths)
    policy: PolicyConfig = field(default_factory=PolicyConfig)
    ruleset: RulesetConfig = field(default_factory=RulesetConfig)
    variables: dict[str, str] = field(default_factory=dict)
    values: dict[str, str] = field(default_factory=dict)
    config_path: Path | None = None
    origin_repo: str = ""
    profile: str = ""

    def copy(self) -> Config:
        """Return an independent copy for rendering a save before it happens."""
        return Config(
            repo_root=self.repo_root,
            repo=self.repo,
            dry_run=self.dry_run,
            reset_secrets=self.reset_secrets,
            paths=Paths(**{k: getattr(self.paths, k) for k in PATH_KEYS}),
            policy=PolicyConfig(**vars(self.policy)),
            ruleset=RulesetConfig(**vars(self.ruleset)),
            variables=dict(self.variables),
            values=dict(self.values),
            config_path=self.config_path,
            origin_repo=self.origin_repo,
            profile=self.profile,
        )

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
            cwd=str(root),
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


def load_config(
    root: Path | None = None, config_path: Path | None = None, repo: str | None = None
) -> Config:
    """Load control-center.toml, filling defaults when absent.

    A target repository other than this checkout needs a matching
    [profiles."owner/repo"] table; it acknowledges that this checkout's
    palette, compliance files and paths apply to that repository.
    """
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

    origin = ""
    try:
        origin = detect_repo(repo_root)
    except ConfigError:
        origin = ""
    repo_section = _table_in(data, "repo")
    repo_value = repo_section.get("name")
    target = repo or (
        _string(repo_value, "repo.name") if repo_value is not None else origin or "owner/name"
    )
    if not target or "/" not in target:
        raise ConfigError("Set repo = \"owner/name\" in control-center.toml.")

    config = Config(
        repo_root=repo_root,
        repo=target,
        dry_run=True,
        paths=_parse_paths(_table_in(data, "paths"), Paths()),
        policy=_parse_policy(_table_in(data, "policy"), PolicyConfig()),
        ruleset=_parse_ruleset(_table_in(data, "ruleset"), RulesetConfig()),
        variables=_parse_scalars(_table_in(data, "variables"), "variables"),
        values=_parse_scalars(_table_in(data, "values"), "values"),
        config_path=path if path.exists() else None,
        origin_repo=origin,
    )
    _parse_flags(_table_in(data, "flags"), config)
    if origin and target.lower() != origin.lower():
        profiles = _table_in(data, "profiles")
        if target not in profiles or not isinstance(profiles.get(target), dict):
            raise ConfigError(
                f"{target} is not this checkout ({origin}). Add [profiles.\"{target}\"] to "
                f"{CONFIG_NAME} to apply this checkout's files to it on purpose."
            )
        _overlay_profile(config, profiles[target])
        config.profile = target
    return config


def _parse_flags(flags: dict, config: Config) -> None:
    dry_run = flags.get("dry_run", True)
    if not isinstance(dry_run, bool):
        raise ConfigError("flags.dry_run must be true or false")
    reset = flags.get("reset_secrets", False)
    if not isinstance(reset, bool):
        raise ConfigError("flags.reset_secrets must be true or false")
    config.dry_run = dry_run
    config.reset_secrets = reset


def _parse_paths(data: dict, base: Paths) -> Paths:
    values: dict[str, str] = {}
    for key in PATH_KEYS:
        if key in data:
            values[key] = _string(data[key], f"paths.{key}")
    merged = Paths(**{k: getattr(base, k) for k in PATH_KEYS})
    for key, value in values.items():
        setattr(merged, key, value)
    return merged


def _parse_policy(data: dict, base: PolicyConfig) -> PolicyConfig:
    return PolicyConfig(
        name=_string(data.get("name", base.name), "policy.name"),
        workflows=_list_in(data, "workflows", base.workflows, "policy.workflows"),
        allowed_events=_list_in(data, "allowed_events", base.allowed_events, "policy.allowed_events"),
        enforcement=_string(data.get("enforcement", base.enforcement), "policy.enforcement"),
    )


def _parse_ruleset(data: dict, base: RulesetConfig) -> RulesetConfig:
    return RulesetConfig(
        name=_string(data.get("name", base.name), "ruleset.name"),
        branches=_list_in(data, "branches", base.branches, "ruleset.branches"),
        required_status_checks=_list_in(
            data, "required_status_checks", base.required_status_checks, "ruleset.required_status_checks"
        ),
        required_approvals=_integer(data.get("required_approvals", base.required_approvals), "ruleset.required_approvals"),
        bypass_role=_integer(data.get("bypass_role", base.bypass_role), "ruleset.bypass_role"),
        required_status_integration_id=_integer(
            data.get("required_status_integration_id", base.required_status_integration_id),
            "ruleset.required_status_integration_id",
        ),
        enforcement=_string(data.get("enforcement", base.enforcement), "ruleset.enforcement"),
    )


def _parse_scalars(data: dict, label: str) -> dict[str, str]:
    return {str(key): _scalar(value, f"{label}.{key}") for key, value in data.items()}


def _overlay_profile(config: Config, table: dict) -> None:
    """Apply a profile's present keys over the base config."""
    _parse_flags(_table_in(table, "flags"), config)
    config.paths = _parse_paths(_table_in(table, "paths"), config.paths)
    config.policy = _parse_policy(_table_in(table, "policy"), config.policy)
    config.ruleset = _parse_ruleset(_table_in(table, "ruleset"), config.ruleset)
    variables = _table_in(table, "variables")
    if variables:
        config.variables = _parse_scalars(variables, "profile.variables")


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
    flags["reset_secrets"] = config.reset_secrets
    paths = _table(doc, "paths")
    for key in PATH_KEYS:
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


def render_saved(config: Config, path: Path | None = None) -> tuple[Path, str]:
    """Return the path and the exact text save_config would write, without writing."""
    target = path or config.config_path or (config.repo_root / CONFIG_NAME)
    if target.exists():
        doc = tomlkit.parse(target.read_text(encoding="utf-8"))
    else:
        doc = tomlkit.parse(_example_text())
    _apply_to_doc(doc, config)
    return target, tomlkit.dumps(doc)


def save_config(config: Config, path: Path | None = None) -> Path:
    """Write control-center.toml, preserving unknown keys and comments."""
    target, text = render_saved(config, path)
    target.write_text(text, encoding="utf-8")
    config.config_path = target
    return target


def render_profile(config: Config) -> tuple[Path, str]:
    """Return the path and text of the config with this repository's profile stored."""
    target = config.config_path or (config.repo_root / CONFIG_NAME)
    doc = (
        tomlkit.parse(target.read_text(encoding="utf-8"))
        if target.exists()
        else tomlkit.parse(_example_text())
    )
    profiles = doc.get("profiles")
    if not isinstance(profiles, dict):
        profiles = tomlkit.table()
        doc["profiles"] = profiles
    entry = tomlkit.table()
    flags = tomlkit.table()
    flags["dry_run"] = config.dry_run
    flags["reset_secrets"] = config.reset_secrets
    entry["flags"] = flags
    paths = tomlkit.table()
    for key in PATH_KEYS:
        paths[key] = getattr(config.paths, key)
    entry["paths"] = paths
    policy = tomlkit.table()
    policy["name"] = config.policy.name
    policy["workflows"] = list(config.policy.workflows)
    policy["allowed_events"] = list(config.policy.allowed_events)
    policy["enforcement"] = config.policy.enforcement
    entry["policy"] = policy
    ruleset = tomlkit.table()
    ruleset["name"] = config.ruleset.name
    ruleset["branches"] = list(config.ruleset.branches)
    ruleset["required_status_checks"] = list(config.ruleset.required_status_checks)
    ruleset["required_approvals"] = config.ruleset.required_approvals
    ruleset["bypass_role"] = config.ruleset.bypass_role
    ruleset["required_status_integration_id"] = config.ruleset.required_status_integration_id
    ruleset["enforcement"] = config.ruleset.enforcement
    entry["ruleset"] = ruleset
    if config.variables:
        variables = tomlkit.table()
        for key, value in config.variables.items():
            variables[key] = value
        entry["variables"] = variables
    profiles[config.repo] = entry
    return target, tomlkit.dumps(doc)


def save_profile(config: Config) -> Path:
    """Store the current settings as this repository's profile."""
    target, text = render_profile(config)
    target.write_text(text, encoding="utf-8")
    config.config_path = target
    config.profile = config.repo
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
