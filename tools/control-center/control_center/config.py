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

CONFIG_NAME = "control-center.toml"
EXAMPLE_NAME = "control-center.example.toml"


class ConfigError(RuntimeError):
    """Raised when the repo or the config cannot be resolved."""


@dataclass
class Paths:
    """Local file sources for the file-backed secrets."""

    custom_providers: str = "custom_providers.json"
    magic_context: str = "magic_context.config.jsonc"
    openshare: str = ".github/plugins/openshare.ci.config.json"
    bot_token: str = "token.txt"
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
    config_path: Path | None = None

    def resolve_path(self, value: str) -> Path:
        """Resolve a config-relative path against the repo root."""
        p = Path(value)
        return p if p.is_absolute() else self.repo_root / p

    def docs(self, entry: object) -> Path:
        """Return the local docs path for a catalog entry."""
        docs = getattr(entry, "docs", "")
        anchor = f"#{docs}" if docs else ""
        return self.repo_root / "docs" / "configuration.md"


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


def load_config(root: Path | None = None, config_path: Path | None = None) -> Config:
    """Load control-center.toml, filling defaults when absent."""
    repo_root = root or find_repo_root()
    path = config_path or (repo_root / CONFIG_NAME)
    data: dict = {}
    if path.exists():
        with path.open("rb") as fh:
            data = tomllib.load(fh)
    elif config_path is not None:
        raise ConfigError(f"Config not found: {path}")

    repo_section = data.get("repo", {})
    repo = repo_section.get("name") or detect_repo(repo_root)

    paths = Paths(**{k: v for k, v in data.get("paths", {}).items() if hasattr(Paths, k)})
    policy_data = data.get("policy", {})
    policy = PolicyConfig(
        name=policy_data.get("name", PolicyConfig.name),
        workflows=list(policy_data.get("workflows", PolicyConfig().workflows)),
        allowed_events=list(policy_data.get("allowed_events", ["pull_request_target"])),
        enforcement=policy_data.get("enforcement", "active"),
    )
    ruleset_data = data.get("ruleset", {})
    ruleset = RulesetConfig(
        name=ruleset_data.get("name", "Base branch protection"),
        branches=list(ruleset_data.get("branches", RulesetConfig().branches)),
        required_status_checks=list(
            ruleset_data.get("required_status_checks", ["compliance-check"])
        ),
        required_approvals=int(ruleset_data.get("required_approvals", 0)),
        bypass_role=int(ruleset_data.get("bypass_role", 5)),
        enforcement=ruleset_data.get("enforcement", "active"),
    )
    flags = data.get("flags", {})
    variables = {str(k): str(v) for k, v in data.get("variables", {}).items()}

    return Config(
        repo_root=repo_root,
        repo=repo,
        dry_run=bool(flags.get("dry_run", True)),
        paths=paths,
        policy=policy,
        ruleset=ruleset,
        variables=variables,
        config_path=path if path.exists() else None,
    )


def ensure_config(root: Path | None = None) -> Path:
    """Create control-center.toml from the example if missing; return its path."""
    repo_root = root or find_repo_root()
    target = repo_root / CONFIG_NAME
    if target.exists():
        return target
    example = Path(__file__).resolve().parent.parent / EXAMPLE_NAME
    if not example.exists():
        raise ConfigError(f"Example config missing: {example}")
    target.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"created {target} from {example.name}", file=sys.stderr)
    return target
