"""OpenCode config editor (structured, keys never rendered) and Magic Context.

The OpenCode config holds provider API keys, so it is never shown as text.
The editor exposes the fields a setup needs (models, plugins, instructions,
providers and their keys, the permission block) and masks every secret-looking
leaf before anything reaches a diff. Magic Context holds model names only and
is edited as text.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from . import permissions
from .config import Config
from .diff import mask, pretty
from .sources import SourceError, minify_json, strip_jsonc

EXAMPLE_PATH = ".github/actions/bot-setup/permissions.example.json"
MAGIC_EXAMPLE_PATH = "magic_context.EXAMPLE.jsonc"
PLACEHOLDER_MARKERS = ("replace", "your-", "example")


class OpenCodeError(RuntimeError):
    """The OpenCode or Magic Context config is missing or invalid."""


@dataclass
class Provider:
    """One provider entry as the editor shows it."""

    id: str
    base_url: str
    models: list[str]
    key_state: str

    @property
    def key_label(self) -> str:
        return {"set": "set", "placeholder": "placeholder", "missing": "missing"}.get(
            self.key_state, self.key_state
        )


@dataclass
class OpenCodeConfig:
    """A parsed OpenCode config with helpers for the structured editor."""

    path: Path
    exists: bool
    raw: dict = field(default_factory=dict)

    @property
    def model(self) -> str:
        return str(self.raw.get("model") or "")

    @property
    def small_model(self) -> str:
        return str(self.raw.get("small_model") or "")

    @property
    def plugins(self) -> list[str]:
        items = self.raw.get("plugin")
        if isinstance(items, str):
            return [items]
        return [str(item) for item in items] if isinstance(items, list) else []

    @property
    def instructions(self) -> list[str]:
        items = self.raw.get("instructions")
        if isinstance(items, str):
            return [items]
        return [str(item) for item in items] if isinstance(items, list) else []

    @property
    def permission(self) -> dict:
        value = self.raw.get("permission")
        return dict(value) if isinstance(value, dict) else {}

    @property
    def providers(self) -> list[Provider]:
        out: list[Provider] = []
        providers = self.raw.get("provider")
        if not isinstance(providers, dict):
            return out
        for pid, body in providers.items():
            body = body if isinstance(body, dict) else {}
            options = body.get("options") if isinstance(body.get("options"), dict) else {}
            models = body.get("models")
            names = (
                [str(m) for m in models]
                if isinstance(models, list)
                else [str(m) for m in models]
                if isinstance(models, dict)
                else []
            )
            key = options.get("apiKey")
            state = "missing"
            if isinstance(key, str) and key:
                lowered = key.lower()
                state = "placeholder" if any(m in lowered for m in PLACEHOLDER_MARKERS) else "set"
            out.append(
                Provider(str(pid), str(options.get("baseURL") or ""), names, state)
            )
        return out

    def set_model(self, value: str) -> None:
        self.raw["model"] = value.strip()

    def set_small_model(self, value: str) -> None:
        if value.strip():
            self.raw["small_model"] = value.strip()
        else:
            self.raw.pop("small_model", None)

    def set_plugins(self, items: list[str]) -> None:
        self.raw["plugin"] = items

    def set_instructions(self, items: list[str]) -> None:
        if items:
            self.raw["instructions"] = items
        else:
            self.raw.pop("instructions", None)

    def set_permission(self, block: dict) -> None:
        self.raw["permission"] = block

    def provider(self, pid: str) -> dict:
        providers = self.raw.setdefault("provider", {})
        return providers.setdefault(pid, {})

    def set_api_key(self, pid: str, key: str) -> None:
        self.provider(pid).setdefault("options", {})["apiKey"] = key

    def add_provider(self, pid: str, base_url: str, key: str, models: list[str]) -> None:
        if not pid.strip() or "/" in pid.strip():
            raise OpenCodeError("provider id is required and cannot contain '/'")
        body = self.provider(pid.strip())
        options = body.setdefault("options", {})
        if base_url.strip():
            options["baseURL"] = base_url.strip()
        if key.strip():
            options["apiKey"] = key.strip()
        body["models"] = {name: {} for name in models}

    def masked(self) -> dict:
        return mask(self.raw)

    def masked_pretty(self) -> str:
        return pretty(mask(self.raw)) + "\n"

    def minified(self) -> str:
        return minify_json(json.dumps(self.raw, ensure_ascii=False), self.path.name)

    def size_bytes(self) -> int:
        return len(self.minified().encode("utf-8"))

    def save(self) -> Path:
        text = self.minified() + "\n"
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(text, encoding="utf-8")
        except OSError as exc:
            raise OpenCodeError(f"cannot write {self.path}: {exc}") from exc
        self.exists = True
        return self.path


def _parse(text: str, label: str) -> dict:
    try:
        data = json.loads(text.lstrip("\ufeff"))
    except ValueError:
        try:
            data = json.loads(strip_jsonc(text.lstrip("\ufeff")))
        except ValueError as exc:
            raise OpenCodeError(f"{label}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise OpenCodeError(f"{label} must contain a JSON object")
    return data


def path_for(config: Config) -> Path:
    return config.resolve_path(config.paths.custom_providers)


def load(config: Config) -> OpenCodeConfig | None:
    """Load the config file; None when it does not exist yet."""
    path = path_for(config)
    if not path.exists():
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise OpenCodeError(f"cannot read {path.name}: {exc}") from exc
    return OpenCodeConfig(path, True, _parse(text, path.name))


def example_text(config: Config) -> str:
    path = config.repo_root / EXAMPLE_PATH
    if not path.exists():
        raise OpenCodeError(f"example not found: {EXAMPLE_PATH}")
    return path.read_text(encoding="utf-8")


def create_from_example(config: Config) -> str:
    """Return the text a new config starts from: the committed template."""
    example = example_text(config)
    _parse(example, EXAMPLE_PATH)
    return example


def example_permission(config: Config) -> dict:
    return permissions.load_example(config.repo_root)


def permission_from_text(text: str) -> dict:
    """Parse the permission block edited as JSON text."""
    try:
        block = json.loads(text)
    except ValueError as exc:
        raise OpenCodeError(f"permission block is not valid JSON: {exc}") from exc
    if not isinstance(block, dict):
        raise OpenCodeError("the permission block must be a JSON object")
    for section, value in block.items():
        if not isinstance(value, (str, dict)):
            raise OpenCodeError(f"permission.{section} must be a string or an object")
    return block


def drift(config: Config, block: dict) -> tuple[int, list[str], str]:
    """Return (loosened count, descriptions, error) against the example."""
    try:
        loosened = permissions.compare(config.repo_root, block)
    except permissions.PermissionError_ as exc:
        return 0, [], str(exc)
    described = [
        f"{item.section}: {item.probe!r} is {item.live} live, deny in the example"
        for item in loosened
    ]
    return len(loosened), described, ""


def missing_rules(config: Config, block: dict) -> list[tuple[str, str, str]]:
    try:
        return permissions.missing_rules(config.repo_root, block)
    except permissions.PermissionError_ as exc:
        raise OpenCodeError(str(exc)) from exc


def merged_permission(config: Config, block: dict) -> dict:
    try:
        return permissions.merge_example(config.repo_root, block)
    except permissions.PermissionError_ as exc:
        raise OpenCodeError(str(exc)) from exc


# --- Magic Context ----------------------------------------------------------

def magic_path(config: Config) -> Path:
    return config.resolve_path(config.paths.magic_context)


def magic_example_path(config: Config) -> Path:
    return config.repo_root / MAGIC_EXAMPLE_PATH


def magic_create_from_example(config: Config) -> str:
    path = magic_example_path(config)
    if not path.exists():
        raise OpenCodeError(f"example not found: {MAGIC_EXAMPLE_PATH}")
    text = path.read_text(encoding="utf-8")
    validate_magic(text)
    return text


def magic_plugin_listed(opencode: OpenCodeConfig | None) -> bool:
    return bool(opencode) and any("magic-context" in item for item in opencode.plugins)


def validate_magic(text: str) -> dict:
    """Validate a Magic Context config: JSONC that reads as one object."""
    try:
        data = json.loads(strip_jsonc(text.lstrip("\ufeff")))
    except ValueError as exc:
        raise OpenCodeError(f"Magic Context config is not valid JSONC: {exc}") from exc
    if not isinstance(data, dict):
        raise OpenCodeError("the Magic Context config must be a JSON object")
    return data


def save_magic(config: Config, text: str) -> Path:
    validate_magic(text)
    path = magic_path(config)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text.rstrip("\n") + "\n", encoding="utf-8")
    except OSError as exc:
        raise OpenCodeError(f"cannot write {path}: {exc}") from exc
    return path


def masked_pretty(raw: dict) -> str:
    return pretty(mask(raw)) + "\n"


__all__ = [
    "OpenCodeConfig",
    "OpenCodeError",
    "Provider",
    "SourceError",
    "create_from_example",
    "drift",
    "example_permission",
    "example_text",
    "load",
    "magic_create_from_example",
    "magic_example_path",
    "magic_path",
    "magic_plugin_listed",
    "masked_pretty",
    "merged_permission",
    "missing_rules",
    "path_for",
    "permission_from_text",
    "save_magic",
    "validate_magic",
]
