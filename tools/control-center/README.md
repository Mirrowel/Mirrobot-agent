# Mirrobot Control Center

One TUI for setting up, checking and maintaining a Mirrobot deployment. It reads the repository it is launched in, resolves the file-backed secrets, edits `control-center.toml`, and writes the Actions secrets, variables, labels, Actions policy and ruleset.

The default is a dry run. The TUI writes only after dry run is off and you confirm; the CLI writes only when `--apply` is passed.

## Run

`uv` is the recommended runner:

```bash
uv run --project tools/control-center mirrobot-control-center
```

Without `uv`:

```bash
cd tools/control-center
python -m venv .venv
# Windows
.venv\Scripts\pip install -e .
.venv\Scripts\mirrobot-control-center
# POSIX
.venv/bin/pip install -e .
.venv/bin/mirrobot-control-center
```

Commands:

```bash
mirrobot-control-center --doctor          # read-only report, no TUI
mirrobot-control-center --apply-all       # plan the whole setup; add --apply to write it
mirrobot-control-center --init-config     # create control-center.toml
```

`--repo owner/name` overrides the detected repository. `--apply` turns dry run off for the TUI and the CLI. `--config path` selects a different config file.

## Configuration

The config lives in the repository root as `control-center.toml`, created from `control-center.example.toml`:

```bash
mirrobot-control-center --init-config
```

It holds repository names, file paths, public variable values, the policy values and the ruleset values. Secret values stay in the files below and are read at apply time; the `[values]` table is legacy input and is removed on save. The file is gitignored. Saving preserves unknown keys and comments; only the known fields are edited.

```toml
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
workflows = [".github/workflows/pr-review-trigger.yml", ".github/workflows/compliance-gate.yml"]
allowed_events = ["pull_request_target"]
enforcement = "active"

[ruleset]
name = "Base branch protection"
branches = ["~DEFAULT_BRANCH", "refs/heads/main", "refs/heads/dev"]
required_status_checks = ["compliance-check"]
required_approvals = 0
bypass_role = 5
enforcement = "active"

[variables]
# Name = "value" overrides a live variable on apply.
```

## Screens

- **Dashboard**: repository, root, dry-run state, how many secrets and variables are set.
- **Secrets**: every secret with its state and source. Values are never displayed.
- **Variables**: public values, editable one at a time, validated before writing.
- **Sources**: each file-backed secret, its path and validation state.
- **Doctor**: the read-only setup checks with a fix hint for every warning or failure.
- **Repo**: label seeding, the Actions policy, the ruleset and Agent Bootstrap.
- **Settings**: the config editor: repository, dry run, every file path, the policy, the ruleset and the variable overrides.
- **Help**: the documentation map.

`r` refreshes, `ctrl+d` runs the doctor, `a` applies (a confirmation appears when not in dry run), `q` quits. Buttons act on the selected row; Enter opens the prompt/edit for the selected secret or variable.

## What it manages

**Secrets**: `OPENCODE_CONFIG_JSON`, `OPENCODE_MODEL`, `OPENCODE_API_KEY`, the identity pair (`ACCOUNT_GH_TOKEN` or `BOT_APP_ID` + `BOT_PRIVATE_KEY`), `CONTENT_PACKS_PRIVATE`, `CONTENT_PACK_TOKEN`, `MAGIC_CONTEXT_CONFIG_JSON`, `OPENSHARE_CONFIG_JSON`, `SESSION_ARTIFACT_PUBKEY` and `SESSION_STATE_KEY`.

**Variables**: the 20 documented variables from `docs/configuration.md`, including `CONTENT_PACKS`, `OPENSHARE_PASSIVE`, `OPENSHARE_SNAPSHOT`, `OPENSHARE_BUNDLE_URL`, `GUEST_REPO_RULES`, `BOT_IDENTITIES` and `SESSION_STATE_KEEP_HISTORY`.

**Repository settings**: the `.github/labels.txt` palette (create-if-missing), the Actions event policy, the branch ruleset and the Agent Bootstrap dispatch.

## Apply behavior

- Existing live variables are **preserved**. A variable is written only when it is absent or when its name is listed under `[variables]`. This matches Agent Bootstrap's never-overwrite contract.
- A policy or ruleset that already exists is merged: rules the tool does not manage are kept, while the configured workflows, branches, status checks and bypass role replace the old values.
- `SESSION_STATE_KEY` is never rotated by a plain apply. It is generated only when absent. To rotate it, use **Generate state key**, a state key file in Settings, or the prompt; keep the old value for the 30-day archive window.
- A source or palette resolution error stops the apply before the first write; a single failed write later is reported and the remaining groups continue.
- The TUI apply and Repo buttons ask for confirmation when dry run is off.

## Secret sources

| Secret | Source |
|---|---|
| `OPENCODE_CONFIG_JSON` | `custom_providers.json`, minified, validated, and checked against `permissions.example.json` |
| `MAGIC_CONTEXT_CONFIG_JSON` | `magic_context.config.jsonc`, JSONC comments removed and minified |
| `OPENSHARE_CONFIG_JSON` | `.github/plugins/openshare.ci.config.json`, minified |
| `ACCOUNT_GH_TOKEN` | `token.txt`, format-checked |
| `BOT_PRIVATE_KEY` | a PEM file, or the multi-line prompt |
| `SESSION_ARTIFACT_PUBKEY` | a PEM file, or `decrypt_share_link.py setup` |
| `SESSION_STATE_KEY` | a state key file, a prompted value, or generated only when absent |

`OPENCODE_MODEL`, `OPENCODE_API_KEY`, `CONTENT_PACKS_PRIVATE`, `CONTENT_PACK_TOKEN` and `BOT_APP_ID` are prompted on demand. A file-backed secret can also be set from the prompt; Apply re-reads the file when it exists.

## Doctor

The doctor checks gh auth, the required workflows, the Actions policy, the ruleset (name, pull_request rule, required check, branches, enforcement), the label palette, every secret source, the identity pair, the Magic Context secret pairing, and every live variable against its catalog validator. It never writes.

## Safety

- Writes go through `gh`; secret and variable values travel on stdin, never as process arguments.
- Secret values are never rendered in the TUI, written to the config or written to a log.
- Secret inputs are password fields or a transient modal; values never enter a table or the config.
- Every `gh` call has a timeout.
- The doctor is read-only.

## Known limits

- No per-repository profiles: `--repo` changes the target but the local paths, labels, policy and ruleset still come from the current checkout.
- No OpenShare keypair generation; use `decrypt_share_link.py setup`.
- No bootstrap run watch: the Repo screen dispatches it and prints the run URL when `gh` returns it.
- No doctor fix actions and no label drift fix; both are report-only.
- No separate config-lint command; Settings validates on save and the doctor checks the live state.
- The initial refresh and an apply run synchronously; a very slow network can freeze the TUI briefly.

## Documentation

- [Configuration](../../docs/configuration.md)
- [Getting started](../../docs/getting-started.md)
- [Security](../../docs/security.md)
- [Workflows](../../docs/workflows/overview.md)
- [Design](../../docs/design.md)
