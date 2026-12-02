"""Single source of the repository's Actions secrets and variables.

Every entry here mirrors one real workflow entry. The docs, the doctor and the
apply screens all read this module so the names cannot drift from one another.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Literal

Kind = Literal["secret", "variable"]
Source = Literal[
    "file-json",
    "file-jsonc",
    "file-pem",
    "file-text",
    "prompt",
    "generate",
    "literal",
    "auto",
]


@dataclass(frozen=True)
class Entry:
    """One secret or variable the platform reads."""

    name: str
    kind: Kind
    source: Source
    description: str
    docs: str = ""
    default: str = ""
    required: bool = False
    path: str = ""
    validator: str = ""
    seeded: bool = False
    notes: str = ""


@dataclass(frozen=True)
class Secret(Entry):
    """A secret: written with `gh secret set`, value never displayed."""


@dataclass(frozen=True)
class Variable(Entry):
    """A variable: public value, written with `gh variable set`."""


def _secret(
    name: str,
    source: Source,
    description: str,
    docs: str,
    *,
    default: str = "",
    required: bool = False,
    path: str = "",
    validator: str = "",
    notes: str = "",
) -> Secret:
    return Secret(
        name=name,
        kind="secret",
        source=source,
        description=description,
        docs=docs,
        default=default,
        required=required,
        path=path,
        validator=validator,
        notes=notes,
    )


def _variable(
    name: str,
    source: Source,
    description: str,
    docs: str,
    *,
    default: str = "",
    required: bool = False,
    path: str = "",
    validator: str = "",
    seeded: bool = False,
    notes: str = "",
) -> Variable:
    return Variable(
        name=name,
        kind="variable",
        source=source,
        description=description,
        docs=docs,
        default=default,
        required=required,
        path=path,
        validator=validator,
        seeded=seeded,
        notes=notes,
    )


NOISE_PATTERNS: tuple[str, ...] = (
    r"rate limited by coderabbit\.ai",
    "No actionable comments",
    "Review skipped",
    "Too many files",
    "couldn't start because sufficient usage credits",
    "<!-- greptile-status -->",
    "Too many files changed for review",
    "<!-- coderabbit-ai-generated",
    "This is an auto-generated comment",
    "actionable comments posted",
    "review in progress by",
    r"\[vc\]: #",
    "<!-- linear-linkback",
)


SECRETS: tuple[Secret, ...] = (
    _secret(
        "OPENCODE_CONFIG_JSON",
        "file-json",
        "Complete OpenCode config: providers, API keys, model, plugins and the permission profile.",
        "configuration.md#opencode_config_json",
        required=True,
        path="custom_providers.json",
        validator="opencode-config",
        notes="Minified to one line. The permission profile is checked against permissions.example.json.",
    ),
    _secret(
        "OPENCODE_MODEL",
        "prompt",
        "Global model in provider/model format. Optional when the config carries a model field.",
        "configuration.md#opencode_model",
        validator="model",
    ),
    _secret(
        "OPENCODE_API_KEY",
        "prompt",
        "API key applied to the main model's provider. Optional when the key lives in the config.",
        "configuration.md#opencode_api_key-optional",
    ),
    _secret(
        "ACCOUNT_GH_TOKEN",
        "file-text",
        "Classic PAT of the bot account, public_repo scope only, workflow scope forbidden.",
        "configuration.md#identity-pair-exactly-one-of",
        default="token.txt",
        path="token.txt",
        validator="pat",
        notes="One of ACCOUNT_GH_TOKEN or BOT_APP_ID + BOT_PRIVATE_KEY.",
    ),
    _secret(
        "BOT_APP_ID",
        "prompt",
        "GitHub App ID. Use with BOT_PRIVATE_KEY when not using an account token.",
        "configuration.md#identity-pair-exactly-one-of",
        validator="digits",
    ),
    _secret(
        "BOT_PRIVATE_KEY",
        "file-pem",
        "GitHub App private key, full PEM including BEGIN and END lines.",
        "configuration.md#identity-pair-exactly-one-of",
        validator="private-key",
    ),
    _secret(
        "CONTENT_PACKS_PRIVATE",
        "prompt",
        "Private archive links for content packs, same format as CONTENT_PACKS.",
        "configuration.md#content_packs_private-optional",
        validator="pack-list",
    ),
    _secret(
        "CONTENT_PACK_TOKEN",
        "prompt",
        "Token for private content pack sources, sent as a git credential or Bearer header.",
        "configuration.md#content_pack_token-optional",
    ),
    _secret(
        "MAGIC_CONTEXT_CONFIG_JSON",
        "file-jsonc",
        "Magic Context plugin config. Required when the plugin entry is in OPENCODE_CONFIG_JSON.",
        "configuration.md#magic_context_config_json-optional",
        path="magic_context.config.jsonc",
        validator="json-object",
    ),
    _secret(
        "OPENSHARE_CONFIG_JSON",
        "file-json",
        "Complete OpenShare plugin config for live sharing. Absent means plugin dormant.",
        "configuration.md#openshare_config_json-optional",
        path=".github/plugins/openshare.ci.config.json",
        validator="json-object",
    ),
    _secret(
        "SESSION_ARTIFACT_PUBKEY",
        "file-pem",
        "RSA public key sealing the session archives and summary blobs.",
        "configuration.md#session_artifact_pubkey-optional",
        validator="public-key",
        notes="Generate with decrypt_share_link.py setup or openssl.",
    ),
    _secret(
        "SESSION_STATE_KEY",
        "generate",
        "128 hex characters used by workflows to reopen the archive and resume a session.",
        "configuration.md#session_state_key-optional-required-for-resume",
        validator="hex128",
        notes="Without it archives are operator-only and no run can resume.",
    ),
)

VARIABLES: tuple[Variable, ...] = (
    _variable(
        "AGENT_PAUSED",
        "literal",
        "Global kill switch. True pauses the router, poller and every agent lane.",
        "configuration.md#agent_paused",
        default="false",
        seeded=True,
    ),
    _variable(
        "AGENT_PAUSED_PARTS_JSON",
        "literal",
        "Per-part pause map.",
        "configuration.md#agent_paused_parts_json",
        default='{"pr-review":false,"bot-reply":false,"bot-reply-guest":false,"compliance-check":false,"issue-analysis":false}',
        seeded=True,
        validator="json-object",
    ),
    _variable(
        "AGENT_MODELS_JSON",
        "literal",
        "Per-agent model overrides with empty fallbacks.",
        "configuration.md#agent_models_json",
        default='{"thread-turn":{"model":"","fast":""},"bot-reply":{"model":"","fast":""},"compliance-check":{"model":"","fast":""}}',
        seeded=True,
        validator="json-object",
    ),
    _variable(
        "BOT_IDENTITIES",
        "prompt",
        "Comma-separated logins treated as self. Set it explicitly; never the operator's login.",
        "configuration.md#bot_identities",
        seeded=True,
    ),
    _variable(
        "BOT_TRIGGERS",
        "literal",
        "Comma-separated raw names that summon the agent. Each derives @name and /name-check.",
        "configuration.md#bot_triggers",
        default="mirrobot, mirrobot-agent",
        seeded=True,
    ),
    _variable(
        "CONTENT_PACKS",
        "prompt",
        "Public content pack sources, comma-separated.",
        "configuration.md#content_packs",
    ),
    _variable(
        "CONTEXT_FILTER_PATTERNS_JSON",
        "literal",
        "Regex patterns that drop matching posts from thread context. Replaces the baked defaults.",
        "configuration.md#context_filter_patterns_json",
        default=json.dumps(NOISE_PATTERNS, separators=(",", ":")),
        seeded=True,
        validator="json-array",
    ),
    _variable(
        "CONTEXT_IGNORE_AUTHORS",
        "prompt",
        "Authors whose posts never enter thread context.",
        "configuration.md#context_ignore_authors",
    ),
    _variable(
        "CONTEXT_LIMITS_JSON",
        "literal",
        "Thread context budget, including requests and discussion windows.",
        "configuration.md#context_limits_json",
        default='{"comments":30,"reviews":15,"own-reviews":5,"threads-per-review":25,"thread-comments":10,"orphan-threads":20,"orphan-thread-comments":10,"discussion-threads":40,"discussion-replies":30,"body-chars":4000}',
        seeded=True,
        validator="json-object",
    ),
    _variable(
        "ELEVATED_REVIEWS_COUNT",
        "literal",
        "How many of the agent's own newest reviews render unfiltered.",
        "configuration.md#elevated_reviews_count",
        default="1",
        seeded=True,
        validator="integer",
    ),
    _variable(
        "FOREIGN_MENTIONS_ENABLED",
        "literal",
        "Cross-repo guest mode master switch. Must be exactly true to arm it.",
        "configuration.md#foreign_mentions_enabled",
        default="false",
        seeded=True,
        validator="boolean",
    ),
    _variable(
        "FOREIGN_MENTIONS_USERS",
        "prompt",
        "Who may summon the agent cross-repo.",
        "configuration.md#foreign_mentions_users",
    ),
    _variable(
        "GUEST_REPO_RULES",
        "prompt",
        "Ordered owner/repo glob rules for guest mode, last match wins.",
        "configuration.md#guest_repo_rules",
        validator="repo-rules",
    ),
    _variable(
        "OPENSHARE_BUNDLE_URL",
        "prompt",
        "Override the OpenShare bundle and snapshot tool source. Absent uses released master.",
        "configuration.md#openshare_bundle_url",
        validator="url",
    ),
    _variable(
        "OPENSHARE_PASSIVE",
        "literal",
        "Enable the passive archive on every run.",
        "configuration.md#openshare_passive",
        default="true",
        seeded=True,
        validator="boolean",
    ),
    _variable(
        "OPENSHARE_SNAPSHOT",
        "literal",
        "Snapshot policy: auto, always or never.",
        "configuration.md#openshare_snapshot",
        default="auto",
        validator="enum:auto,always,never",
    ),
    _variable(
        "OPEN_TRIGGERING",
        "literal",
        "Allow on-demand summons from any user. Automatic paths stay open either way.",
        "configuration.md#open_triggering",
        default="true",
        seeded=True,
        validator="boolean",
    ),
    _variable(
        "REVIEW_DRAFT_PRS",
        "literal",
        "Review draft PRs on creation like non-draft PRs.",
        "configuration.md#review_draft_prs",
        default="false",
        validator="boolean",
    ),
    _variable(
        "SESSION_STATE_KEEP_HISTORY",
        "literal",
        "Keep superseded state archives instead of pruning them.",
        "configuration.md#session_state_keep_history-optional",
        default="",
        validator="boolean",
    ),
    _variable(
        "TRUSTED_AGENT_USERS",
        "prompt",
        "Extra friendly users beyond direct collaborators.",
        "configuration.md#trusted_agent_users",
    ),
)

ALL: tuple[Entry, ...] = SECRETS + VARIABLES

BY_NAME: dict[str, Entry] = {entry.name: entry for entry in ALL}

DOCS_BASE = "docs"


def grouped() -> dict[Kind, tuple[Entry, ...]]:
    """Return the entries grouped by kind."""
    return {"secret": SECRETS, "variable": VARIABLES}


def docs_url(entry: Entry, repo_root: str = "") -> str:
    """Return the repository-relative docs path with its anchor."""
    prefix = f"{repo_root.rstrip('/')}/" if repo_root else ""
    return f"{prefix}{DOCS_BASE}/{entry.docs or 'configuration.md'}"
