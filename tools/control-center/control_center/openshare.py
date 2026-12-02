"""First-class OpenShare configuration.

The live plugin config is a secret-bearing file. This module reads it to edit
the public-facing fields, never renders the token or password, and writes the
minified payload that becomes the OPENSHARE_CONFIG_JSON secret.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .config import Config
from .gh import Action, Gh, GhError
from .sources import SourceError, minify_json

EXAMPLE_PATH = ".github/plugins/openshare.ci.EXAMPLE.json"
DEFAULT_CONFIG_PATH = ".github/plugins/openshare.ci.config.json"
BUNDLE_DEV = (
    "https://raw.githubusercontent.com/Mirrowel/OpenShare/dev/share-plugin/ci/openshare.js"
)
BUNDLE_MASTER = (
    "https://raw.githubusercontent.com/Mirrowel/OpenShare/master/share-plugin/ci/openshare.js"
)
TOKEN_PLACEHOLDER = "osk_scoped_token_here"
PASSWORD_PLACEHOLDER = "choose-a-viewer-password"
WORKER_PLACEHOLDER = "https://your-openshare-worker.example.com"


class OpenShareError(RuntimeError):
    """The OpenShare config is missing or invalid."""


@dataclass
class OpenShareSettings:
    """Editable OpenShare plugin settings."""

    worker_url: str = ""
    token: str = ""
    auth_login: str = "mirrobot"
    auth_password: str = ""
    ttl_hours: int = 2160
    share_mode: str = "all"
    model_label: str = "$Provider/$Model"
    announce_stderr: bool = False
    meta: dict[str, str] = field(default_factory=dict)
    raw: dict = field(default_factory=dict)
    exists: bool = False

    @property
    def configured(self) -> bool:
        return bool(self.worker_url) and bool(self.token) and self.token != TOKEN_PLACEHOLDER


def _config_path(config: Config) -> Path:
    return config.resolve_path(config.paths.openshare or DEFAULT_CONFIG_PATH)


def _example_path(config: Config) -> Path:
    return config.repo_root / EXAMPLE_PATH


def load_settings(config: Config) -> OpenShareSettings:
    """Read the live config when present, otherwise the committed example."""
    path = _config_path(config)
    source = path if path.exists() else _example_path(config)
    if not source.exists():
        return OpenShareSettings()
    try:
        raw = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise OpenShareError(f"cannot read {source.name}: {exc}") from exc
    if not isinstance(raw, dict):
        raise OpenShareError(f"{source.name} must contain a JSON object")
    servers = raw.get("servers")
    worker_url, token = "", ""
    if isinstance(servers, dict) and servers:
        worker_url = str(next(iter(servers)))
        server = servers.get(worker_url)
        if isinstance(server, dict):
            token = str(server.get("token") or "")
    meta = raw.get("meta")
    ttl = raw.get("ttlHours", 2160)
    try:
        ttl_hours = int(ttl)
    except (TypeError, ValueError):
        ttl_hours = 2160
    return OpenShareSettings(
        worker_url=worker_url,
        token=token,
        auth_login=str(raw.get("authLogin") or ""),
        auth_password=str(raw.get("authPassword") or ""),
        ttl_hours=ttl_hours,
        share_mode=str(raw.get("shareMode") or "all"),
        model_label=str(raw.get("modelLabel") or "$Provider/$Model"),
        announce_stderr=bool(raw.get("announceStderr", False)),
        meta=dict(meta) if isinstance(meta, dict) else {},
        raw=raw,
        exists=path.exists(),
    )


def validate_settings(settings: OpenShareSettings) -> None:
    """Validate the fields the plugin needs to gate and label a share."""
    if not re.match(r"^https?://", settings.worker_url.strip()):
        raise OpenShareError("worker URL must be an http(s) URL")
    if settings.worker_url.strip() == WORKER_PLACEHOLDER:
        raise OpenShareError("replace the example worker URL")
    if not settings.token.strip() or settings.token.strip() == TOKEN_PLACEHOLDER:
        raise OpenShareError("a real scoped token is required")
    if not settings.auth_login.strip():
        raise OpenShareError("the viewer login is required")
    if not settings.auth_password.strip() or settings.auth_password == PASSWORD_PLACEHOLDER:
        raise OpenShareError("the viewer password is required")
    if not 1 <= settings.ttl_hours <= 8760:
        raise OpenShareError("ttlHours must be between 1 and 8760")
    if settings.share_mode not in {"all", "manual"}:
        raise OpenShareError("shareMode must be all or manual")
    if not settings.model_label.strip():
        raise OpenShareError("modelLabel cannot be empty")


def build_payload(settings: OpenShareSettings) -> dict:
    """Build the plugin JSON, preserving unknown keys from the source."""
    data = dict(settings.raw)
    data.pop("_comment", None)
    data.pop("urlFile", None)
    data["servers"] = {settings.worker_url.strip(): {"token": settings.token.strip()}}
    data["authLogin"] = settings.auth_login.strip()
    data["authPassword"] = settings.auth_password.strip()
    data["ttlHours"] = int(settings.ttl_hours)
    data["shareMode"] = settings.share_mode
    data["urlFileFormat"] = "json"
    data["modelLabel"] = settings.model_label.strip()
    data["announceStderr"] = bool(settings.announce_stderr)
    data["meta"] = {str(key): str(value) for key, value in settings.meta.items()}
    return data


def save_settings(config: Config, settings: OpenShareSettings) -> tuple[Path, str]:
    """Write the source config and return the minified secret payload."""
    validate_settings(settings)
    payload = build_payload(settings)
    try:
        minified = minify_json(json.dumps(payload, ensure_ascii=False), "OpenShare config")
    except SourceError as exc:
        raise OpenShareError(str(exc)) from exc
    path = _config_path(config)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        raise OpenShareError(f"cannot write {path}: {exc}") from exc
    return path, minified


def write_starter(config: Config) -> Path:
    """Copy the committed example to the live config path."""
    example = _example_path(config)
    if not example.exists():
        raise OpenShareError(f"example not found: {EXAMPLE_PATH}")
    path = _config_path(config)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise OpenShareError(f"cannot write {path}: {exc}") from exc
    return path


def bundle_target(gh: Gh, mode: str, custom: str = "") -> Action | None:
    """Set or clear OPENSHARE_BUNDLE_URL; None means the released default."""
    live = gh.variable_list()
    if mode == "master":
        if "OPENSHARE_BUNDLE_URL" in live:
            return gh.variable_delete("OPENSHARE_BUNDLE_URL")
        return None
    url = BUNDLE_DEV if mode == "dev" else custom.strip()
    if not re.match(r"^https?://", url):
        raise OpenShareError("the bundle URL must be an http(s) URL")
    return gh.variable_set("OPENSHARE_BUNDLE_URL", url)


def set_secret(gh: Gh, minified: str) -> Action:
    """Seal the config into OPENSHARE_CONFIG_JSON."""
    return gh.secret_set("OPENSHARE_CONFIG_JSON", minified)


def describe_bundle(value: str | None) -> str:
    """Return a human label for the live bundle variable."""
    if not value:
        return "released master (default)"
    if value == BUNDLE_DEV:
        return "official dev branch"
    if value == BUNDLE_MASTER:
        return "released master (explicit URL)"
    return f"custom: {value}"
