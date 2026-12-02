"""Resolve a catalog entry to the value that would be written to GitHub.

File-backed entries are validated here so the apply path never sends a
malformed secret. Values are returned to the caller and never printed.
"""

from __future__ import annotations

import json
import math
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path

from .catalog import Entry
from .config import Config
from .gh import Gh

GITHUB_SECRET_LIMIT = 48 * 1024


class SourceError(RuntimeError):
    """A source could not be read or validated."""


@dataclass
class Resolved:
    """A resolved value and where it came from."""

    entry: Entry
    value: str
    source: str
    warnings: list[str] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.entry.name


def _reject_constant(value: str) -> float:
    raise ValueError(f"{value} is not valid JSON")


def _finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"{text} overflows to infinity")
    return value


def minify_json(raw: str, label: str = "value") -> str:
    """Validate RFC 8259 JSON and return one minified line."""
    try:
        data = json.loads(
            raw.lstrip("\ufeff"),
            parse_constant=_reject_constant,
            parse_float=_finite_float,
        )
    except (ValueError, RecursionError) as exc:
        raise SourceError(f"{label}: invalid JSON: {exc}") from exc
    payload = json.dumps(data, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    if "\n" in payload or "\r" in payload:
        raise SourceError(f"{label}: minified JSON contains a newline")
    return payload


def strip_jsonc(raw: str) -> str:
    """Remove // and /* */ comments outside strings, and trailing commas."""
    out: list[str] = []
    i = 0
    in_string = False
    escaped = False
    while i < len(raw):
        ch = raw[i]
        nxt = raw[i + 1] if i + 1 < len(raw) else ""
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and nxt == "/":
            while i < len(raw) and raw[i] not in "\r\n":
                i += 1
            continue
        if ch == "/" and nxt == "*":
            i += 2
            while i + 1 < len(raw) and not (raw[i] == "*" and raw[i + 1] == "/"):
                i += 1
            i += 2
            continue
        out.append(ch)
        i += 1
    cleaned = "".join(out)
    cleaned = re.sub(r",(\s*[}\]])", r"\1", cleaned)
    return cleaned


def _read(path: Path) -> str:
    if not path.exists():
        raise SourceError(f"file not found: {path}")
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SourceError(f"cannot read {path}: {exc}") from exc


def _path_for(entry: Entry, config: Config) -> Path:
    mapping = {
        "OPENCODE_CONFIG_JSON": config.paths.custom_providers,
        "MAGIC_CONTEXT_CONFIG_JSON": config.paths.magic_context,
        "OPENSHARE_CONFIG_JSON": config.paths.openshare,
        "ACCOUNT_GH_TOKEN": config.paths.bot_token,
        "BOT_PRIVATE_KEY": config.paths.bot_private_key,
        "SESSION_ARTIFACT_PUBKEY": config.paths.artifact_pubkey,
        "SESSION_STATE_KEY": config.paths.state_key,
    }
    value = mapping.get(entry.name) or entry.path
    if not value:
        raise SourceError(f"{entry.name}: no file path configured")
    return config.resolve_path(value)


def _pem_head(raw: str) -> str:
    return raw.strip().splitlines()[0] if raw.strip() else ""


def validate(entry: Entry, value: str) -> list[str]:
    """Return validation warnings for a resolved value."""
    warnings: list[str] = []
    rule = entry.validator
    if not rule:
        return warnings
    if rule.startswith("enum:"):
        allowed = rule.split(":", 1)[1].split(",")
        if value and value not in allowed:
            raise SourceError(f"{entry.name}: expected one of {', '.join(allowed)}")
        return warnings
    if rule == "json-object":
        data = json.loads(value)
        if not isinstance(data, dict):
            raise SourceError(f"{entry.name}: expected a JSON object")
        return warnings
    if rule == "json-array":
        data = json.loads(value)
        if not isinstance(data, list):
            raise SourceError(f"{entry.name}: expected a JSON array, for example [\"pattern\"]")
        return warnings
    if rule == "integer":
        if value and not re.fullmatch(r"-?\d+", value.strip()):
            raise SourceError(f"{entry.name}: expected an integer")
        return warnings
    if rule == "boolean":
        if value and value.strip() not in {"true", "false"}:
            raise SourceError(f"{entry.name}: expected exactly true or false")
        return warnings
    if rule == "hex128":
        if value and not re.fullmatch(r"[0-9a-fA-F]{128}", value.strip()):
            raise SourceError(f"{entry.name}: expected 128 hex characters")
        return warnings
    if rule == "url":
        if value and not re.match(r"^https?://", value.strip()):
            raise SourceError(f"{entry.name}: expected an http(s) URL")
        return warnings
    if rule in {"public-key", "private-key"}:
        if not value.strip():
            return warnings
        head = _pem_head(value)
        if rule == "public-key" and not head.startswith("-----BEGIN "):
            raise SourceError(f"{entry.name}: expected a PEM public key")
        if rule == "private-key" and not head.startswith("-----BEGIN "):
            raise SourceError(f"{entry.name}: expected a PEM private key")
        return warnings
    if rule == "digits":
        if value and not value.strip().isdigit():
            raise SourceError(f"{entry.name}: expected an numeric App ID")
        return warnings
    if rule == "model":
        if value and "/" not in value:
            raise SourceError(f"{entry.name}: expected provider/model")
        return warnings
    if rule == "url-list":
        for item in [i.strip() for i in value.split(",") if i.strip()]:
            if not re.match(r"^https?://", item):
                raise SourceError(f"{entry.name}: every entry must be an http(s) URL")
        return warnings
    if rule == "repo-rules":
        for item in [i.strip() for i in value.split(",") if i.strip()]:
            if not item.rsplit(":", 1)[-1].lower() in {"allow", "deny"}:
                raise SourceError(f"{entry.name}: {item!r} must end in :allow or :deny")
        return warnings
    if rule == "opencode-config":
        data = json.loads(value)
        if not isinstance(data, dict):
            raise SourceError(f"{entry.name}: expected a JSON object")
        if "permission" not in data:
            warnings.append("permission block is missing; the agent runs on permissive defaults")
        if len(value.encode("utf-8")) > GITHUB_SECRET_LIMIT:
            warnings.append("minified config is over the 48 KB secret limit")
        if not data.get("model") and not data.get("small_model"):
            warnings.append("the config has no model field; set OPENCODE_MODEL or add one")
        return warnings
    return warnings


def resolve(
    entry: Entry,
    config: Config,
    *,
    prompt_value: str | None = None,
    gh: Gh | None = None,
) -> Resolved:
    """Resolve one entry to the value to write."""
    source = entry.source
    if source in {"file-json", "file-jsonc", "file-pem", "file-text"}:
        path = _path_for(entry, config)
        raw = _read(path)
        label = path.name
        if source == "file-json":
            value = minify_json(raw, label)
        elif source == "file-jsonc":
            value = minify_json(strip_jsonc(raw), label)
        else:
            value = raw.strip()
        warnings = validate(entry, value)
        return Resolved(entry, value, str(path), warnings)

    if source == "prompt":
        if prompt_value is None:
            prompt_value = config.values.get(entry.name)
        if prompt_value is None:
            raise SourceError(f"{entry.name}: a value is required")
        value = prompt_value.strip()
        warnings = validate(entry, value)
        return Resolved(entry, value, "prompt/config", warnings)

    if source == "generate":
        if prompt_value is not None and prompt_value.strip():
            value = prompt_value.strip()
            warnings = validate(entry, value)
            return Resolved(entry, value, "prompt/staged", warnings)
        if entry.name == "SESSION_STATE_KEY":
            value = secrets.token_hex(64)
        else:
            raise SourceError(f"{entry.name}: no generator for this entry")
        warnings = validate(entry, value)
        return Resolved(entry, value, "generated", warnings)

    if source == "auto":
        if entry.name == "BOT_IDENTITIES" and gh is not None:
            try:
                current = gh.variable_list().get("BOT_IDENTITIES", "")
                if current:
                    return Resolved(entry, current, "current variable")
            except Exception:  # noqa: BLE001
                pass
            login = str(gh.user().get("login", "")).strip()
            if login:
                return Resolved(entry, login, "github /user (operator)")
        value = ""
        return Resolved(entry, value, "auto", [])

    if source == "literal":
        value = config.variables.get(entry.name, entry.default)
        if not value and entry.default:
            value = entry.default
        warnings = validate(entry, value)
        return Resolved(entry, value, "config/default", warnings)

    raise SourceError(f"{entry.name}: unsupported source {source}")
