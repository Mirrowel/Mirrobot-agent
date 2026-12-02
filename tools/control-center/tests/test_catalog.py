"""Catalog invariants: names, kinds and docs coverage."""

from __future__ import annotations

from control_center import catalog


def test_no_duplicate_names() -> None:
    names = [entry.name for entry in catalog.ALL]
    assert len(names) == len(set(names))


def test_secrets_and_variables_are_split() -> None:
    assert all(entry.kind == "secret" for entry in catalog.SECRETS)
    assert all(entry.kind == "variable" for entry in catalog.VARIABLES)
    assert set(catalog.BY_NAME) == {entry.name for entry in catalog.ALL}


def test_every_entry_has_a_docs_anchor() -> None:
    missing = [entry.name for entry in catalog.ALL if not entry.docs]
    assert missing == []


def test_key_names_are_present() -> None:
    for name in [
        "OPENCODE_CONFIG_JSON",
        "ACCOUNT_GH_TOKEN",
        "SESSION_ARTIFACT_PUBKEY",
        "SESSION_STATE_KEY",
        "OPENSHARE_CONFIG_JSON",
        "MAGIC_CONTEXT_CONFIG_JSON",
        "SESSION_STATE_KEEP_HISTORY",
        "OPENSHARE_SNAPSHOT",
    ]:
        assert name in catalog.BY_NAME, name


def test_session_state_keep_history_is_a_variable() -> None:
    assert catalog.BY_NAME["SESSION_STATE_KEEP_HISTORY"].kind == "variable"


def test_required_secrets_are_the_identity_and_config() -> None:
    required = {entry.name for entry in catalog.SECRETS if entry.required}
    assert required == {"OPENCODE_CONFIG_JSON"}
