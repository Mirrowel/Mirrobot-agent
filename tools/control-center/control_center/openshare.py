"""First-class OpenShare configuration.

The live plugin config carries the scoped token and the viewer password. This
module edits the public-facing fields, preserves every key it does not manage,
never renders the two secrets, and talks to the worker for a health check and
scoped-token minting.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .config import Config
from .diff import mask, pretty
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
META_KEYS = ("repo", "run", "lane")
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)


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
    servers: dict[str, dict] = field(default_factory=dict)
    original_url: str = ""
    raw: dict = field(default_factory=dict)
    exists: bool = False

    @property
    def configured(self) -> bool:
        return bool(self.worker_url) and bool(self.token) and self.token != TOKEN_PLACEHOLDER

    @property
    def token_is_real(self) -> bool:
        return bool(self.token) and self.token != TOKEN_PLACEHOLDER

    @property
    def password_is_real(self) -> bool:
        return bool(self.auth_password) and self.auth_password != PASSWORD_PLACEHOLDER


def _config_path(config: Config) -> Path:
    return config.resolve_path(config.paths.openshare or DEFAULT_CONFIG_PATH)


def _example_path(config: Config) -> Path:
    return config.repo_root / EXAMPLE_PATH


def _read_json(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise OpenShareError(f"cannot read {path.name}: {exc}") from exc
    if not isinstance(raw, dict):
        raise OpenShareError(f"{path.name} must contain a JSON object")
    return raw


def load_settings(config: Config) -> OpenShareSettings:
    """Read the live config when present, otherwise the committed example."""
    path = _config_path(config)
    source = path if path.exists() else _example_path(config)
    if not source.exists():
        return OpenShareSettings()
    raw = _read_json(source)
    servers: dict[str, dict] = {}
    servers_raw = raw.get("servers")
    if isinstance(servers_raw, dict):
        for url, body in servers_raw.items():
            servers[str(url)] = dict(body) if isinstance(body, dict) else {"token": str(body or "")}
    worker_url = next(iter(servers), "")
    meta = raw.get("meta")
    try:
        ttl_hours = int(raw.get("ttlHours", 2160))
    except (TypeError, ValueError):
        ttl_hours = 2160
    return OpenShareSettings(
        worker_url=worker_url,
        token=str(servers.get(worker_url, {}).get("token") or ""),
        auth_login=str(raw.get("authLogin") or ""),
        auth_password=str(raw.get("authPassword") or ""),
        ttl_hours=ttl_hours,
        share_mode=str(raw.get("shareMode") or "all"),
        model_label=str(raw.get("modelLabel") or "$Provider/$Model"),
        announce_stderr=bool(raw.get("announceStderr", False)),
        meta={str(k): str(v) for k, v in meta.items()} if isinstance(meta, dict) else {},
        servers=servers,
        original_url=worker_url,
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
    """Build the plugin JSON. Unknown keys, extra servers and meta keys survive."""
    data = dict(settings.raw)
    data.pop("_comment", None)
    primary = settings.worker_url.strip()
    servers = dict(settings.servers)
    if settings.original_url and settings.original_url != primary:
        servers.pop(settings.original_url, None)
    servers[primary] = {**servers.get(primary, {}), "token": settings.token.strip()}
    data["servers"] = servers
    data["authLogin"] = settings.auth_login.strip()
    data["authPassword"] = settings.auth_password.strip()
    data["ttlHours"] = int(settings.ttl_hours)
    data["shareMode"] = settings.share_mode
    data["urlFileFormat"] = "json"
    data["modelLabel"] = settings.model_label.strip()
    data["announceStderr"] = bool(settings.announce_stderr)
    meta = {k: v for k, v in settings.meta.items() if k not in META_KEYS}
    for key in META_KEYS:
        value = settings.meta.get(key, "").strip()
        if value:
            meta[key] = value
    data["meta"] = meta
    return data


def render(settings: OpenShareSettings) -> str:
    return json.dumps(build_payload(settings), indent=2, ensure_ascii=False) + "\n"


def masked(settings: OpenShareSettings) -> dict:
    data = mask(build_payload(settings))
    data["authLogin"] = "***"
    return data


def masked_pretty(settings: OpenShareSettings) -> str:
    return pretty(masked(settings)) + "\n"


def minified(settings: OpenShareSettings) -> str:
    try:
        return minify_json(json.dumps(build_payload(settings), ensure_ascii=False), "OpenShare config")
    except SourceError as exc:
        raise OpenShareError(str(exc)) from exc


def save_settings(config: Config, settings: OpenShareSettings) -> tuple[Path, str]:
    """Write the source config and return the minified secret payload."""
    validate_settings(settings)
    payload = minified(settings)
    path = _config_path(config)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render(settings), encoding="utf-8")
    except OSError as exc:
        raise OpenShareError(f"cannot write {path}: {exc}") from exc
    return path, payload


def starter_text(config: Config) -> str:
    example = _example_path(config)
    if not example.exists():
        raise OpenShareError(f"example not found: {EXAMPLE_PATH}")
    text = example.read_text(encoding="utf-8")
    _read_json(example)
    return text


def write_starter(config: Config) -> Path:
    """Copy the committed example to the live config path."""
    path = _config_path(config)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(starter_text(config), encoding="utf-8")
    except OSError as exc:
        raise OpenShareError(f"cannot write {path}: {exc}") from exc
    return path


def current_text(config: Config) -> str | None:
    path = _config_path(config)
    if not path.exists():
        return None
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise OpenShareError(f"cannot read {path.name}: {exc}") from exc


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
    if live.get("OPENSHARE_BUNDLE_URL") == url:
        return None
    return gh.variable_set("OPENSHARE_BUNDLE_URL", url)


def set_secret(gh: Gh, minified_payload: str) -> Action:
    """Seal the config into OPENSHARE_CONFIG_JSON."""
    return gh.secret_set("OPENSHARE_CONFIG_JSON", minified_payload)


def describe_bundle(value: str | None) -> str:
    """Return a human label for the live bundle variable."""
    if not value:
        return "released master (default)"
    if value == BUNDLE_DEV:
        return "official dev branch"
    if value == BUNDLE_MASTER:
        return "released master (explicit URL)"
    return f"custom: {value}"


def _request(url: str, *, method: str = "GET", body: dict | None = None, bearer: str = ""):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            return response.status, json.loads(response.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8") or "{}")
        except ValueError:
            payload = {}
        return exc.code, payload
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise OpenShareError(f"cannot reach {url}: {exc}") from exc


def worker_health(worker_url: str) -> tuple[bool, str, int]:
    """Return (reachable, detail, max TTL hours) from the public /health endpoint."""
    base = worker_url.strip().rstrip("/")
    if not re.match(r"^https?://", base):
        return False, "worker URL must be an http(s) URL", 0
    status, payload = _request(f"{base}/health")
    if status != 200 or not payload.get("ok"):
        return False, f"/health answered {status}", 0
    detail = f"reachable, OpenShare {payload.get('version', '?')}"
    max_ttl = int(payload.get("maxTtlHours") or 0)
    if max_ttl:
        detail += f", max TTL {max_ttl}h"
    return True, detail, max_ttl


def mint_scoped_token(worker_url: str, full_token: str, label: str) -> str:
    """Mint a scoped token with the user's full token; the full token is never stored."""
    base = worker_url.strip().rstrip("/")
    if not re.match(r"^https?://", base):
        raise OpenShareError("worker URL must be an http(s) URL")
    if not full_token.strip():
        raise OpenShareError("the full user token is required to mint a scoped token")
    status, payload = _request(
        f"{base}/api/token",
        method="POST",
        body={"kind": "scoped", "label": label.strip() or "control-center"},
        bearer=full_token.strip(),
    )
    if status != 200 or not payload.get("ok"):
        raise OpenShareError(f"mint failed ({status}): {payload.get('error', 'unknown')}")
    token = str(payload.get("token") or "")
    if not token:
        raise OpenShareError("the worker returned no token")
    return token
